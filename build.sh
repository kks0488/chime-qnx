#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

sdp=${QNX_SDP_DIR:-"$HOME/qnx800"}
if [[ ! -r "$sdp/qnxsdp-env.sh" ]]; then
    printf 'QNX SDP setup script not found at %s/qnxsdp-env.sh\n' "$sdp" >&2
    exit 1
fi
set +u
source "$sdp/qnxsdp-env.sh" >/dev/null
set -u

output=${1:-.build}
mkdir -p -- "$output"
staging=$(mktemp -d "$output/build.XXXXXX")
printf 'Building QNX x86_64 programs in %s\n' "$staging"
flags=(-Vgcc_ntox86_64 -D_QNX_SOURCE -std=gnu11 -O2 -Wall -Wextra)
for program in chime_mgr blinker chime_watch; do
    qcc "${flags[@]}" -Werror -o "$staging/$program" "src/$program.c"
done
qcc "${flags[@]}" -Wno-unknown-pragmas -o "$staging/ai_assistant" src/ai_assistant.c -lm
for program in chime_mgr blinker chime_watch ai_assistant; do
    if [[ -e "$output/$program" ]]; then
        mkdir -p "$staging/previous"
        mv -- "$output/$program" "$staging/previous/$program"
        printf 'Previous binary saved at %s/previous/%s\n' "$staging" "$program"
    fi
    mv -- "$staging/$program" "$output/$program"
done
