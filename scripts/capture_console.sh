#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

work=$(mktemp -d /tmp/chime-console.XXXXXX)
printf 'Capture files are in %s\n' "$work"
vm= terminal= display_server= recorder=
cleanup() {
    for pid in "$recorder" "$terminal" "$display_server" "$vm"; do
        if [[ -n $pid ]]; then
            kill "$pid" 2>/dev/null || true
            wait "$pid" 2>/dev/null || true
        fi
    done
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

Xvfb -displayfd 3 -screen 0 1280x720x24 -nolisten tcp 3>"$work/display" >"$work/xvfb.log" 2>&1 &
display_server=$!
for ((i=0; i<50; ++i)); do
    if [[ -s "$work/display" ]]; then
        break
    fi
    sleep 0.1
done
if [[ ! -s "$work/display" ]]; then
    printf 'Xvfb did not start. See %s/xvfb.log\n' "$work" >&2
    exit 1
fi
display=":$(<"$work/display")"

./run_demo.sh --console >"$work/run.log" 2>&1 &
vm=$!
vm_dir=
for ((i=0; i<50; ++i)); do
    vm_dir=$(sed -n 's/^VM image and raw trial data are in //p' "$work/run.log")
    if [[ -n $vm_dir ]]; then
        break
    fi
    sleep 0.1
done
if [[ -z $vm_dir ]]; then
    printf 'QNX runner did not start. See %s/run.log\n' "$work" >&2
    exit 1
fi

DISPLAY="$display" GDK_BACKEND=x11 NO_AT_BRIDGE=1 /usr/bin/python3 -I - "$vm_dir/console.log" "$work/ready" <<'PY' &
from pathlib import Path
import sys
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Vte", "2.91")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango, Vte

window = Gtk.Window(title="Chime · QNX serial console")
window.set_decorated(False)
window.set_default_size(1280, 720)
window.move(0, 0)
terminal = Vte.Terminal()
terminal.set_font(Pango.FontDescription("DejaVu Sans Mono 16"))
terminal.set_color_foreground(Gdk.RGBA(0.89, 0.94, 0.97, 1))
terminal.set_color_background(Gdk.RGBA(0.05, 0.08, 0.11, 1))
terminal.set_margin_start(24)
terminal.set_margin_top(14)
window.add(terminal)
window.connect("destroy", Gtk.main_quit)
window.show_all()

def spawned(terminal, pid, error):
    if error is not None:
        print(error, file=sys.stderr)
        Gtk.main_quit()
        return
    Path(sys.argv[2]).touch()

terminal.spawn_async(
    Vte.PtyFlags.DEFAULT, None,
    ["/bin/sh", "-c", 'while [ ! -f "$1" ]; do sleep 0.05; done; exec tail -n +1 -s 0.05 -f -- "$1"',
     "serial", sys.argv[1]],
    None, GLib.SpawnFlags.DEFAULT, None, None, -1, Gio.Cancellable(), spawned,
)
Gtk.main()
PY
terminal=$!
for ((i=0; i<50; ++i)); do
    if [[ -f "$work/ready" && -f "$vm_dir/console.log" ]]; then
        break
    fi
    sleep 0.1
done
if [[ ! -f "$work/ready" ]]; then
    printf 'The terminal did not start.\n' >&2
    exit 1
fi
xwininfo -display "$display" -root -tree >"$work/windows.txt"
if ! grep -Fq 'Chime · QNX serial console' "$work/windows.txt"; then
    printf 'The terminal is missing from the capture display.\n' >&2
    exit 1
fi

ffmpeg -nostdin -hide_banner -loglevel error -f x11grab -draw_mouse 0 -framerate 25 \
    -video_size 1280x720 -i "$display" -t 55 -c:v libx264 -preset ultrafast \
    -threads:v 2 -pix_fmt yuv420p -movflags +faststart "$work/console_v3.mp4" &
recorder=$!
if ! wait "$vm"; then
    vm=
    printf 'QNX capture trial failed. See %s/run.log\n' "$work" >&2
    exit 1
fi
vm=
wait "$recorder"
recorder=
grep -F 'Timing endpoint: simulated audio work complete.' "$vm_dir/console.log"
grep -E 'TURN .* / 91 \|' "$vm_dir/console.log"
ffprobe -v error -show_entries format=duration -of default=nw=1 "$work/console_v3.mp4"
printf 'Video: %s/console_v3.mp4\nSerial and trial traces: %s\n' "$work" "$vm_dir"
