#!/usr/bin/env python3
import argparse
import array
import csv
import math
from pathlib import Path
import re
import statistics
import sys
import wave

FIELDS = "beat,target_ns,sent_ns,served_ns,replied_ns,late_ms".split(",")
PERIOD_NS = 333_000_000
LATE_NS = 20_000_000
RATE = 48_000
DURATION_NS = 10_000_000_000


def read_beats(path):
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != FIELDS:
            raise ValueError(f"{path}: invalid CSV header")
        rows = [{name: int(row[name]) for name in FIELDS[:-1]}
                | {"late_ms": float(row["late_ms"])} for row in reader]

    if len(rows) != 91:
        raise ValueError(f"{path}: expected 91 beats, got {len(rows)}")
    first = rows[0]["target_ns"]
    for i, row in enumerate(rows):
        target, sent, served, replied = (row[field] for field in FIELDS[1:5])
        valid_sequence = row["beat"] == i + 1 and target == first + i * PERIOD_NS
        valid_times = target <= sent <= served <= replied
        valid_late = math.isclose(row["late_ms"], (served - target) / 1e6,
                                  abs_tol=0.00000051, rel_tol=0)
        if not (valid_sequence and valid_times and valid_late):
            raise ValueError(f"{path}: invalid beat {i + 1}")
    return rows


def frame_positions(rows):
    origin = rows[0]["target_ns"]
    for row in rows:
        elapsed = row["served_ns"] - origin
        if elapsed < DURATION_NS:
            yield (elapsed * RATE + 500_000_000) // 1_000_000_000


def make_audio(rows, path):
    frames = array.array("h", [0]) * (RATE * 10)
    click = []
    for i in range(RATE * 5 // 1000):
        t = i / RATE
        attack = min(1.0, (i + 1) / 5)
        decay = math.exp(-850 * t)
        tone = 0.68 * math.cos(2 * math.pi * 1800 * t)
        tone += 0.32 * math.cos(2 * math.pi * 4600 * t)
        click.append(round(19000 * attack * decay * tone))
    for start in frame_positions(rows):
        for offset, sample in enumerate(click[:len(frames) - start]):
            value = frames[start + offset] + sample
            frames[start + offset] = max(-32768, min(32767, value))
    if sys.byteorder != "little":
        frames.byteswap()
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        stream.writeframes(frames.tobytes())


def stats(rows):
    lateness = [row["served_ns"] - row["target_ns"] for row in rows]
    served = [row["served_ns"] for row in rows]
    jitter = [abs(b - a - PERIOD_NS) / 1e6 for a, b in zip(served, served[1:])]
    origins = [row["served_ns"] for row in rows
               if row["served_ns"] - rows[0]["target_ns"] < DURATION_NS]
    audible_error = max(abs(b - a - PERIOD_NS) for a, b in zip(origins, origins[1:]))
    return len(rows), sum(x > LATE_NS for x in lateness), max(lateness) / 1e6, statistics.mean(jitter), audible_error


MODES = ("on", "off")
AI_WINDOWS = 77
AI_PERIOD_NS = 389_000_000
AI_LEAD_NS = 20_000_000
AI_BUDGET_NS = 280_000_000
TRIAL_NS = 30_000_000_000
ROUTINE_DRAIN_NS = 5_000_000_000


def read_fields(path, fields):
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != fields.split(","):
            raise ValueError(f"{path}: invalid CSV header")
        return list(reader)


def device_metrics(directory, mode, beats):
    path = directory / "logs" / "telemetry" / f"{mode}.device.csv"
    records = read_fields(path, "pid,command,started_ns,served_ns,priority")
    if [row["command"] for row in records] != ["belt", "adas"] + ["turn"] * len(beats):
        raise ValueError(f"{path}: incorrect warning command trace")
    invalid_write = (path.parent / f"{mode}.invalid.log").read_text()
    if "Invalid argument" not in invalid_write:
        raise ValueError(f"{path}: unknown warning command did not return EINVAL")
    priorities = set()
    starts = []
    for event, beat in zip(records[2:], beats):
        started, served = int(event["started_ns"]), int(event["served_ns"])
        if not (beat["sent_ns"] <= started <= served == beat["served_ns"]):
            raise ValueError(f"{path}: device event mismatch at beat {beat['beat']}")
        priorities.add(int(event["priority"]))
        starts.append(started)
    return priorities, starts


def inference_metrics(directory, mode, epoch):
    path = directory / "logs" / "telemetry" / f"{mode}.ai.csv"
    records = read_fields(path, "window,finished_ns,cpu_ns,tokens,forwards")
    if len(records) != AI_WINDOWS:
        raise ValueError(f"{path}: expected {AI_WINDOWS} inference windows")
    total_cpu = tokens = forwards = 0
    for index, row in enumerate(records):
        window, end, cpu, new_tokens, new_forwards = (int(value) for value in row.values())
        release = epoch - AI_LEAD_NS + index * AI_PERIOD_NS
        if not (window == index + 1 and release + cpu <= end <= epoch + TRIAL_NS
                and AI_BUDGET_NS <= cpu < AI_PERIOD_NS
                and 0 <= new_tokens - tokens <= new_forwards - forwards
                and new_forwards > forwards):
            raise ValueError(f"{path}: invalid inference window {window}")
        total_cpu += cpu
        tokens, forwards = new_tokens, new_forwards
    if not tokens or not (path.parent / f"{mode}.stories.txt").read_text().strip():
        raise ValueError(f"{path}: no generated story tokens")
    return total_cpu / 1e9, tokens, forwards


def check_watch(path, mode, comparison):
    lines = [line for line in path.read_text().splitlines()
             if line.startswith("CHIME WATCH") or re.match(r"^\d+\.\d+s \|", line)]
    label = "fixed HIGH" if mode == "high" else f"inheritance {mode.upper()}"
    if len(lines) != 31 or label not in lines[0]:
        raise ValueError(f"{path}: expected one watch update per trial second")
    match = re.search(r"/\s*(\d+)\s*\| >20 ms\s+(\d+)\s*\| max\s+([.\d]+) ms"
                      r" \| AI\s+([.\d]+) tok/s$", lines[-1])
    beats, late, maximum = comparison[:3]
    if (not match or int(match[1]) != beats or int(match[2]) != late
            or not math.isclose(float(match[3]), maximum, abs_tol=0.00051)
            or float(match[4]) <= 0):
        raise ValueError(f"{path}: final display disagrees with QNX traces")


def report(directory):
    runs = {mode: read_beats(directory / "logs" / f"{mode}.csv") for mode in MODES}
    uname = (directory / "logs" / "guest.txt").read_text().strip()
    if not re.fullmatch(r"QNX\s+\S+\s+8\.0(?:\.\d+)?\s+[^\n]+", uname):
        raise ValueError("expected uname -a from QNX 8.0")

    comparison = {mode: stats(rows) for mode, rows in runs.items()}
    devices = {mode: device_metrics(directory, mode, rows) for mode, rows in runs.items()}
    priorities = {mode: device[0] for mode, device in devices.items()}
    inference = {mode: inference_metrics(directory, mode, rows[0]["target_ns"])
                 for mode, rows in runs.items()}
    for mode in MODES:
        check_watch(directory / f"watch_{mode}.txt", mode, comparison[mode])
        make_audio(runs[mode], directory / f"chime_{mode}.wav")

    on, off = (comparison[mode] for mode in MODES)
    cpu_on, cpu_off = (inference[mode][0] for mode in MODES)
    matched_load = abs(cpu_off - cpu_on) <= 0.05 * max(cpu_on, cpu_off)
    expected_priorities = priorities == {"on": {30}, "off": {10}}
    reproduced = (matched_load and expected_priorities and on[1] == 0 and off[1] > on[1]
                  and off[2] - on[2] > 20 and off[4] - on[4] > LATE_NS)
    decision = "reproduced" if reproduced else "did not reproduce"
    worst_mode = max(MODES, key=lambda mode: comparison[mode][2])
    worst = max(runs[worst_mode], key=lambda row: row["late_ms"])
    origin = runs[worst_mode][0]["target_ns"]
    request = (worst["sent_ns"] - origin) / 1e6
    waiting = (worst["served_ns"] - worst["sent_ns"]) / 1e6
    output = (worst["served_ns"] - origin) / 1e6
    handler_start = devices[worst_mode][1][worst["beat"] - 1]
    queue_time = (handler_start - worst["sent_ns"]) / 1e6
    service_time = (worst["served_ns"] - handler_start) / 1e6
    labels = {"on": "On", "off": "Off"}
    summary = [
        "# Turn-signal timing baseline", "", f"Priority inversion {decision}.", "",
        "| Priority inheritance | Turns | Turns >20 ms late | Max lateness (ms) | Mean interval error (ms) | Model tokens/s |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for mode in MODES:
        count, late, maximum, jitter, _ = comparison[mode]
        tps = inference[mode][1] / (TRIAL_NS / 1e9)
        summary.append(f"| {labels[mode]} | {count} | {late} | {maximum:.3f} | {jitter:.3f} | {tps:.2f} |")
    summary.extend([
        "", f"`{uname}`", "",
        f"Turn {worst['beat']} was the latest, with inheritance {labels[worst_mode].lower()}. "
        f"It completed {worst['late_ms']:.3f} ms after its target. At 50 km/h, "
        f"a car would travel about {worst['late_ms'] / 1000 * 50 / 3.6:.2f} m in that time.", "",
        "| Request (ms) | Request to completion (ms) | Simulated audio work complete (ms) |", "|---:|---:|---:|",
        f"| {request:.3f} | {waiting:.3f} | {output:.3f} |", "",
        "Request and completion times are measured from the first scheduled turn. "
        f"The handler started {queue_time:.3f} ms after the request and "
        f"finished {service_time:.3f} ms later.", "",
        "[Inheritance on audio](chime_on.wav) · [Inheritance off audio](chime_off.wav) · "
        "[On watch output](watch_on.txt) · [Off watch output](watch_off.txt)", "",
        "Both 10-second clips start at the first scheduled turn and place a synthesized 5 ms click at each "
        "completion recorded by QNX. The guest simulates audio work using 2 ms of thread CPU time.", "",
        "## Test conditions", "",
        "- Each 30-second trial runs on one QNX 8.0 vCPU in QEMU/KVM. The client schedules turns every 333 ms.",
        "- Both trials use the same stories15M model, prompt and seed. The model targets about 280 ms of CPU "
        "time per 389 ms window. Throughput is generated tokens divided by 30 seconds.",
    ])
    for mode in MODES:
        cpu, tokens, forwards = inference[mode]
        priority = ", ".join(map(str, sorted(priorities[mode])))
        summary.append(f"- Inheritance {labels[mode].lower()}: {cpu:.3f} s of model CPU time, "
                       f"{tokens} tokens, {forwards} forward passes, and handler priority {priority}.")
    summary.extend([
        "- Both trials accept seat-belt and driver-assistance commands and reject an unknown command.",
        "- Mean interval error averages the absolute deviation from 333 ms between consecutive completions. "
        f"The largest interval error in the first 10 seconds was {on[4] / 1e6:.3f} ms with inheritance on "
        f"and {off[4] / 1e6:.3f} ms with it off.",
        "- A reproduction requires model CPU time within 5% across the trials, handler priorities of 30 on and 10 off, "
        "zero turns more than 20 ms late with inheritance on, and an increase of more than 20 ms in both the worst "
        "turn lateness and first-10-second interval error with inheritance off.",
        "", "## Run again", "", "```bash", "./run_demo.sh", "```", "",
    ])
    (directory / "baseline-results.md").write_text("\n".join(summary), encoding="utf-8")
    return 0 if reproduced else 3


LOAD_BUDGETS_NS = {"light": 100_000_000, "current": AI_BUDGET_NS, "heavy": 378_000_000}
TURN_PRIORITIES = {"on": 30, "off": 10, "high": 30}
ROUTINE_PRIORITIES = {"on": 15, "off": 10, "high": 30}
MEDIA_PRIORITIES = {"on": 10, "off": 10, "high": 30}
MEDIA_PERIOD_NS = 5_000_000


def notification_metrics(traces, kind, mode, first, period, count):
    media = kind == "media"
    expected_priority = (MEDIA_PRIORITIES if media else ROUTINE_PRIORITIES)[mode]
    allowed_priorities = {expected_priority}
    if mode == "on":
        allowed_priorities.update((30, 31))
        if media:
            allowed_priorities.add(15)
    sent = read_fields(traces / f"{kind}_sent.csv", "sequence,target_ns,sent_ns,enqueued_ns")
    served = read_fields(traces / f"{kind}_served.csv", "sequence,started_ns,served_ns,priority")
    if len(sent) != count or len(served) > count or (not media and len(served) != count):
        raise ValueError(f"{traces}: unexpected {kind} notification counts")

    requests = [tuple(map(int, row.values())) for row in sent]
    for seq, (sequence, target, submitted, queued) in enumerate(requests, 1):
        if not (sequence == seq and target == first + (seq - 1) * period
                and target <= submitted <= queued):
            raise ValueError(f"{traces}: invalid {kind} submission {seq}")

    priorities = []
    completions = []
    for request, row in zip(requests, served):
        sequence, target, submitted, _ = request
        handled, started, finished, priority = map(int, row.values())
        if not (sequence == handled and submitted <= started < finished
                and priority in allowed_priorities):
            raise ValueError(f"{traces}: invalid {kind} completion {sequence}")
        if completions and started < completions[-1][0]:
            raise ValueError(f"{traces}: overlapping {kind} completions")
        priorities.append(priority)
        completions.append((finished, finished - target))
    return requests, completions, priorities


def matrix_trial(directory, run, flood=False):
    trial = run["trial"]
    mode, load = run["mode"], run["load"]
    path = directory / f"{trial}.csv"
    traces = directory / "traces" / trial
    beats = read_beats(path)
    epoch = beats[0]["target_ns"]
    _, late, worst, *_ = stats(beats)
    devices = read_fields(traces / "device.csv", "pid,command,started_ns,served_ns,priority")
    if [row["command"] for row in devices] != ["belt", "adas"] + ["turn"] * len(beats):
        raise ValueError(f"{trial}: missing device writes")
    if "Invalid argument" not in (traces / "invalid.log").read_text():
        raise ValueError(f"{trial}: unknown command did not return EINVAL")
    turn_priorities = set()
    for device, beat in zip(devices[2:], beats):
        priority = int(device["priority"])
        turn_priorities.add(priority)
        if not (beat["sent_ns"] <= int(device["started_ns"]) <=
                int(device["served_ns"]) == beat["served_ns"]
                and (priority == TURN_PRIORITIES[mode] or (mode == "on" and priority == 31))):
            raise ValueError(f"{trial}: inconsistent turn work or priority at beat {beat['beat']}")

    _, routine, routine_priorities = notification_metrics(
        traces, "routine", mode, epoch + 17_000_000, 40_000_000, 725,
    )
    if routine[-1][0] > epoch + TRIAL_NS + ROUTINE_DRAIN_NS:
        raise ValueError(f"{trial}: routine notification exceeded drain limit")
    delays = [delay for _, delay in routine]

    windows = read_fields(traces / "ai.csv", "window,finished_ns,cpu_ns,tokens,forwards")
    if len(windows) != AI_WINDOWS:
        raise ValueError(f"{trial}: expected {AI_WINDOWS} inference windows")
    last_end = tokens = forwards = total_cpu = limited = 0
    budget = LOAD_BUDGETS_NS[load]
    for seq, row in enumerate(windows, 1):
        window, end, cpu, new_tokens, new_forwards = (int(value) for value in row.values())
        release = epoch - AI_LEAD_NS + (seq - 1) * AI_PERIOD_NS
        if not (window == seq and max(release, last_end) + cpu <= end <= epoch + TRIAL_NS
                and 0 < cpu and (cpu >= budget or end >= release + AI_PERIOD_NS)
                and 0 <= new_tokens - tokens <= new_forwards - forwards
                and new_forwards > forwards):
            raise ValueError(f"{trial}: invalid inference window {seq}")
        total_cpu += cpu
        limited += cpu < budget
        last_end, tokens, forwards = end, new_tokens, new_forwards
    if tokens <= 0 or not (traces / "stories.txt").read_text().strip():
        raise ValueError(f"{trial}: missing generated story")
    check_watch(traces / "watch.txt", mode, (len(beats), late, worst))
    result = [
        *run.values(), len(beats), late, f"{worst:.3f}", tokens, f"{tokens / 30:.2f}",
        f"{total_cpu / 1e9:.3f}", limited, len(delays), f"{max(delays) / 1e6:.3f}",
        f"{sorted(delays)[(len(delays) * 95 + 99) // 100 - 1] / 1e6:.3f}",
        "/".join(map(str, sorted(turn_priorities))), "/".join(map(str, sorted(set(routine_priorities)))),
        sum(p > ROUTINE_PRIORITIES[mode] for p in routine_priorities),
    ]
    if flood:
        sent, served, priorities = notification_metrics(
            traces, "media", mode, epoch, MEDIA_PERIOD_NS, TRIAL_NS // MEDIA_PERIOD_NS,
        )
        end = epoch + TRIAL_NS
        enqueued = sum(queued <= end for _, _, _, queued in sent)
        completed = sum(finished <= end for finished, _ in served)
        result.extend([
            len(sent), enqueued, completed, len(served) - completed,
            "/".join(map(str, sorted(set(priorities)))),
            priorities[:completed].count(MEDIA_PRIORITIES[mode]),
            f"{max(queued - target for _, target, _, queued in sent) / 1e6:.3f}",
        ])
    return result


def matrix_report(directory, output, output_format="csv", flood=False):
    uname = (directory / "guest.txt").read_text().strip()
    if not re.fullmatch(r"QNX\s+\S+\s+8\.0(?:\.\d+)?\s+[^\n]+", uname):
        raise ValueError("expected uname -a from QNX 8.0")
    index = "order,load,mode,repeat,trial"
    runs = read_fields(directory / "run_order.csv", index)
    loads = ("current",) if flood else tuple(LOAD_BUDGETS_NS)
    expected = {f"{load}-{mode}-r{repeat}" for load in loads
                for mode in TURN_PRIORITIES for repeat in range(1, 4)}
    if len(runs) != len(expected) or {run["trial"] for run in runs} != expected:
        raise ValueError("expected exactly three trials per load and mode")
    for seq, row in enumerate(runs, 1):
        if int(row["order"]) != seq or row["trial"] != f'{row["load"]}-{row["mode"]}-r{row["repeat"]}':
            raise ValueError("run order does not match trial labels")
    rows = [matrix_trial(directory, run, flood=flood) for run in runs]
    if output_format == "markdown":
        media_heading = " Media complete by 30 s |" if flood else ""
        print("| Load | Server | Run | Turns >20 ms | Max turn (ms) | Model tok/s | "
              "Routine p95 (ms) | Routine max (ms) |" + media_heading, file=output)
        print("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |" +
              (" ---: |" if flood else ""), file=output)
        labels = {"on": "Inheritance on", "off": "Fixed low", "high": "Fixed high"}
        for row in sorted(rows, key=lambda row: (tuple(LOAD_BUDGETS_NS).index(row[1]),
                                                  tuple(TURN_PRIORITIES).index(row[2]), row[3])):
            (_, load, mode, repeat, _, beats, late, worst, _, throughput, _, _, _,
             max_routine, p95_routine, *details) = row
            media_column = ""
            if flood:
                _, _, _, media_scheduled, _, media_served, *_ = details
                media_column = f" {media_served}/{media_scheduled} |"
            print(f"| {load.title()} | {labels[mode]} | {repeat} | {late}/{beats} | {worst} | "
                  f"{throughput} | {p95_routine} | {max_routine} |" + media_column, file=output)
        return 0
    writer = csv.writer(output, lineterminator="\n")
    columns = index.split(",") + [
        "beats", "over_20_ms", "max_turn_ms", "tokens", "tokens_per_s", "inference_cpu_s",
        "wall_limited_windows", "routine_count", "max_routine_ms", "p95_routine_ms",
        "turn_handler_priorities", "routine_handler_priorities", "routine_boosted",
    ]
    if flood:
        columns.extend([
            "media_scheduled", "media_enqueued_by_30s", "media_served_by_30s",
            "media_served_after_30s", "media_handler_priorities",
            "media_expected_priority_by_30s", "media_max_enqueue_lag_ms",
        ])
    writer.writerow(columns)
    writer.writerows(rows)
    return 0


def check_scene(directory):
    requests_path = directory / "scene_requests.csv"
    device_path = directory / "scene_device.csv"
    requests = read_fields(requests_path, "pid,command,sent_ns,replied_ns,priority")
    devices = read_fields(device_path, "pid,command,started_ns,served_ns,priority")
    if [row["command"] for row in requests] != ["turn", "belt", "adas"]:
        raise ValueError(f"{requests_path}: expected turn, belt, then adas in request order")
    if [row["command"] for row in devices] != ["turn", "adas", "belt"]:
        raise ValueError(f"{device_path}: expected turn, adas, then belt in handler order")
    source = {row["command"]: row for row in requests}
    sent = [int(row["sent_ns"]) for row in requests]
    first = devices[0]
    if not sent[0] <= int(first["started_ns"]) < sent[1] < sent[2] < int(first["served_ns"]):
        raise ValueError(f"{device_path}: both later warnings must arrive during the turn handler")
    previous_completion = 0
    priorities = {"turn": 30, "belt": 32, "adas": 35}
    for row in devices:
        command = row["command"]
        request = source[command]
        started, completed = int(row["started_ns"]), int(row["served_ns"])
        if not (row["pid"] == request["pid"]
                and int(row["priority"]) == int(request["priority"]) == priorities[command]
                and max(int(request["sent_ns"]), previous_completion) <= started
                < completed <= int(request["replied_ns"])):
            raise ValueError(f"{device_path}: inconsistent {command} event")
        previous_completion = completed
    print("QNX overlap verified. Request order turn, belt, adas. Handler order turn (30), adas (35), belt (32).")
    return 0


PROMPT_TOKENS = {"short": 10, "long": 92}
TTFT_REQUESTS = 12
TTFT_LEAD_NS = 50_000_000
TTFT_PERIOD_NS = 2_400_000_000
TTFT_REPLY_TOKENS = 24


def ttft_trial(directory, run):
    trial = run["trial"]
    mode, prompt = run["mode"], run["prompt"]
    path = directory / f"{trial}.csv"
    traces = directory / "traces" / trial
    beats = read_beats(path)
    epoch = beats[0]["target_ns"]
    _, late, worst, *_ = stats(beats)
    devices = read_fields(traces / "device.csv", "pid,command,started_ns,served_ns,priority")
    if [row["command"] for row in devices] != ["belt", "adas"] + ["turn"] * len(beats):
        raise ValueError(f"{trial}: missing device writes")
    if "Invalid argument" not in (traces / "invalid.log").read_text():
        raise ValueError(f"{trial}: unknown command did not return EINVAL")
    turn_priorities = set()
    for device, beat in zip(devices[2:], beats):
        priority = int(device["priority"])
        turn_priorities.add(priority)
        if not (beat["sent_ns"] <= int(device["started_ns"]) <=
                int(device["served_ns"]) == beat["served_ns"]
                and (priority == TURN_PRIORITIES[mode] or (mode == "on" and priority == 31))):
            raise ValueError(f"{trial}: inconsistent turn work or priority at beat {beat['beat']}")

    _, routine, _ = notification_metrics(
        traces, "routine", mode, epoch + 17_000_000, 40_000_000, 725,
    )
    if routine[-1][0] > epoch + TRIAL_NS + ROUTINE_DRAIN_NS:
        raise ValueError(f"{trial}: routine notification exceeded drain limit")
    routine_delays = [delay for _, delay in routine]

    sent, served, media_priorities = notification_metrics(
        traces, "media", mode, epoch, MEDIA_PERIOD_NS, TRIAL_NS // MEDIA_PERIOD_NS,
    )
    end_ns = epoch + TRIAL_NS
    media_completed = sum(finished <= end_ns for finished, _ in served)

    ai_rows = read_fields(traces / "ai.csv", "window,finished_ns,cpu_ns,tokens,forwards")
    ttft_rows = read_fields(
        traces / "ttft.csv",
        "request,prompt_tokens,reply_tokens,scheduled_ns,started_ns,"
        "first_token_ns,finished_ns,prefill_cpu_ns,total_cpu_ns,ttft_ms,total_ms",
    )
    if len(ai_rows) != TTFT_REQUESTS or len(ttft_rows) != TTFT_REQUESTS:
        raise ValueError(f"{trial}: expected {TTFT_REQUESTS} request rows")

    expected_prompt_tokens = PROMPT_TOKENS[prompt]
    forwards_per_req = expected_prompt_tokens + TTFT_REPLY_TOKENS - 1
    last_finished = 0
    ttfts = []
    totals = []
    prefill_cpus = []
    for seq, (ai_row, row) in enumerate(zip(ai_rows, ttft_rows), 1):
        req = int(row["request"])
        prompt_tok = int(row["prompt_tokens"])
        reply_tok = int(row["reply_tokens"])
        scheduled = int(row["scheduled_ns"])
        started = int(row["started_ns"])
        first_token = int(row["first_token_ns"])
        finished = int(row["finished_ns"])
        prefill_cpu = int(row["prefill_cpu_ns"])
        total_cpu = int(row["total_cpu_ns"])
        ttft_ms = float(row["ttft_ms"])
        total_ms = float(row["total_ms"])
        expected_sched = epoch + TTFT_LEAD_NS + (seq - 1) * TTFT_PERIOD_NS
        if not (req == seq and prompt_tok == expected_prompt_tokens
                and reply_tok == TTFT_REPLY_TOKENS and scheduled == expected_sched
                and max(scheduled, last_finished) <= started < first_token < finished <= end_ns
                and 0 < prefill_cpu < total_cpu
                and started + prefill_cpu <= first_token
                and started + total_cpu <= finished
                and math.isclose(ttft_ms, (first_token - scheduled) / 1e6, abs_tol=0.00000051, rel_tol=0)
                and math.isclose(total_ms, (finished - scheduled) / 1e6, abs_tol=0.00000051, rel_tol=0)
                and int(ai_row["window"]) == seq
                and int(ai_row["finished_ns"]) == finished
                and int(ai_row["cpu_ns"]) == total_cpu
                and int(ai_row["tokens"]) == seq * TTFT_REPLY_TOKENS
                and int(ai_row["forwards"]) == seq * forwards_per_req):
            raise ValueError(f"{trial}: invalid first-token request {seq}")
        last_finished = finished
        ttfts.append((first_token - scheduled) / 1e6)
        totals.append((finished - scheduled) / 1e6)
        prefill_cpus.append(prefill_cpu / 1e6)

    story_text = (traces / "stories.txt").read_text()
    if not story_text.strip():
        raise ValueError(f"{trial}: missing generated responses")
    check_watch(traces / "watch.txt", mode, (len(beats), late, worst))
    p95_idx = (len(ttfts) * 95 + 99) // 100 - 1
    routine_p95_idx = (len(routine_delays) * 95 + 99) // 100 - 1
    row_out = [
        *run.values(), len(beats), late, f"{worst:.3f}",
        TTFT_REQUESTS, expected_prompt_tokens, TTFT_REQUESTS * TTFT_REPLY_TOKENS,
        f"{statistics.median(ttfts):.3f}", f"{sorted(ttfts)[p95_idx]:.3f}", f"{max(ttfts):.3f}",
        f"{statistics.median(prefill_cpus):.3f}",
        f"{statistics.median(totals):.3f}", f"{max(totals):.3f}",
        f"{sorted(routine_delays)[routine_p95_idx] / 1e6:.3f}", f"{max(routine_delays) / 1e6:.3f}",
        len(sent), media_completed,
        "/".join(map(str, sorted(turn_priorities))),
        "/".join(map(str, sorted(set(media_priorities)))),
        media_priorities[:media_completed].count(MEDIA_PRIORITIES[mode]),
    ]
    return row_out, story_text


def ttft_report(directory, output, output_format="csv"):
    uname = (directory / "guest.txt").read_text().strip()
    if not re.fullmatch(r"QNX\s+\S+\s+8\.0(?:\.\d+)?\s+[^\n]+", uname):
        raise ValueError("expected uname -a from QNX 8.0")
    index = "order,prompt,mode,repeat,trial"
    runs = read_fields(directory / "run_order.csv", index)
    expected = {f"{prompt}-{mode}-r{repeat}" for prompt in PROMPT_TOKENS
                for mode in TURN_PRIORITIES for repeat in range(1, 4)}
    if len(runs) != len(expected) or {run["trial"] for run in runs} != expected:
        raise ValueError("expected exactly three trials per prompt length and mode")
    for seq, row in enumerate(runs, 1):
        if int(row["order"]) != seq or row["trial"] != f'{row["prompt"]}-{row["mode"]}-r{row["repeat"]}':
            raise ValueError("run order does not match trial labels")
    evaluated = [ttft_trial(directory, run) for run in runs]
    stories_by_prompt = {}
    for run, (_, story_text) in zip(runs, evaluated):
        prompt = run["prompt"]
        if prompt in stories_by_prompt and stories_by_prompt[prompt] != story_text:
            raise ValueError(f"{run['trial']}: generated responses diverged across {prompt} runs")
        stories_by_prompt[prompt] = story_text
    rows = [row for row, _ in evaluated]
    if output_format == "markdown":
        print("| Prompt | Server | Run | Turns >20 ms | Max turn (ms) | "
              "TTFT median (ms) | TTFT max (ms) | Response median (ms) | "
              "Routine p95 (ms) | Media by 30 s |", file=output)
        print("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |", file=output)
        labels = {"on": "Inheritance on", "off": "Fixed low", "high": "Fixed high"}
        for row in sorted(rows, key=lambda row: (tuple(PROMPT_TOKENS).index(row[1]),
                                                  tuple(TURN_PRIORITIES).index(row[2]), row[3])):
            (_, prompt, mode, repeat, _, beats, late, worst, _, _, _,
             ttft_med, _, ttft_max, _, resp_med, _, p95_routine, _,
             media_sched, media_done, *_) = row
            print(f"| {prompt.title()} | {labels[mode]} | {repeat} | {late}/{beats} | {worst} | "
                  f"{ttft_med} | {ttft_max} | {resp_med} | {p95_routine} | "
                  f"{media_done}/{media_sched} |", file=output)
        return 0
    writer = csv.writer(output, lineterminator="\n")
    columns = index.split(",") + [
        "beats", "over_20_ms", "max_turn_ms", "requests", "prompt_tokens", "reply_tokens",
        "ttft_median_ms", "ttft_p95_ms", "ttft_max_ms", "prefill_cpu_median_ms",
        "response_median_ms", "response_max_ms", "p95_routine_ms", "max_routine_ms",
        "media_scheduled", "media_served_by_30s",
        "turn_handler_priorities", "media_handler_priorities", "media_expected_priority_by_30s",
    ]
    writer.writerow(columns)
    writer.writerows(rows)
    return 0


def main():
    parser = argparse.ArgumentParser(description="Validate QNX traces and render their audible A/B.")
    parser.add_argument("directory", type=Path)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--matrix", action="store_true", help="validate and summarize the 27 mixed-load trials")
    action.add_argument("--flood", action="store_true", help="validate and summarize the nine media flood trials")
    action.add_argument("--ttft", action="store_true", help="validate and summarize the 18 first-token trials")
    action.add_argument("--scene", action="store_true", help="validate the three-warning overlap")
    parser.add_argument("--format", choices=("csv", "markdown"), default="csv")
    args = parser.parse_args()
    try:
        if args.matrix:
            return matrix_report(args.directory, sys.stdout, args.format)
        if args.flood:
            return matrix_report(args.directory, sys.stdout, args.format, flood=True)
        if args.ttft:
            return ttft_report(args.directory, sys.stdout, args.format)
        if args.scene:
            return check_scene(args.directory)
        return report(args.directory)
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
