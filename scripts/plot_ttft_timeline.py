#!/usr/bin/env python3
"""Plot turn-beat lateness and assistant first-token waits on one time axis.

Usage: python3 -I scripts/plot_ttft_timeline.py logs/v6 docs/img/ttft_timeline.png [repeat]
Reads logs/v6/long-<mode>-r<repeat>.csv (turn beats) and
logs/v6/traces/long-<mode>-r<repeat>/ttft.csv (assistant requests).
"""
import csv
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

MODES = (("off", "Fixed low", "#d98b2b"), ("on", "Inheritance", "#1f9e74"), ("high", "Fixed high", "#4a78c2"))


def rows(path):
    with open(path) as source:
        return list(csv.DictReader(source))


def main(root, out, repeat="1"):
    root = Path(root)
    fig, axes = plt.subplots(3, 1, figsize=(12, 7.2), sharex=True, constrained_layout=True)
    for ax, (mode, name, color) in zip(axes, MODES):
        beats = rows(root / f"long-{mode}-r{repeat}.csv")
        asks = rows(root / "traces" / f"long-{mode}-r{repeat}" / "ttft.csv")
        origin = int(beats[0]["target_ns"])
        for ask in asks:
            start = (int(ask["scheduled_ns"]) - origin) / 1e9
            first = (int(ask["first_token_ns"]) - origin) / 1e9
            ax.axvspan(start, first, ymin=0.0, ymax=1.0, color=color, alpha=0.10, lw=0)
            ax.plot([first], [0.6], marker="v", color=color, ms=6)
        xs = [(int(b["target_ns"]) - origin) / 1e9 for b in beats]
        late = [max(float(b["late_ms"]), 0.5) for b in beats]
        missed = [x > 20 for x in late]
        ax.scatter([x for x, m in zip(xs, missed) if not m], [y for y, m in zip(late, missed) if not m],
                   s=10, color="#6b7780", label="turn beat on time")
        ax.scatter([x for x, m in zip(xs, missed) if m], [y for y, m in zip(late, missed) if m],
                   s=16, color="#c0392b", label="turn beat over 20 ms")
        ax.axhline(20, color="#c0392b", lw=0.8, ls="--")
        ax.set_yscale("log")
        ax.set_ylim(0.4, 1500)
        n_late = sum(missed)
        ttft = sorted(float(a["ttft_ms"]) for a in asks)
        median = ttft[len(ttft) // 2] if len(ttft) % 2 else (ttft[len(ttft) // 2 - 1] + ttft[len(ttft) // 2]) / 2
        ax.set_title(f"{name}: {n_late}/{len(beats)} turn beats over 20 ms, median first token {median:.1f} ms",
                     loc="left", fontsize=11)
        ax.set_ylabel("turn lateness (ms)")
        ax.grid(axis="y", alpha=0.25)
    axes[-1].set_xlabel("seconds since the first scheduled turn beat")
    axes[0].legend(loc="upper right", fontsize=9, frameon=False)
    fig.suptitle(f"Long-prompt run r{repeat}, one vCPU. Shaded: each assistant request until its first token (▼).",
                 fontsize=11, x=0.01, ha="left")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=150)


if __name__ == "__main__":
    main(*sys.argv[1:])
