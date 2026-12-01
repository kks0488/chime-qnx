#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
project=$PWD
sdp=${QNX_SDP_DIR:-"$HOME/qnx800"}

action=${1:-legacy}
cpus=1
trial_mode=
trial_load=
case "$action:$#" in
    legacy:0|--flood:1|--ttft:1|--scene:1|--shell:1|--console:1) ;;
    --matrix:1) ;;
    --matrix:3)
        if [[ $2 != --cpus || ( $3 != 1 && $3 != 2 ) ]]; then
            printf 'Use --matrix [--cpus 1|2].\n' >&2
            exit 2
        fi
        cpus=$3
        ;;
    --trial:3|--trial:5)
        case "$2:$3" in
            on:light|on:current|on:heavy|off:light|off:current|off:heavy|high:light|high:current|high:heavy) ;;
            *) printf 'Use --trial on|off|high light|current|heavy [--cpus 1|2].\n' >&2; exit 2 ;;
        esac
        if (( $# == 5 )); then
            if [[ $4 != --cpus || ( $5 != 1 && $5 != 2 ) ]]; then
                printf 'Use --trial on|off|high light|current|heavy [--cpus 1|2].\n' >&2
                exit 2
            fi
            cpus=$5
        fi
        trial_mode=$2
        trial_load=$3
        ;;
    --ttft-trial:3)
        case "$2:$3" in
            on:short|on:long|off:short|off:long|high:short|high:long) ;;
            *) printf 'Use --ttft-trial on|off|high short|long.\n' >&2; exit 2 ;;
        esac
        trial_mode=$2
        trial_load=$3
        ;;
    *)
        printf 'Usage: %s [--matrix [--cpus 1|2] | --flood | --ttft | --trial MODE LOAD [--cpus 1|2] | --ttft-trial MODE PROMPT | --scene | --shell | --console]\n' "$0" >&2
        exit 2
        ;;
esac

if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then
    printf 'This demo requires read/write access to /dev/kvm.\n' >&2
    exit 1
fi
if [[ ! -r "$sdp/qnxsdp-env.sh" ]]; then
    printf 'QNX SDP setup script not found at %s/qnxsdp-env.sh\n' "$sdp" >&2
    exit 1
fi
set +u
source "$sdp/qnxsdp-env.sh" >/dev/null
set -u

# Cache only the public weights and tokenizer. Pin bytes for a repeatable A/B.
mkdir -p .cache
fetch() {
    local name=$1 url=$2 sum=$3 download
    if [[ -f ".cache/$name" ]] &&
        (cd .cache && printf '%s  %s\n' "$sum" "$name" | sha256sum -c --status); then
        return
    fi
    download=$(mktemp ".cache/$name.download.XXXXXX")
    curl -fLsS --retry 2 "$url" -o "$download"
    printf '%s  %s\n' "$sum" "$download" | sha256sum -c
    if [[ -e ".cache/$name" ]]; then
        mv -- ".cache/$name" "$download.previous"
        printf 'Previous download preserved at %s.previous\n' "$download"
    fi
    mv -- "$download" ".cache/$name"
}
fetch stories15M.bin https://huggingface.co/karpathy/tinyllamas/resolve/0bd21da7698eaf29a0d7de3992de8a46ef624add/stories15M.bin \
    cd590644d963867a2b6e5a1107f51fad663c41d79c149fbecbbb1f95fa81f49a
fetch tokenizer.bin https://raw.githubusercontent.com/karpathy/llama2.c/350e04fe35433e6d2941dce5a1f53308f87058eb/tokenizer.bin \
    50a52ef822ee9e83de5ce9d0be0a025a773d019437f58b5ff9dcafb063ece361

work=$(mktemp -d /tmp/qnx-chime.XXXXXX)
printf 'VM image and raw trial data are in %s\n' "$work"
mkdir -p "$work/vm" "$work/logs/telemetry"
"$project/build.sh" "$work/bin"
ssh-keygen -q -t ed25519 -N '' -f "$work/identity"
(
    cd "$work/vm"
    mkqnximage --noprompt --type=qemu --arch=x86_64 --boot-mode=qemu --cpu="$cpus" \
        --ram=2G --data-size=128 \
        --hostname=chime-qnx --ip=10.0.2.15 --ssh-ident="$work/identity.pub"
)

port=$(python3 -I -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
qemu-system-x86_64 -accel kvm -cpu host -smp "$cpus" -m 2G -display none -monitor none \
    -serial "file:$work/console.log" -kernel "$work/vm/output/ifs.bin" \
    -drive "file=$work/vm/output/disk-qemu.vmdk,format=vmdk,if=ide" \
    -netdev "user,id=net0,restrict=on,hostfwd=tcp:127.0.0.1:$port-10.0.2.15:22" \
    -device virtio-net-pci,netdev=net0 \
    -object rng-random,filename=/dev/urandom,id=rng0 -device virtio-rng-pci,rng=rng0 \
    >"$work/qemu.log" 2>&1 &
vm_pid=$!
cleanup() {
    kill "$vm_pid" 2>/dev/null || true
    wait "$vm_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

ssh_guest=(ssh -F /dev/null -i "$work/identity" -p "$port"
    -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=2
    -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$work/known_hosts"
    -o LogLevel=ERROR root@127.0.0.1)
ready=0
for ((attempt = 0; attempt < 40; ++attempt)); do
    if ! kill -0 "$vm_pid" 2>/dev/null; then
        cat "$work/qemu.log" >&2
        exit 1
    fi
    if "${ssh_guest[@]}" -n uname -a >"$work/logs/guest.txt" 2>"$work/ssh.log"; then
        ready=1
        break
    fi
    sleep 1
done
if (( ! ready )); then
    printf 'QNX SSH did not become ready.\n' >&2
    tail -n 16 "$work/console.log" "$work/ssh.log" >&2
    exit 1
fi
if ! grep -Eq '^QNX[[:space:]]+[^[:space:]]+[[:space:]]+8\.0(\.[0-9]+)?[[:space:]]' "$work/logs/guest.txt"; then
    printf 'Guest uname did not identify QNX 8.0.\n' >&2
    exit 1
fi
cat "$work/logs/guest.txt"
"${ssh_guest[@]}" -n "pidin info" >"$work/logs/pidin_info.txt"
if (( cpus == 2 )) && ! grep -Fq 'Processor2:' "$work/logs/pidin_info.txt"; then
    printf 'Guest pidin info did not report Processor2.\n' >&2
    cat "$work/logs/pidin_info.txt" >&2
    exit 1
fi

guest=/tmp/chime-demo
"${ssh_guest[@]}" -n "mkdir $guest"
for program in chime_mgr blinker chime_watch ai_assistant; do
    "${ssh_guest[@]}" "cat > $guest/$program && chmod 700 $guest/$program" <"$work/bin/$program"
done
for asset in stories15M.bin tokenizer.bin; do
    "${ssh_guest[@]}" "cat > $guest/$asset" <".cache/$asset"
done
"${ssh_guest[@]}" "cat > $guest/guest_demo.sh" <scripts/guest_demo.sh

read_guest_file() {
    "${ssh_guest[@]}" -n "cat $guest/$1" >"$2"
}

collect_trial() {
    local mode=$1 load=$2 trial=$3 console=${4:-no}
    local results="$work/logs/v3" extra_args=
    local -a files=(device.csv ai.csv routine_sent.csv routine_served.csv stories.txt invalid.log)
    if [[ $action == --matrix && $cpus -eq 2 ]]; then
        results="$work/logs/v5"
        extra_args=" '' 2"
    elif [[ $action == --trial && $cpus -eq 2 ]]; then
        extra_args=" '' 2"
    elif [[ $action == --flood ]]; then
        results="$work/logs/v4"
        extra_args=' --flood'
        files+=(media_sent.csv media_served.csv)
    elif [[ $action == --ttft || $action == --ttft-trial ]]; then
        results="$work/logs/v6"
        extra_args=' --ttft'
        files+=(ttft.csv media_sent.csv media_served.csv)
    fi
    local traces="$results/traces/$trial"
    mkdir -p "$traces"
    printf '\nMeasuring %s (%s, %s, %d vCPU)\n' "$trial" "$mode" "$load" "$cpus"
    if [[ $console == yes ]]; then
        timeout 65 "${ssh_guest[@]}" "sh $guest/guest_demo.sh $mode $load $trial >/dev/ser1 2>&1"
    else
        timeout 65 "${ssh_guest[@]}" "sh $guest/guest_demo.sh $mode $load $trial$extra_args" | tee "$traces/watch.txt"
    fi
    read_guest_file "$trial/beats.csv" "$results/$trial.csv"
    for name in "${files[@]}"; do
        read_guest_file "$trial/$name" "$traces/$name"
    done
}

collect_scene() {
    local results="$work/logs/v3"
    mkdir -p "$results/traces"
    if [[ ${1:-no} == yes ]]; then
        timeout 25 "${ssh_guest[@]}" "sh $guest/guest_demo.sh scene >/dev/ser1 2>&1"
    else
        timeout 25 "${ssh_guest[@]}" "sh $guest/guest_demo.sh scene" | tee "$results/traces/scene.txt"
    fi
    read_guest_file scene/requests.csv "$results/scene_requests.csv"
    read_guest_file scene/device.csv "$results/scene_device.csv"
    python3 -I scripts/analyze.py --scene "$results"
}

case "$action" in
--trial|--ttft-trial)
    collect_trial "$trial_mode" "$trial_load" "$trial_load-$trial_mode-r1"
    exit 0
    ;;
--scene)
    collect_scene
    exit 0
    ;;
--shell)
    if [[ -t 0 ]]; then
        "${ssh_guest[@]}" -t "sh $guest/guest_demo.sh shell"
    else
        "${ssh_guest[@]}" "sh $guest/guest_demo.sh shell"
    fi
    read_guest_file shell/device.csv "$work/logs/codelab_device.csv"
    exit 0
    ;;
--console)
    "${ssh_guest[@]}" "test -c /dev/ser1 && uname -a >/dev/ser1"
    collect_scene yes
    collect_trial on current console-current-on yes
    exit 0
    ;;
--flood)
    modes=(on off high)
    results="$work/logs/v4"
    mkdir -p "$results"
    cp -- "$work/logs/guest.txt" "$results/guest.txt"
    printf 'order,load,mode,repeat,trial\n' >"$results/run_order.csv"
    order=0
    for ((repeat=1; repeat<=3; ++repeat)); do
        for ((i=0; i<3; ++i)); do
            mode=${modes[(i+repeat-1)%3]}
            trial="current-$mode-r$repeat"
            order=$((order + 1))
            printf '%d,current,%s,%d,%s\n' "$order" "$mode" "$repeat" "$trial" >>"$results/run_order.csv"
            collect_trial "$mode" current "$trial"
        done
    done
    python3 -I scripts/analyze.py --flood "$results" >"$results/summary.csv"
    staged=$(mktemp -d logs/.v4.XXXXXX)
    cp -R -- "$results/." "$staged/"
    if [[ -e logs/v4 ]]; then
        backup=$(mktemp -d "$project/.before.XXXXXX")
        mv -T -- logs/v4 "$backup/v4"
        printf 'Previous results preserved in %s/v4\n' "$backup"
    fi
    mv -T -- "$staged" logs/v4
    printf 'Validated flood trials saved to %s/logs/v4\n' "$project"
    exit 0
    ;;
--ttft)
    prompts=(short long)
    modes=(on off high)
    results="$work/logs/v6"
    mkdir -p "$results"
    cp -- "$work/logs/guest.txt" "$results/guest.txt"
    printf 'order,prompt,mode,repeat,trial\n' >"$results/run_order.csv"
    order=0
    for ((repeat=1; repeat<=3; ++repeat)); do
        for ((i=0; i<2; ++i)); do
            for ((j=0; j<3; ++j)); do
                prompt=${prompts[(i+repeat-1)%2]}
                mode=${modes[(i+j+repeat-1)%3]}
                trial="$prompt-$mode-r$repeat"
                order=$((order + 1))
                printf '%d,%s,%s,%d,%s\n' "$order" "$prompt" "$mode" "$repeat" "$trial" >>"$results/run_order.csv"
                collect_trial "$mode" "$prompt" "$trial"
            done
        done
    done
    python3 -I scripts/analyze.py --ttft "$results" >"$results/summary.csv"
    staged=$(mktemp -d logs/.v6.XXXXXX)
    cp -R -- "$results/." "$staged/"
    if [[ -e logs/v6 ]]; then
        backup=$(mktemp -d "$project/.before.XXXXXX")
        mv -T -- logs/v6 "$backup/v6"
        printf 'Previous results preserved in %s/v6\n' "$backup"
    fi
    mv -T -- "$staged" logs/v6
    printf 'Validated first-token trials saved to %s/logs/v6\n' "$project"
    exit 0
    ;;
--matrix)
    loads=(light current heavy)
    modes=(on off high)
    target_slot=v3
    if (( cpus == 2 )); then
        target_slot=v5
    fi
    results="$work/logs/$target_slot"
    mkdir -p "$results"
    cp -- "$work/logs/guest.txt" "$results/guest.txt"
    if (( cpus == 2 )); then
        cp -- "$work/logs/pidin_info.txt" "$results/pidin_info.txt"
    fi
    printf 'order,load,mode,repeat,trial\n' >"$results/run_order.csv"
    order=0
    for ((repeat=1; repeat<=3; ++repeat)); do
        for ((i=0; i<3; ++i)); do
            for ((j=0; j<3; ++j)); do
                load=${loads[(i+j+repeat-1)%3]}
                mode=${modes[(j+repeat-1)%3]}
                trial="$load-$mode-r$repeat"
                order=$((order + 1))
                printf '%d,%s,%s,%d,%s\n' "$order" "$load" "$mode" "$repeat" "$trial" >>"$results/run_order.csv"
                collect_trial "$mode" "$load" "$trial"
            done
        done
    done
    python3 -I scripts/analyze.py --matrix "$results" >"$results/summary.csv"
    staged=$(mktemp -d "logs/.$target_slot.XXXXXX")
    cp -R -- "$results/." "$staged/"
    if [[ $target_slot == v3 && -d logs/v3/evidence ]]; then
        cp -R -- logs/v3/evidence "$staged/"
    fi
    if [[ -e "logs/$target_slot" ]]; then
        backup=$(mktemp -d "$project/.before.XXXXXX")
        mv -T -- "logs/$target_slot" "$backup/$target_slot"
        printf 'Previous results preserved in %s/%s\n' "$backup" "$target_slot"
    fi
    mv -T -- "$staged" "logs/$target_slot"
    printf 'Validated matrix saved to %s/logs/%s\n' "$project" "$target_slot"
    exit 0
    ;;
esac

for mode in on off; do
    printf '\nMeasuring 30 seconds with priority inheritance %s\n' "$mode"
    timeout 60 "${ssh_guest[@]}" "sh $guest/guest_demo.sh $mode" | tee "$work/watch_$mode.txt"
    "${ssh_guest[@]}" "cat $guest/$mode/beats.csv" >"$work/logs/$mode.csv"
    for name in device.csv ai.csv stories.txt invalid.log; do
        "${ssh_guest[@]}" "cat $guest/$mode/$name" >"$work/logs/telemetry/$mode.$name"
    done
done

status=0
python3 -I scripts/analyze.py "$work" || status=$?
if (( status != 0 && status != 3 )); then
    exit "$status"
fi

mkdir -p logs/telemetry
backup=
for artifact in baseline-results.md chime_on.wav chime_off.wav watch_on.txt watch_off.txt \
    logs/guest.txt logs/{on,off}.csv logs/telemetry/{on,off}.{device.csv,ai.csv,stories.txt,invalid.log}; do
    if [[ -e "$artifact" ]]; then
        if [[ -z "$backup" ]]; then
            backup=$(mktemp -d "$project/.before.XXXXXX")
            mkdir -p "$backup/logs/telemetry"
            printf 'Previous results preserved in %s\n' "$backup"
        fi
        mv -- "$artifact" "$backup/$artifact"
    fi
    cp -- "$work/$artifact" "$artifact"
done
printf '\n'
sed -n '1,9p' baseline-results.md
exit "$status"
