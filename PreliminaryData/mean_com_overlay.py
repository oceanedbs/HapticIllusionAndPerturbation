#!/usr/bin/env python3
"""
Mean COM (or CoP) trajectory of one participant, conditions overlaid per block.

Usage:  python mean_com_overlay.py [session folder] [com|cop]
        (defaults: Guillaume_18_dec, com)

Input: the outputs of segment_trials.py for that session
    <session>/Segmented_trial/cond<file>_<name>/trials_summary.csv
    <session>/Segmented_trial/cond<file>_<name>/trials/<prefix>_trial_<t>.csv

Trials kept: valid and peak COM speed <= 60 cm/s (same as segment_trials.py).
Every segmented condition of the session is drawn (e.g. thigh vibration for
Guillaume); follow-up blocks get their own columns after the 6 main blocks.
Each COM path is centred at onset, in cm, mirrored so the movement goes to +x,
and resampled on 101 points of normalised time (0 = onset, 1 = target
validation), as in average_4_participants.py. The mean is taken across
trials, point by point.

CoP (signal "cop"): the combined force-plate CoP logged online (cop.*), i.e.
the two plates' CoPs weighted by their vertical forces. It comes in a frame
rotated 180 deg about the vertical relative to the Vicon markers (checked on
Guillaume: CoP x vs COM x r = -1.0 and slope ~ -1.2, y inverted as well), so
x and y are negated before centring. Each trial is resampled at 60 Hz and
low-passed (2nd-order Butterworth, 10 Hz, zero-lag), as for the COM speed in
segment_trials.py.

Figure (one column per block):
    top row    : mean path, y vs x
    bottom row : mean y vs normalised time
    shading    : ± 1 SD across trials (on y)

Output: <session>/Segmented_trial/mean_<signal>_overlay.png/.svg
"""

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.signal import butter, filtfilt

ROOT = Path(__file__).resolve().parent
DEFAULT_SESSION = "Guillaume_18_dec"
N_POINTS = 101
FS = 60.0   # Hz, uniform resampling before filtering (~ Vicon stream rate)
FC = 10.0   # Hz, CoP low-pass cut-off
# signal: (columns, sign applied to x and y to get the Vicon frame, filtered)
SIGNALS = {"com": (("com.0", "com.1"), 1.0, False),
           "cop": (("cop.0", "cop.1"), -1.0, True)}

# orange = without vibration, blue = with vibration (same as the other scripts)
STYLE = {"without_vibration": ("Without vibration", "tab:orange"),
         "with_vibration": ("With vibration", "tab:blue"),
         "thigh_vibration": ("Thigh vibration", "tab:green")}


def lowpass(t, v):
    """Resample v(t) at FS, zero-lag Butterworth at FC; returns (tu, vu)."""
    t, keep = np.unique(t, return_index=True)
    tu = np.arange(0.0, t[-1], 1.0 / FS)
    vu = np.interp(tu, t, v[keep])
    b, a = butter(2, FC / (FS / 2.0))
    return tu, (filtfilt(b, a, vu) if len(vu) > 9 else vu)


def normalised_path(trial_csv, signal="com"):
    (cx, cy), sign, filt = SIGNALS[signal]
    seg = pd.read_csv(trial_csv, usecols=[cx, cy, "pacman_start_side", "time_rel"])
    t = seg["time_rel"].to_numpy(float)
    x, y = sign * seg[cx].to_numpy(float), sign * seg[cy].to_numpy(float)
    if filt:
        _, x = lowpass(t, x)
        t, y = lowpass(t, y)
    x = (x - x[0]) * 100.0
    y = (y - y[0]) * 100.0
    if int(seg["pacman_start_side"].iloc[0]) == 1:  # leftward trial -> mirror
        x = -x
    tn = (t - t[0]) / (t[-1] - t[0])
    u = np.linspace(0, 1, N_POINTS)
    return np.interp(u, tn, x), np.interp(u, tn, y)


def load(session_dir, signal="com"):
    """{condition name: {block label: (force_mode, array of paths (n, 2, N_POINTS))}}"""
    out = {}
    for name in STYLE:
        found = sorted((session_dir / "Segmented_trial").glob(f"cond*_{name}"))
        if not found:
            continue
        cdir = found[0]
        df = pd.read_csv(cdir / "trials_summary.csv")
        df = df[df["valid"] & ~df["excluded_too_fast"]]
        blocks = {}
        for _, d in df.groupby("block"):
            r0 = d.iloc[0]
            prefix = f"Followup_block_{r0.local_block}" if r0.followup else f"Block_{r0.local_block}"
            paths = np.array([normalised_path(cdir / "trials" / f"{prefix}_trial_{r.trial}.csv", signal)
                              for r in d.itertuples()])
            blocks[r0.block_label] = (r0.force_mode, paths)
        out[name] = blocks
        print(f"{cdir.name}: " + ", ".join(f"{k} n={len(v[1])}" for k, v in blocks.items()))
    return out


def main():
    session = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SESSION
    signal = sys.argv[2].lower() if len(sys.argv) > 2 else "com"
    sig_name = "CoP (low-pass 10 Hz)" if signal == "cop" else "COM"
    session_dir = (ROOT / session).resolve()
    data = load(session_dir, signal)
    labels = set().union(*[d.keys() for d in data.values()])
    blocks = sorted(labels, key=lambda l: (l.startswith("FU"), int(l.split()[-1])))
    u = np.linspace(0, 1, N_POINTS)

    fig, axes = plt.subplots(2, len(blocks), figsize=(3.4 * len(blocks), 6.4),
                             sharey=True, squeeze=False)
    for j, b in enumerate(blocks):
        ax_p, ax_t = axes[0, j], axes[1, j]
        for name, (label, color) in STYLE.items():
            if b not in data.get(name, {}):
                continue
            mode, paths = data[name][b]
            mx, my = paths[:, 0].mean(0), paths[:, 1].mean(0)
            sy = paths[:, 1].std(0, ddof=1)
            lab = f"{label} (n={len(paths)})"
            ax_p.fill_between(mx, my - sy, my + sy, color=color, alpha=0.18, lw=0)
            ax_p.plot(mx, my, color=color, lw=2.2, label=lab)
            ax_p.scatter(mx[-1], my[-1], color=color, marker="x", s=30, zorder=3)
            ax_t.fill_between(u, my - sy, my + sy, color=color, alpha=0.18, lw=0)
            ax_t.plot(u, my, color=color, lw=2.2, label=lab)
        for ax in (ax_p, ax_t):
            ax.axhline(0, color="0.25", ls="--", lw=0.8)
            ax.grid(True, alpha=0.25)
            ax.legend(frameon=False, fontsize=7, loc="lower left")
        ax_p.set_title(f"{b} ({mode})",
                       **({"backgroundcolor": "0.88"} if mode != "none" else {}))
        ax_p.set_xlabel("x (cm)")
        ax_t.set_xlabel("normalised time (onset → validation)")
    axes[0, 0].set_ylabel("y (cm)\n(+ = forward)")
    axes[1, 0].set_ylabel("y (cm)")
    fig.suptitle(f"{session}: mean {sig_name} per block "
                 "(valid trials, peak speed ≤ 60 cm/s, shading = ±1 SD across trials)")
    fig.tight_layout()
    out = session_dir / "Segmented_trial" / f"mean_{signal}_overlay"
    for ext in ("png", "svg"):
        fig.savefig(f"{out}.{ext}", dpi=200, bbox_inches="tight")
    print(f"-> {out}.png/.svg")


if __name__ == "__main__":
    main()
