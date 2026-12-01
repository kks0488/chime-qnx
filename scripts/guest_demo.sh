#!/bin/sh
set -eu

root=/tmp/chime-demo
mode=${1:?Expected on, off, high, scene or shell}
load=${2:-}
trial=${3:-$mode}
flood=${4:-}
cpus=${5:-1}
case "$trial" in
    ''|*[!a-z0-9-]*) exit 2 ;;
esac
case "$cpus" in
    1|2) ;;
    *) exit 2 ;;
esac
case "$mode" in
    on) channel_flag= ;;
    off) channel_flag=--no-inherit ;;
    high) channel_flag=--always-high ;;
    scene) channel_flag=--scene ;;
    shell) channel_flag= ;;
    *) exit 2 ;;
esac
case "$load" in
    '') measure= ;;
    light|current|heavy|short|long) measure=--measure-routine ;;
    *) exit 2 ;;
esac
case "$flood:$load" in
    :|":light"|":current"|":heavy") ;;
    --flood:current) measure="$measure --measure-media" ;;
    --ttft:short|--ttft:long) measure="$measure --measure-media" ;;
    *) exit 2 ;;
esac

mkdir "$root/$trial"
cd "$root/$trial"
manager=
assistant=
watcher=
routine=
media=
turn=
belt=
adas=
stop_manager() {
    kill "$manager"
    wait "$manager" 2>/dev/null || true
    manager=
    mv /tmp/chime.csv device.csv
}
cleanup() {
    for pid in "$watcher" "$assistant" "$routine" "$media" "$turn" "$belt" "$adas" "$manager"; do
        if [ -n "$pid" ]; then
            kill "$pid" 2>/dev/null || true
            wait "$pid" 2>/dev/null || true
        fi
    done
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

# The legacy console recorder instruments the original launch lines.
if [ -n "$measure" ]; then
    "$root/chime_mgr" $channel_flag $measure &
else
"$root/chime_mgr" $channel_flag &
fi
manager=$!
n=0
while [ ! -c /dev/chime ]; do
    kill -0 "$manager"
    n=$((n + 1))
    if [ "$n" -gt 10 ]; then
        printf '/dev/chime did not register as a character device.\n' >&2
        exit 1
    fi
    sleep 1
done

case "$mode" in
shell)
    printf 'QNX guest: /dev/chime is active. Use exit to stop the lab.\n'
    if [ -t 0 ]; then
        sh -i
    else
        sh
    fi
    stop_manager
    exit 0
    ;;
scene)
    printf '\nOVERLAP | approaching a lane marking while turning, with the belt unfastened\n'
    printf 'Three QNX writes share one alert handler. A timed hold leaves two writes queued.\n'
    epoch=$("$root/blinker" --epoch)
    "$root/blinker" --scene "$epoch" turn >turn.csv &
    turn=$!
    "$root/blinker" --scene "$epoch" belt >belt.csv &
    belt=$!
    "$root/blinker" --scene "$epoch" adas >adas.csv &
    adas=$!
    wait "$turn"
    turn=
    wait "$belt"
    belt=
    wait "$adas"
    adas=
    stop_manager
    printf 'pid,command,sent_ns,replied_ns,priority\n' >requests.csv
    cat turn.csv belt.csv adas.csv | sort -t , -k 3,3n >>requests.csv
    awk -F , -v epoch="$epoch" 'NR > 1 {
        printf "  request %d | %-4s | +%6.2f ms | client priority %d\n", NR-1, $2, ($3-epoch)/1000000, $5
    }' requests.csv
    awk -F , -v epoch="$epoch" 'NR > 1 {
        printf "  handled %d | %-4s | +%6.2f ms | handler priority %d\n", NR-1, $2, ($3-epoch)/1000000, $5
    }' device.csv
    printf 'Timing endpoint: simulated audio work complete.\n'
    exit 0
    ;;
esac

"$root/blinker" --tone belt
"$root/blinker" --tone adas
if "$root/blinker" --tone horn 2>invalid.log; then
    printf '/dev/chime unexpectedly accepted an invalid command.\n' >&2
    exit 1
fi

epoch=$("$root/blinker" --epoch)
if [ -n "$load" ]; then
    printf '\nMIXED LOAD | %s | %s | turn and routine notifications\n' "$mode" "$load"
    "$root/blinker" --routine "$epoch" &
    routine=$!
    if [ -n "$flood" ]; then
        "$root/blinker" --media "$epoch" &
        media=$!
    fi
    if [ "$flood" = "--ttft" ]; then
        "$root/ai_assistant" "$epoch" "$root/stories15M.bin" "$root/tokenizer.bin" --prompt="$load" >stories.txt &
    else
        "$root/ai_assistant" "$epoch" "$root/stories15M.bin" "$root/tokenizer.bin" --load="$load" >stories.txt &
    fi
else
"$root/ai_assistant" "$epoch" "$root/stories15M.bin" "$root/tokenizer.bin" --trial >stories.txt &
fi
assistant=$!
"$root/chime_watch" "$epoch" "$mode" &
watcher=$!
if [ "$cpus" -gt 1 ]; then
    "$root/blinker" "$epoch" "--cpus=$cpus"
else
    "$root/blinker" "$epoch"
fi
wait "$assistant"
assistant=
wait "$watcher"
watcher=
if [ -n "$routine" ]; then
    wait "$routine"
    routine=
fi
if [ -n "$media" ]; then
    wait "$media"
    media=
fi
stop_manager
