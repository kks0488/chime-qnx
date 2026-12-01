# Chime measurements

Chime runs a cabin alert service and TinyStories inference on one QNX 8.0.0 vCPU in QEMU/KVM. A turn event is late when it reaches **simulated audio work complete** more than 20 ms after its scheduled time. The threshold belongs to this demo. Each alert simulates about 2 ms of thread CPU work in an audio backend.

**Inheritance cut missed turn deadlines at all three loads.** Fixed low → inheritance on, out of 273 scheduled turns per load, was 61 → 0 at light, 187 → 2 at current, and 260 → 1 at heavy.

**Fixed high traded throughput for faster alerts under heavy load.** It missed 0/273 turn deadlines. Its worst routine delay was 213.591 ms, compared with 25.600 seconds with inheritance. Median model throughput across the three runs fell from 102.67 to 99.03 tokens/s (3.5%).

In each heavy fixed-high run, 75 of 77 inference windows reached the wall-clock limit before the model spent its target CPU time. With inheritance the model reached its target in all 77 windows in each run. The CPU and window counts are in the summary CSV.

[Summary CSV](../logs/v3/summary.csv) · [Run order](../logs/v3/run_order.csv) · [QNX guest identification](../logs/v3/guest.txt) · [QNX serial output](../logs/v3/evidence/console_serial.txt)

## Mixed-load results

Each trial schedules 91 turn beats at 333 ms intervals and 725 routine notifications at 40 ms intervals during a 30-second inference interval. The notification schedule fixes the count at 725, starting 17 ms after the first scheduled beat and ending at 28.977 s (17 ms + 724 × 40 ms). Routine latency runs from scheduled release to completion. The 95th percentile is the 689th shortest of the 725 routine latencies. Throughput is generated tokens divided by 30 seconds. The low-priority watcher displays a running rate using its own elapsed time and can fall behind under sustained load.

| Load | Server | Run | Turns >20 ms | Max turn (ms) | Model tok/s | Routine p95 (ms) | Routine max (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Light | Inheritance on | 1 | 0/91 | 4.936 | 27.50 | 86.012 | 111.030 |
| Light | Inheritance on | 2 | 0/91 | 4.938 | 27.77 | 87.174 | 109.926 |
| Light | Inheritance on | 3 | 0/91 | 4.944 | 27.50 | 87.805 | 110.185 |
| Light | Fixed low | 1 | 21/91 | 110.197 | 27.37 | 91.765 | 107.966 |
| Light | Fixed low | 2 | 20/91 | 106.694 | 27.97 | 89.949 | 110.262 |
| Light | Fixed low | 3 | 20/91 | 110.144 | 26.83 | 90.956 | 111.541 |
| Light | Fixed high | 1 | 0/91 | 4.734 | 27.20 | 2.682 | 3.961 |
| Light | Fixed high | 2 | 0/91 | 4.878 | 27.83 | 2.837 | 3.953 |
| Light | Fixed high | 3 | 0/91 | 4.332 | 27.70 | 2.292 | 3.341 |
| Current | Inheritance on | 1 | 0/91 | 6.605 | 76.00 | 246.403 | 282.323 |
| Current | Inheritance on | 2 | 1/91 | 59.474 | 76.53 | 246.450 | 285.507 |
| Current | Inheritance on | 3 | 1/91 | 61.113 | 75.97 | 247.442 | 284.118 |
| Current | Fixed low | 1 | 63/91 | 284.541 | 76.00 | 272.664 | 290.527 |
| Current | Fixed low | 2 | 62/91 | 290.158 | 75.77 | 270.824 | 288.711 |
| Current | Fixed low | 3 | 62/91 | 285.381 | 76.93 | 269.705 | 291.818 |
| Current | Fixed high | 1 | 0/91 | 4.344 | 76.47 | 2.280 | 116.902 |
| Current | Fixed high | 2 | 0/91 | 4.946 | 76.10 | 2.894 | 3.931 |
| Current | Fixed high | 3 | 0/91 | 4.129 | 77.13 | 2.079 | 3.117 |
| Heavy | Inheritance on | 1 | 1/91 | 162.683 | 102.60 | 24058.963 | 25195.680 |
| Heavy | Inheritance on | 2 | 0/91 | 4.243 | 102.67 | 22985.517 | 24160.838 |
| Heavy | Inheritance on | 3 | 0/91 | 4.300 | 104.50 | 24387.323 | 25600.483 |
| Heavy | Fixed low | 1 | 85/91 | 763.815 | 100.70 | 24065.622 | 25276.396 |
| Heavy | Fixed low | 2 | 87/91 | 710.063 | 103.83 | 23705.663 | 24878.835 |
| Heavy | Fixed low | 3 | 88/91 | 1035.796 | 102.93 | 24981.682 | 26116.973 |
| Heavy | Fixed high | 1 | 0/91 | 4.839 | 98.77 | 2.795 | 3.854 |
| Heavy | Fixed high | 2 | 0/91 | 4.206 | 99.03 | 2.139 | 213.591 |
| Heavy | Fixed high | 3 | 0/91 | 4.880 | 99.27 | 2.803 | 3.870 |

### How the test works

- **Inheritance on** starts the receiver at priority 10 and lets the kernel raise it on message or pulse delivery. **Fixed low** pins the receiver at 10. **Fixed high** pins it at 30. Both fixed settings use the same channel flag. The turn client runs at 30 and the model at 20.
- The routine load represents low-urgency notifications sharing the same audio work. A priority-31 client releases QNX pulses at priority 15. Releasing them asynchronously keeps their planned timing independent of how quickly the service handles them. The raw trace records the effective priority at handler entry. With inheritance on, a pending higher-priority event can already have boosted the receiver at that point. [QNX priority inheritance](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.sys_arch/topic/ipc_Priority_inheritance_messages.html) · [ChannelCreate](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/channelcreate.html) · [MsgSendPulse](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgsendpulse.html)
- The same checkpoint, prompt and sampling seed drive each trial. The model targets 100, 280 or 378 ms of thread CPU time per 389 ms window for light, current and heavy. It stops starting new inference steps once the CPU target or next window boundary is reached. An in-flight forward pass can finish past either boundary. Keeping the wall-clock budget fixed lets time spent serving alerts reduce how much generation fits under heavy load.
- A single QNX guest runs all nine load/setting pairs once in each of three rounds. The pair order rotates across rounds. Work remaining at the end of the 30-second interval can drain so its delay is included. Each trial uses a fresh alert service and model. The raw timestamps come from the guest monotonic clock.
- These observations describe this Chime configuration on a shared Linux host. The trace ends in the application. Testing in a vehicle would add the production audio stack, speaker and cabin conditions.

### Reproduce and audit

```bash
./run_demo.sh --trial on current
./run_demo.sh --matrix
python3 -I scripts/analyze.py --matrix logs/v3 | diff -u logs/v3/summary.csv -
python3 -I scripts/analyze.py --matrix logs/v3 --format markdown
```

A complete matrix takes roughly 17 minutes plus guest setup. The matrix runner preserves a previous result directory locally. For each label in [run_order.csv](../logs/v3/run_order.csv), open the matching beat CSV in [logs/v3](../logs/v3/) and the [per-trial traces](../logs/v3/traces/). The beat CSV records scheduled, sent, completed and replied times. The device CSV records handler start and priority. Routine send and service CSVs join by sequence. The inference CSV gives cumulative tokens and per-window CPU time. The verifier checks every trial and recomputes the tables.

## Three warnings overlap

The demonstration stages a driver signaling a turn while approaching a lane marking with the seat belt unfastened. A timed 80 ms hold in the first turn handler gives both later writes time to queue in QNX. The three requests use the same device and single handler.

All times are relative to the first client write.

| Warning | Request order | Sent (ms) | Handler order | Handler start (ms) | Simulated audio work complete (ms) | Handler entry priority |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Turn signal | 1 | 0.000 | 1 | 0.016 | 83.021 | 30 |
| Seat belt | 2 | 9.996 | 3 | 85.344 | 87.353 | 32 |
| Driver assistance (ADAS) | 3 | 19.995 | 2 | 83.059 | 85.060 | 35 |

The assistance write queued after the belt write and began before it. The first turn handler was already in flight, so both later writes waited for it to finish. The live console offsets start at the scheduled scene start.

```bash
./run_demo.sh --scene
python3 -I scripts/analyze.py --scene logs/v3/evidence
```

[Request trace](../logs/v3/evidence/scene_requests.csv) · [Handler trace](../logs/v3/evidence/scene_device.csv) · [Serial output](../logs/v3/evidence/console_serial.txt)

After the overlap, a separate current-load run on the same QNX serial console with inheritance enabled recorded 0/91 turns late, a peak of 4.213 ms and 75.90 tokens/s. [Beat trace](../logs/v3/evidence/console_trial/beats.csv) · [Inference trace](../logs/v3/evidence/console_trial/ai.csv)

To record the console, run `./scripts/capture_console.sh` on Linux with Xvfb, `xwininfo`, FFmpeg and the system Python bindings for GTK 3 and VTE. The script prints the paths to the capture and its corresponding QNX traces.

## Listening-clip baseline

These earlier two trials omit the routine notification stream. Their synthesized clicks use the QNX completion timestamps. The v3 matrix above uses a mixed workload.

| Setting | Turns >20 ms | Max turn (ms) | Mean interval error (ms) | Model tok/s |
| --- | ---: | ---: | ---: | ---: |
| Inheritance on | 0/91 | 2.279 | 0.012 | 72.63 |
| Fixed low | 61/91 | 287.020 | 76.754 | 72.77 |

Fixed-low beat 43 was scheduled at 13,986.000 ms and sent at 13,986.227 ms, relative to the first scheduled beat. It reached **simulated audio work complete** at 14,273.020 ms. About 284.793 ms elapsed from the request to handler entry and 2.001 ms from handler entry to completion. At a hypothetical 50 km/h, the 287.020 ms lateness corresponds to about 3.99 m of travel.

[ON beat trace](../logs/on.csv) · [OFF beat trace](../logs/off.csv) · [OFF handler trace](../logs/telemetry/off.device.csv) · [Listening clips](../README.md#listen) · [Codelab](codelab.md)

The [codelab session](../logs/v3/evidence/codelab.txt) records the two extra writes in a QNX shell with `/dev/chime` active. Both writes completed and appear as `belt` and `adas` in the device trace.

## Low-priority media flood

With the media load, inheritance and the fixed-high server both finished all 273 turns within 20 ms. Their worst turn delays were 4.999 ms and 6.950 ms. Median model throughput was 75.17 tokens/s with inheritance and 55.00 tokens/s with fixed high, a 36.7% advantage for inheritance in this benchmark. At the same model load in v3, before adding media traffic, those medians were 76.00 and 76.47 tokens/s.

With the server fixed at priority 10, the model generated a median of 74.90 tokens/s and 191 of 273 turns took longer than 20 ms. Fixed low completed 3,122–3,141 of 6,000 media requests within each 30-second trial.

Inheritance completed 3,125–3,136 of 6,000 media requests within each 30-second trial. Fixed high completed all 6,000 in all three runs and also gave routine alerts a lower p95, 2.867 ms versus 272.790 ms with inheritance, using the median of the three per-run p95 values. The handler entered at priority 10 for 9,385 of 9,388 in-window media completions with inheritance. Under fixed high, all 18,000 entered at priority 30.

In nine 30-second trials on one QNX 8.0.0 vCPU, Chime kept the v3 current model load, the 91 turns and the 725 routine notifications. It added 6,000 asynchronous media pulses at priority 10, one every 5 ms. Two milliseconds of CPU work per pulse makes that stream a demand of about 40% of one vCPU. A priority-31 sender kept the release schedule independent of the service backlog. The QNX kernel queued the work by message or pulse priority. Inheritance lets that priority affect the receiver, while both fixed settings pin the receiver even when the queued priorities differ. [QNX channel behavior](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/channelcreate.html) · [Pulse priority](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgsendpulse.html)

Media completions count through 30 seconds. The raw traces retain later completions as well. Turn latency ends when simulated audio work completes. Routine p95 and maximum use all 725 scheduled notifications per run. Model throughput uses the fixed 30-second interval. The low-priority live display can update later when media work is queued.

```bash
./run_demo.sh --flood
python3 -I scripts/analyze.py --flood logs/v4 | diff -u logs/v4/summary.csv -
python3 -I scripts/analyze.py --flood logs/v4 --format markdown
```

[Summary CSV](../logs/v4/summary.csv) · [Run order](../logs/v4/run_order.csv) · [QNX guest identification](../logs/v4/guest.txt) · [Per-trial traces](../logs/v4/traces/)
