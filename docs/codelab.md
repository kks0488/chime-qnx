# Hear priority inversion on QNX 8.0 in QEMU

You will run a cabin alert service and a story-generating model side by side on one QNX vCPU. Then you will listen to the same turn indicator with priority inheritance enabled and disabled.

## 1. Build the QNX programs

On a Linux x86_64 host, use QNX SDP 8.0 and KVM. See the [host prerequisites](../README.md#build-and-run). Run these commands from the repository root:

```bash
./build.sh
./run_demo.sh
```

The script boots a fresh QNX 8.0 guest and prints its `uname` line. It downloads and checks the model assets on the first run. Then it runs two trials of 30 seconds each. Look for the final `CHIME WATCH` update for each mode.

## 2. Watch the turn deadline

Each watch line shows the new turn events since the previous update, the running count, events over 20 ms, peak delay, and the model's generated tokens per second. The watcher schedules an update on each one-second boundary at a lower priority than the alert service and model. A busy CPU can make its display update a little late.

Compare [the inheritance run](../watch_on.txt) and [the fixed-priority run](../watch_off.txt). The model's generated text is in the [ON trace](../logs/telemetry/on.stories.txt) and [OFF trace](../logs/telemetry/off.stories.txt).

## 3. Try two more warnings

From the repository root on Linux, start a fresh QNX guest with the alert service and keep that session open:

```bash
./run_demo.sh --shell
```

Wait for `QNX guest: /dev/chime is active`. Run these commands **at the QNX guest prompt**:

```sh
printf belt > /dev/chime
printf adas > /dev/chime
cat /tmp/chime.csv
exit
```

The trace should contain one `belt` row and one `adas` row. Each row shows when its handler began, when the simulated audio work completed, and the priority at handler entry. `exit` stops the service and guest. The runner saves the device log in the temporary work directory it printed at startup.

## 4. Listen to the same ten seconds

Open [clip A](../chime_off.wav) and [clip B](../chime_on.wav). Both share the same scheduled beat zero. Each synthesized click marks a completion recorded by the QNX service. In the fixed-priority recording, some clicks bunch together after a long gap.

## 5. Follow one delayed write

Open [the measurement report](results.md#listening-clip-baseline) and find the worst beat. `sent_ns` is recorded just before opening the device, `served_ns` at **simulated audio work complete**, and `replied_ns` after the client's `write()` returns. Timestamps come from the guest monotonic clock.

Compare the [ON device trace](../logs/telemetry/on.device.csv) and [OFF device trace](../logs/telemetry/off.device.csv). The first two entries show the seat-belt and driver-assistance checks. The turn entries record the priority at handler entry. The channel flag in [the manager](../src/chime_mgr.c#L100-L140) lets you repeat the comparison with identical scheduling inputs.

The model runs at priority 20 and the blinker at 30. A fixed channel leaves the alert handler at 10 while the blinker waits for its reply. Inheritance lets the handler run at 30, finish the alert work, and return control to the blinker. This is an instance of priority inversion, the scheduling failure also associated with the 1997 Mars Pathfinder resets. [NASA's account](https://sma.nasa.gov/docs/default-source/safety-messages/safetymessage-2012-02-06-criticalsoftware.pdf)

## 6. Add routine notifications and overlap three warnings

```bash
./run_demo.sh --trial on current
./run_demo.sh --scene
```

Use `on`, `off`, or `high` for the server and `light`, `current`, or `heavy` for the model. `./run_demo.sh --matrix` runs the complete experiment and writes the raw CSV files and English column headings to `logs/v3/`.

The overlap prints the request order and the handler order recorded in QNX. Compare the [recorded serial output](../logs/v3/evidence/console_serial.txt) with the [full results and traces](results.md).

## 7. Repeat the matrix on two vCPUs

From the repository root on Linux, run:

```bash
./run_demo.sh --matrix --cpus 2
python3 -I scripts/analyze.py --matrix logs/v5 | diff -u logs/v5/summary.csv -
```

The runner boots a fresh QNX guest with two vCPUs and runs the same 27 mixed-load trials as step 6. In the recorded run, `pidin` listed Processor1 and Processor2. Raw traces and `summary.csv` are written to `logs/v5/`. If the second command prints nothing, the summary matches the traces.

Open `logs/v5/summary.csv`. Each row is one trial, identified by `load`, `mode` and `repeat`. `over_20_ms` counts late beats out of `beats`, and `max_turn_ms` is the worst one. `tokens_per_s` is model throughput, and `wall_limited_windows` counts inference windows that ran out of wall-clock time. `turn_handler_priorities` shows the handler's priority at entry: 30 for `on` and `high`, 10 for `off`. Compare `over_20_ms` with [the one-vCPU summary](../logs/v3/summary.csv). In the [recorded two-vCPU run](../logs/v5/summary.csv), every row has 0, and throughput at each load barely changes between modes.

## 8. Time the assistant's first token

```bash
./run_demo.sh --ttft
python3 -I scripts/analyze.py --ttft logs/v6 | diff -u logs/v6/summary.csv -
```

The runner uses one vCPU and runs 18 trials. In each trial, the model answers 12 requests while turn beats, routine notifications and media pulses run alongside. `prompt` is `short` or `long`, and `prompt_tokens` gives its length. Raw traces and `summary.csv` are written to `logs/v6/`.

Open `logs/v6/summary.csv` and group the rows by `prompt` and `mode`. `ttft_median_ms` is the median time to first token in that run. `prefill_cpu_median_ms` is the CPU time the model spent on the prompt. `over_20_ms` and `max_turn_ms` show the turn deadline, and `media_served_by_30s` is out of `media_scheduled`. In the [recorded run](../logs/v6/summary.csv), `on` and `off` have nearly the same first token, but `off` has 26 and 100 late beats against 0 and 1 for `on`. `high` has no late beats but a slower first token, even though its prefill CPU time matches the other modes. Compare `p95_routine_ms` too: there, `high` is the fastest. The [measurement report](results.md#first-token-latency-under-overlapping-alerts-v6) puts the three settings side by side.

To see one run per setting on a single time axis, draw the timeline from the recorded traces:

```bash
python3 -I scripts/plot_ttft_timeline.py logs/v6 docs/img/ttft_timeline.png 1
```

![First-token timeline](img/ttft_timeline.png)
