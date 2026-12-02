# Chime

A car's turn signal should keep its rhythm while the in-cabin assistant is busy generating a response. Chime puts cabin alerts behind a QNX device, `/dev/chime`, and lets the kernel carry a caller's urgency across the write. The demo runs both the alert service and a 15-million-parameter TinyStories model on the same QNX vCPU. Chime was built for the Automotive & Mobility category of the QNX Global Hackathon.

## Listen

[Clip A](chime_off.wav) · [Clip B](chime_on.wav). Which indicator keeps its rhythm?

<details>
<summary>Reveal the setting</summary>

Clip A uses fixed low (priority 10). In clip B the server inherits the caller's priority. Both clips start at the first scheduled beat, run for 10 seconds, and place a synthesized click at each completion timestamp recorded in QNX.

</details>

## Results

On one shared QNX vCPU, inheritance cut late turn beats from 100 to 1 of 273 with long prompts, while the assistant's first token stayed within 2.3 ms of the unprotected setting. With a 92-token prompt, the first token took 743.3 ms (mean of per-run medians) with inheritance, 741.0 ms with the server fixed low, and 1,369.8 ms with the server fixed high. In those trials, fixed low had 100/273 turn beats over 20 ms, and at heavy mixed load it had 260/273. Inheritance had 1/273 in each case, and fixed high had none. Fixed high has costs elsewhere: in the media flood trials it served every media request within 30 s, but its median model throughput was 55.00 tokens/s, against 75.17 tokens/s with inheritance.

All rows use one vCPU. Turn counts add up three runs. First-token values average three per-run medians. Throughput is the median of three runs.

| Server setting | Turns over 20 ms, heavy load | Turns over 20 ms, first-token runs (short / long) | First token, mean of per-run medians (short / long) | Model throughput, media flood | Media served by 30 s per run (flood / first-token) | Routine p95, first-token runs (short / long) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed low | 260/273 | 26 / 100 of 273 | 80.7 / 741.0 ms | 74.90 tokens/s | 3,122–3,141 / 6,000 of 6,000 | 189.218 / 852.668 ms |
| Inheritance on | 1/273 | 0 / 1 of 273 | 81.2 / 743.3 ms | 75.17 tokens/s | 3,125–3,136 / 6,000 of 6,000 | 188.530 / 853.666 ms |
| Fixed high | 0/273 | 0 / 0 of 273 | 151.7 / 1,369.8 ms | 55.00 tokens/s | 6,000 / 6,000 of 6,000 | 2.140 / 2.619 ms |

On two vCPUs, every load and setting pair had 0 of 273 beats over 20 ms, and median model throughput at each load differed by at most 0.82% across settings. We repeated only the mixed-load matrix on two vCPUs; the media flood and first-token trials ran on one vCPU. [Full measurement report](docs/results.md)

![Turn-beat lateness and assistant first-token waits in one long-prompt run per setting](docs/img/ttft_timeline.png)

One long-prompt run per setting on one vCPU. Each shaded band is an assistant request until its first token. Fixed low misses beats inside every band; inheritance misses none in this run; fixed high keeps the beats but each band is longer. Redraw it with `python3 -I scripts/plot_ttft_timeline.py logs/v6 docs/img/ttft_timeline.png 1`.

### Which setting to pick

| Situation | Setting | Evidence from the recorded runs |
| --- | --- | --- |
| Alerts and the assistant share one core | Inheritance | 1 of 273 turn beats late, first token 743.3 ms against 1,369.8 ms at fixed high |
| Low-priority media must all finish within 30 s | Fixed high | 6,000 of 6,000 media requests served, against 3,125–3,136 with inheritance |
| Routine notifications need short delays | Fixed high | routine p95 2.619 ms, against 853.666 ms with inheritance |
| Two vCPUs, mixed load, and turn timing is the criterion | Any | two vCPUs, mixed load only: 0 of 273 beats late in every setting (media flood and first-token trials were not repeated there) |

## Demo video

The walkthrough shows Chime running on QNX 8.0. [QNX serial output](logs/v3/evidence/console_serial.txt)

[Watch the walkthrough on YouTube](https://youtu.be/7o9TSUBZ1DM)

### Listening-clip baseline

QNX 8.0.0 on QEMU/KVM, one vCPU, 30 seconds per setting.

| Priority inheritance | Beats | More than 20 ms late | Peak delay (ms) | Mean jitter (ms) | AI tokens/s |
| --- | ---: | ---: | ---: | ---: | ---: |
| On | 91 | 0 | 2.279 | 0.012 | 72.63 |
| Off | 91 | 61 | 287.020 | 76.754 | 72.77 |

The fixed-low listening trial had 61/91 late beats. The light-load matrix totaled 61/273 late beats across three separate fixed-low trials.

The model generates short stories in both runs with the same checkpoint, prompt, sampling seed and CPU budget. The client schedules a turn request every 333 ms. The 20 ms lateness threshold is the demo's deadline. Average jitter is the mean absolute error in the interval between consecutive completions.

[Watch ON](watch_on.txt) · [Watch OFF](watch_off.txt) · [Raw traces](logs/) · [Timing of the most delayed beat](docs/results.md#listening-clip-baseline)

## Why QNX

The blinker runs at priority 30, inference runs at 20, and the alert service starts at 10. An `open()` and a synchronous `write()` reach the resource manager as QNX messages. With inheritance enabled, the kernel raises the receiver to the sender's priority while the service handles the alert. In the fixed-priority run, the medium-priority inference process can keep the low-priority service waiting even though the high-priority blinker is blocked on it. The priority in each handler invocation is recorded with the timing trace. [QNX channel reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/channelcreate.html) · [QNX write handler reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.getting_started/topic/s1_resmgr_io_write.html)

| QNX interface | Where to look |
| --- | --- |
| `ChannelCreate()`, `_NTO_CHF_FIXED_PRIORITY`, and `dispatch_create_channel()` set up the message channel and dispatch layer. | [Alert manager](src/chime_mgr.c#L100-L140) |
| `resmgr_attach()` publishes the device. `resmgr_msgread()` reads each warning and `SchedGet()` samples the handler's priority. | [Alert manager](src/chime_mgr.c#L151-L153) |
| `MsgSendPulse()` submits a routine notification with its own priority. | [Timed client](src/blinker.c#L60-L67) |

The device accepts three commands of four bytes each. Write `turn`, `belt`, or `adas`. The runner exercises the seat-belt and driver-assistance commands and checks that an unknown command fails. Each warning uses about 2 ms of QNX thread CPU time. The measured endpoint is **simulated audio work complete**. The WAVs synthesize clicks from the recorded completion timestamps.

Independent scheduling for alerts matters when warnings and infotainment share compute. At 50 km/h, a quarter-second delay is about 3.5 meters of travel. Vehicle integration would measure end-to-end latency to the speaker and set deadlines for each type of alert. [Automotive chime reference](https://source.android.com/docs/automotive/sdv/display-safety/chimes)

## Build and run

Use a Linux x86_64 host with [QNX SDP 8.0](https://www.qnx.com/developers/docs/8.0/), the QNX x86_64 toolchain (`qcc -Vgcc_ntox86_64`), `mkqnximage`, QEMU with KVM access, OpenSSH client tools, Bash, Python 3 and curl. Install the SDK through QNX Software Center. The default SDK path is `~/qnx800`. Set `QNX_SDP_DIR` if the SDK lives elsewhere.

Before the first run, review the model and tokenizer notices in [THIRD_PARTY.md](THIRD_PARTY.md).

```bash
./build.sh                       # Cross-compile the four QNX programs into .build/
./run_demo.sh                    # Reproduce the two trials used for the listening clips
./run_demo.sh --trial on current  # Run one mixed-load trial
./run_demo.sh --matrix           # Run all 27 mixed-load trials
./run_demo.sh --scene            # Run the three-warning overlap
./run_demo.sh --shell            # Open a QNX shell to run the alerts by hand
./run_demo.sh --flood            # Run all nine low-priority media flood trials
./run_demo.sh --matrix --cpus 2  # Repeat the 27 trials on two vCPUs
./run_demo.sh --ttft             # Time the first token under overlapping alerts
```

The first run fetches approximately 61 MB for model weights and the matching tokenizer. The runner uses a fresh guest with one x86_64 vCPU and 2 GiB of RAM. SSH is forwarded to a temporary loopback port. Each watch line shows how many turn events arrived since the previous update, how many have arrived overall, how many exceeded 20 ms, the maximum latency, and cumulative generation speed. The two-trial run writes `baseline-results.md` and regenerates the listening clips from its traces. Re-running preserves earlier output in a local backup directory.

[Codelab: Hear priority inversion on QNX 8.0 in QEMU](docs/codelab.md)

## License

Chime uses [Apache 2.0](LICENSE). The bundled inference code and the separately downloaded model are documented in [third-party notices](THIRD_PARTY.md).
