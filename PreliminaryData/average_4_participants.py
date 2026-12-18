#!/usr/bin/env python3
"""
Average the results of four participants (Armand, Alexis, Apolline, Oceane)
and plot them. Same analysis as average_participants.py, with two more
participants and without the follow-up.

Input: the outputs of segment_trials.py, run beforehand for each participant:
    <session>/Segmented_trial/cond<file>_<name>/trials_summary.csv
    <session>/Segmented_trial/cond<file>_<name>/trials/Block_<b>_trial_<t>.csv

Condition order differs between sessions:
    17_dec (Armand, Alexis):   file 00 = without vibration, 01 = with vibration
    16_dec (Apolline, Oceane): file 00 = with vibration,    01 = without vibration
Each condition is therefore taken from its data file number, never from the
folder name (Apolline's folders are named the other way round).
In the outputs, condition "00" always means without vibration and "01" with
vibration, as in average_participants.py.

The 16_dec sessions were segmented with an older segment_trials.py whose
summaries lack some columns; they are rebuilt here (followup = False,
block_label, excluded_too_fast = peak COM speed > MAX_SPEED_CMS). The metrics
themselves are identical to the current version.

The follow-up blocks (only recorded for Armand and Alexis) are discarded:
every participant has 6 blocks of 20 trials per condition.

Only valid trials that are not too fast (same exclusion as segment_trials.py)
are used. Averages are computed within each participant first, then across
participants (each participant has the same weight).

Outputs (in Average_4_participants/):
    metrics_per_trial.png/.svg     group mean per trial + per-10-trial bins
    metrics_per_block.png/.svg     block mean per participant and group mean
    mean_com_trajectory.png/.svg   mean COM path per block and condition
    group_trials.csv               all trials kept (both participants)
    group_block_means.csv          block means per participant and group
"""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
PARTICIPANTS = {
    "Armand": ROOT / "Armand_17_dec",
    "Alexis": ROOT / "Alexis_17_dec",
    "Apolline": ROOT / "Apolline_16_dec",
    "Oceane": ROOT / "Oceane_16_dec",
}
OUT_DIR = ROOT / "Average_4_participants"

CONDITIONS = {"00": "without_vibration", "01": "with_vibration"}
CONDITION_LABEL = {"00": "Without vibration", "01": "With vibration"}
COND_COLOR = {"00": "tab:orange", "01": "tab:blue"}
PART_MARKER = {"Armand": "o", "Alexis": "s", "Apolline": "^", "Oceane": "D"}

# data file (experiment_data_<file>.tsv) of each condition, per participant
COND_FILE = {
    "Armand": {"00": "00", "01": "01"},
    "Alexis": {"00": "00", "01": "01"},
    "Apolline": {"00": "01", "01": "00"},  # vibration first, then no vibration
    "Oceane": {"00": "01", "01": "00"},    # vibration first, then no vibration
}

BLOCK_N = 20   # trials per blockals.py
BIN_SIZE = 10  # trials per bin in the binned plots
N_POINTS = 101  # samples of the time-normalised mean trajectory

METRICS = {
    "path_area_cm2": "Path deviation area (cm²)",
    "max_forward_cm": "Max forward COM y (cm)",
    "max_backward_cm": "Max backward COM y (cm)",
    "peak_speed_cms": "Peak COM speed (cm/s)",
    "movement_time_s": "Movement time (s)",
}


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------

def cond_dir(participant, cond):
    """Segmented folder of a condition, found from its data file number
    (cond<file>_*), whatever the vibration label in the folder name."""
    file_id = COND_FILE[participant][cond]
    found = sorted((PARTICIPANTS[participant] / "Segmented_trial").glob(f"cond{file_id}_*"))
    if len(found) != 1:
        raise FileNotFoundError(f"{participant}: expected one folder cond{file_id}_*, found {found}")
    return found[0]


def load_trials():
    """All kept trials of every participant (main blocks only, no follow-up)."""
    frames = []
    for part in PARTICIPANTS:
        for cond in CONDITIONS:
            f = cond_dir(part, cond) / "trials_summary.csv"
            if not f.exists():
                print(f"{part} {cond}: {f} not found, run segment_trials.py first")
                continue
            df = pd.read_csv(f)
            # older summaries (16_dec) lack these columns
            if "followup" not in df:
                df["followup"] = False
            if "local_block" not in df:
                df["local_block"] = df["block"]
            if "block_label" not in df:
                df["block_label"] = [f"Block {b}" for b in df["local_block"]]
            if "excluded_too_fast" not in df:
                df["excluded_too_fast"] = df["peak_speed_cms"] > MAX_SPEED_CMS
            n_fu = int(df["followup"].sum())
            df = df[~df["followup"]]
            df = df[df["valid"] & ~df["excluded_too_fast"]].copy()
            df["participant"] = part
            df["condition"] = cond
            df["source_file"] = COND_FILE[part][cond]
            df["session_trial"] = df["block"] * BLOCK_N + df["trial"]
            frames.append(df)
            print(f"{part} {CONDITION_LABEL[cond].lower()} (file {COND_FILE[part][cond]}): "
                  f"{len(df)} trials kept" + (f" ({n_fu} follow-up trials removed)" if n_fu else ""))
    return pd.concat(frames, ignore_index=True)


def block_info(trials):
    """{block: (label, force_mode)} of the common timeline."""
    b = trials.drop_duplicates("block").sort_values("block")
    return {r.block: (r.block_label, r.force_mode) for r in b.itertuples()}


def centered_com_cm(seg):
    """COM centred at onset, in cm, mirrored so the movement goes to +x
    (same convention as segment_trials.py)."""
    x = (seg["com.0"].to_numpy(float) - seg["com.0"].iloc[0]) * 100.0
    y = (seg["com.1"].to_numpy(float) - seg["com.1"].iloc[0]) * 100.0
    if int(seg["pacman_start_side"].iloc[0]) == 1:
        x = -x
    return x, y


def normalised_path(participant, row):
    """COM path of one trial resampled on N_POINTS of normalised time (0 = onset,
    1 = target validation)."""
    prefix = f"Followup_block_{row.local_block}" if row.followup else f"Block_{row.local_block}"
    f = cond_dir(participant, row.condition) / "trials" / f"{prefix}_trial_{row.trial}.csv"
    seg = pd.read_csv(f, usecols=["com.0", "com.1", "pacman_start_side", "time_rel"])
    x, y = centered_com_cm(seg)
    t = seg["time_rel"].to_numpy(float)
    tn = (t - t[0]) / (t[-1] - t[0])
    u = np.linspace(0, 1, N_POINTS)
    return np.interp(u, tn, x), np.interp(u, tn, y)


# --------------------------------------------------------------------------
# Plot helpers
# --------------------------------------------------------------------------

def decorate_session(ax, blocks, n_trials):
    for b, (label, mode) in blocks.items():
        lo, hi = b * BLOCK_N - 0.5, (b + 1) * BLOCK_N - 0.5
        if mode != "none":
            ax.axvspan(lo, hi, color="0.88", zorder=0)
        if b:
            ax.axvline(lo, color="0.4", lw=0.8, ls=":")
    ax.set_xticks([b * BLOCK_N + BLOCK_N / 2 - 0.5 for b in blocks])
    ax.set_xticklabels([f"{l}\n({m})" for l, m in blocks.values()], fontsize=8)
    ax.set_xlim(-1, n_trials)
    ax.grid(True, axis="y", alpha=0.25)


def participant_then_group(df, keys, metric):
    """Mean of metric per participant within keys, then mean/min/max across participants."""
    per_part = df.groupby(["participant", *keys])[metric].mean().reset_index()
    grp = per_part.groupby(keys)[metric].agg(["mean", "min", "max", "count"]).reset_index()
    return per_part, grp


# --------------------------------------------------------------------------
# Figures
# --------------------------------------------------------------------------

def plot_metrics_per_trial(trials, blocks):
    """Per metric: group mean per trial (dots) and per 10-trial bin (thick line,
    shaded range = participants' min-max), both conditions."""
    n_trials = len(blocks) * BLOCK_N
    fig, axes = plt.subplots(len(METRICS), 1, figsize=(15, 3.2 * len(METRICS)), sharex=True)
    trials = trials.assign(bin=trials["session_trial"] // BIN_SIZE)
    for ax, (m, label) in zip(axes, METRICS.items()):
        for c in CONDITIONS:
            d = trials[trials["condition"] == c]
            if d.empty:
                continue
            _, per_trial = participant_then_group(d, ["session_trial"], m)
            ax.scatter(per_trial["session_trial"], per_trial["mean"], color=COND_COLOR[c],
                       s=8, alpha=0.35, linewidths=0)
            per_part, per_bin = participant_then_group(d, ["bin"], m)
            xb = per_bin["bin"] * BIN_SIZE + (BIN_SIZE - 1) / 2
            ax.fill_between(xb, per_bin["min"], per_bin["max"], color=COND_COLOR[c], alpha=0.15, lw=0)
            for p, pp in per_part.groupby("participant"):
                ax.plot(pp["bin"] * BIN_SIZE + (BIN_SIZE - 1) / 2, pp[m], color=COND_COLOR[c],
                        lw=0.7, alpha=0.6, ls="--", marker=PART_MARKER[p], ms=3)
            ax.plot(xb, per_bin["mean"], color=COND_COLOR[c], lw=2.2, marker="o", ms=4,
                    mec="k", label=f"{CONDITION_LABEL[c]} (mean of {BIN_SIZE} trials)")
        if "backward" in m or "forward" in m:
            ax.axhline(0, color="0.25", lw=0.8)
        decorate_session(ax, blocks, n_trials)
        ax.set_ylabel(label)
    # legend entries for the participants
    for p, mk in PART_MARKER.items():
        axes[0].plot([], [], color="0.4", ls="--", marker=mk, ms=3, lw=0.7, label=p)
    axes[0].legend(frameon=False, fontsize=8, ncol=6, loc="upper left")
    axes[0].set_title(f"Average of {', '.join(PARTICIPANTS)}: dots = group mean per trial, "
                      f"thick line = mean per {BIN_SIZE} trials, shading = participants' range\n"
                      f"(valid trials, peak speed ≤ {MAX_SPEED_CMS:g} cm/s, no follow-up, grey = force field; "
                      "Apolline & Oceane did the vibration condition first)")
    fig.tight_layout()
    for ext in ("png", "svg"):
        fig.savefig(OUT_DIR / f"metrics_per_trial.{ext}", dpi=200, bbox_inches="tight")
    plt.close(fig)


def plot_metrics_per_block(trials, blocks):
    """Block mean per participant (markers) and group mean (bars), per condition."""
    rows = []
    fig, axes = plt.subplots(1, len(METRICS), figsize=(4.2 * len(METRICS), 4.5))
    w = 0.38
    for ax, (m, label) in zip(axes, METRICS.items()):
        for i, c in enumerate(CONDITIONS):
            d = trials[trials["condition"] == c]
            per_part, grp = participant_then_group(d, ["block"], m)
            pos = grp["block"] + (i - 0.5) * w
            ax.bar(pos, grp["mean"], width=w * 0.9, color=COND_COLOR[c], alpha=0.45,
                   label=CONDITION_LABEL[c])
            for p, pp in per_part.groupby("participant"):
                ax.scatter(pp["block"] + (i - 0.5) * w, pp[m], color=COND_COLOR[c], edgecolor="k",
                           marker=PART_MARKER[p], s=22, zorder=3)
            for r in grp.itertuples():
                rows.append({"metric": m, "condition": c, "block": r.block,
                             "block_label": blocks[r.block][0], "group_mean": r.mean,
                             **{f"mean_{p}": v for p, v in
                                per_part[per_part["block"] == r.block].set_index("participant")[m].items()}})
        ax.axhline(0, color="0.25", lw=0.8)
        ax.set_xticks(list(blocks))
        ax.set_xticklabels([l for l, _ in blocks.values()], rotation=45, fontsize=8)
        ax.set_title(label, fontsize=10)
        ax.grid(True, axis="y", alpha=0.25)
    for p, mk in PART_MARKER.items():
        axes[0].scatter([], [], color="w", edgecolor="k", marker=mk, label=p)
    axes[0].legend(frameon=False, fontsize=8)
    fig.suptitle(f"Block means (bars = average of {', '.join(PARTICIPANTS)}, markers = each participant)")
    fig.tight_layout()
    for ext in ("png", "svg"):
        fig.savefig(OUT_DIR / f"metrics_per_block.{ext}", dpi=200, bbox_inches="tight")
    plt.close(fig)
    pd.DataFrame(rows).to_csv(OUT_DIR / "group_block_means.csv", index=False)


def plot_mean_trajectories(trials, blocks):
    """Mean COM path per block (time-normalised), within participant then across
    participants. Thin lines = participants, thick line = group mean."""
    paths = {}  # (cond, block, participant) -> list of (x, y)
    for r in trials.itertuples():
        paths.setdefault((r.condition, r.block, r.participant), []).append(
            normalised_path(r.participant, r))

    conds = [c for c in CONDITIONS if (trials["condition"] == c).any()]
    fig, axes = plt.subplots(len(conds), len(blocks), figsize=(3.6 * len(blocks), 3.2 * len(conds)),
                             sharex=True, sharey=True, squeeze=False)
    ylim = 0
    for i, c in enumerate(conds):
        for j, b in enumerate(blocks):
            ax = axes[i, j]
            part_means = []
            for p in PARTICIPANTS:
                xy = paths.get((c, b, p))
                if not xy:
                    continue
                mx, my = np.mean([v[0] for v in xy], axis=0), np.mean([v[1] for v in xy], axis=0)
                part_means.append((mx, my))
                ax.plot(mx, my, color=COND_COLOR[c], lw=0.9, alpha=0.6, ls="--")
            if not part_means:
                ax.text(0.5, 0.5, "no data", transform=ax.transAxes, ha="center", va="center", color="0.5")
            else:
                gx = np.mean([v[0] for v in part_means], axis=0)
                gy = np.mean([v[1] for v in part_means], axis=0)
                ax.plot(gx, gy, color=COND_COLOR[c], lw=2.4)
                ax.scatter(gx[-1], gy[-1], color=COND_COLOR[c], marker="x", s=30, zorder=3)
                ylim = max(ylim, max(np.abs(v[1]).max() for v in part_means))
            ax.axhline(0, color="0.25", ls="--", lw=0.8)
            ax.grid(True, alpha=0.25)
            if i == 0:
                ax.set_title(f"{blocks[b][0]} ({blocks[b][1]})")
            if j == 0:
                ax.set_ylabel(f"{CONDITION_LABEL[c]}\ny (cm)")
            if i == len(conds) - 1:
                ax.set_xlabel("x (cm)")
    axes[0, 0].set_ylim(-max(1.0, ylim * 1.2), max(1.0, ylim * 1.2))
    fig.suptitle(f"Mean COM path per block, time-normalised (thick = average of "
                 f"{', '.join(PARTICIPANTS)}, dashed = each participant)")
    fig.tight_layout()
    for ext in ("png", "svg"):
        fig.savefig(OUT_DIR / f"mean_com_trajectory.{ext}", dpi=200, bbox_inches="tight")
    plt.close(fig)


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main():
    OUT_DIR.mkdir(exist_ok=True)
    trials = load_trials()
    blocks = block_info(trials)
    trials.to_csv(OUT_DIR / "group_trials.csv", index=False)
    plot_metrics_per_trial(trials, blocks)
    plot_metrics_per_block(trials, blocks)
    plot_mean_trajectories(trials, blocks)
    print(f"Figures and tables -> {OUT_DIR}")


if __name__ == "__main__":
    main()
