#!/usr/bin/env python3
"""
Segment the Pac-Man lateral-reach trials and plot COM trajectories.

Usage:  python segment_trials.py [session folder]   (default: Alexis_17_dec)

Conditions (see the readme.txt of the session):
  17_dec sessions (default):
    experiment_data_00.tsv -> without vibration
    experiment_data_01.tsv -> with vibration
    experiment_data_02.tsv -> follow-up, done right after 01 (3 blocks of 50
                              trials); appended to condition 01 (blocks
                              "FU 0..2"). No follow-up exists for 00 yet.
  sessions in VIBRATION_FIRST_SESSIONS (16_dec), recorded the other way round:
    experiment_data_00.tsv -> with vibration
    experiment_data_01.tsv -> without vibration   (no follow-up)
A condition is named after its first data file (folder cond<file>_<name>).
In every figure, the condition without vibration (perturbation only) comes
first (top row) and the one with vibration second, whatever the file order.
Every trial gets a position on one session timeline ("seq"), so the follow-up
continues the curves of its condition after the 6 main blocks.

A trial is cut from the movement onset to the target validation, using the
task events logged by the experiment software:
    start : 'movement_started'
    reach : 'fruit_reached_valid'  (or 'fruit_reached_invalid')
    end   : 'fruit_eaten' / 'level_up'  -> validated trial
            'fruit_not_counted'         -> invalid trial (kept, flagged)
A trial interrupted by 'trial_restarted_after_recalibration' is discarded.

Outputs (in <session>/Segmented_trial/<condition>/):
    trials/Block_<b>_trial_<t>.csv              one file per trial (all columns)
    trials/Followup_block_<b>_trial_<t>.csv     same, follow-up file
    com_plots/individual_trials/*.png           COM of each trial
    com_plots/blocks/Block_<b>_all_trials_com.* all trials of one block
    trials_summary.csv                          one row per trial
and Segmented_trial/comparison_blocks_com.png (both conditions side by side),
plus per-block boxplots with Welch/Levene tests between conditions:
final_com_y, max_forward_com_y, max_backward_com_y (_per_block.png, _stats.csv).

COM is centred on the movement onset, converted to cm, and leftward trials
are mirrored so that every trial moves towards +x.
"""

import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.cm import ScalarMappable
from matplotlib.colors import Normalize
from scipy.signal import butter, filtfilt
from scipy.stats import levene, ttest_ind

from com_offline import recompute_com

VEL_FS = 60.0  # Hz, uniform resampling rate for velocity (~Vicon stream rate)
VEL_FC = 10.0  # Hz, low-pass cut-off applied to COM before differentiation
MAX_SPEED_CMS = 60.0  # trials whose peak COM speed exceeds this are excluded from the plots

ROOT = Path(__file__).resolve().parent
DEFAULT_SESSION = "Alexis_17_dec"
# sessions where the vibration condition was recorded first (file 00)
VIBRATION_FIRST_SESSIONS = {"Apolline_16_dec", "Oceane_16_dec"}
# sessions with another file numbering (see their readme.txt):
# {session: (no-vibration file, vibration file, {condition: files}, follow-up files,
#            extra conditions {file: (folder name, label, colour)})}
# Extra conditions are segmented like the others (trials, summary, block plots)
# but left out of the two-condition comparison figures and statistics.
CUSTOM_SESSIONS = {
    # 18_dec: 02 = without vibration, 07 = with vibration, 08 = follow-up of 07,
    # 09 = thigh vibration (6 blocks of 10 trials); the other files are discarded
    "Guillaume_18_dec": ("02", "07", {"02": ["02"], "07": ["07", "08"]}, {"08"},
                         {"09": ("thigh_vibration", "Thigh vibration", "tab:green")}),
}
# sessions whose COM is recomputed offline from the markers (com_offline.py):
# an occluded model marker (LTHI) corrupts the online COM there
RECOMPUTE_COM_SESSIONS = {"Guillaume_18_dec"}

FOLLOWUP_FILES = {"02"}  # reset by configure()
DEFAULT_BLOCK_TRIALS = 20

# set by configure(); the order of CONDITIONS is the row order of the figures
DATA_DIR = OUT_DIR = None
CONDITIONS = {}       # {condition code (= first data file): folder name}
CONDITION_LABEL = {}  # {condition code: label}
COND_COLOR = {}       # {condition code: colour} (orange = no vibration, blue = vibration)
CONDITION_FILES = {}  # {condition code: data files in chronological order}
EXTRA_CONDITIONS = {}  # {condition code: folder name}, not in the comparisons


def configure(data_dir):
    """Session paths and condition <-> data file mapping."""
    global DATA_DIR, OUT_DIR, FOLLOWUP_FILES
    DATA_DIR = Path(data_dir).resolve()
    OUT_DIR = DATA_DIR / "Segmented_trial"
    FOLLOWUP_FILES = {"02"}
    extra = {}
    if DATA_DIR.name in CUSTOM_SESSIONS:
        no_vib, vib, files, FOLLOWUP_FILES, extra = CUSTOM_SESSIONS[DATA_DIR.name]
    elif DATA_DIR.name in VIBRATION_FIRST_SESSIONS:
        no_vib, vib = "01", "00"
        files = {"01": ["01"], "00": ["00"]}
    else:
        no_vib, vib = "00", "01"
        files = {"00": ["00"], "01": ["01", "02"]}  # "02" is the follow-up of "01"
    CONDITIONS.clear(); CONDITION_LABEL.clear(); COND_COLOR.clear(); CONDITION_FILES.clear()
    for code, name, label, color in ((no_vib, "without_vibration", "Without vibration", "tab:orange"),
                                     (vib, "with_vibration", "With vibration", "tab:blue")):
        CONDITIONS[code] = name
        CONDITION_LABEL[code] = label
        COND_COLOR[code] = color
        CONDITION_FILES[code] = files[code]
    EXTRA_CONDITIONS.clear()
    for code, (name, label, color) in extra.items():
        EXTRA_CONDITIONS[code] = name
        CONDITION_LABEL[code] = label
        COND_COLOR[code] = color
        CONDITION_FILES[code] = [code]

# global block layout of the session timeline, filled in main():
# {global block: {"start": seq of trial 0, "n": trials, "label", "force_mode", "followup"}}
BLOCKS = {}

START_EVENT = "movement_started"
REACH_EVENTS = {"fruit_reached_valid", "fruit_reached_invalid"}
VALID_END_EVENTS = {"fruit_eaten", "level_up"}
INVALID_END_EVENTS = {"fruit_not_counted"}
ABORT_EVENTS = {"trial_restarted_after_recalibration"}

Y_LIM_MIN = 3.0  # cm, minimum half-range of the y axis


# --------------------------------------------------------------------------
# Segmentation
# --------------------------------------------------------------------------

def load_block_config(cond):
    cfg_file = DATA_DIR / f"experiment_config_{cond}.json"
    if not cfg_file.exists():
        return []
    return json.load(open(cfg_file))["experiment"]


def file_layout(file_id, data, block_cfg, block_offset, seq_offset):
    """Place the blocks of one data file on the session timeline.
    Returns {local block: info} with the global block index and first seq."""
    followup = file_id in FOLLOWUP_FILES
    n_blocks = max(len(block_cfg), int(data["block_idx"].max()) + 1)
    layout, start = {}, seq_offset
    for b in range(n_blocks):
        cfg = block_cfg[b] if b < len(block_cfg) else {}
        n = int(cfg.get("total_trials", DEFAULT_BLOCK_TRIALS))
        modes = data.loc[data["block_idx"] == b, "force_mode"].dropna()
        layout[b] = {
            "gblock": block_offset + b,
            "start": start,
            "n": n,
            "label": f"FU {b}" if followup else f"Block {b}",
            "prefix": f"Followup_block_{b}" if followup else f"Block_{b}",
            "force_mode": cfg.get("force_mode", modes.iloc[0] if len(modes) else "-"),
            "followup": followup,
            "cfg": cfg,
        }
        start += n
    return layout


def fix_marker_dropouts(data):
    """Vicon occasionally loses all markers for a few frames; the COM is then
    garbage (e.g. a 25 cm jump). Keep the raw value in com_raw.*, flag the
    frames in com_interpolated, and linearly interpolate com.* over them."""
    occ = [c for c in data.columns if c.endswith(".occluded")]
    bad = data[occ].astype(bool).mean(axis=1) > 0.5
    data["com_interpolated"] = bad
    for c in ("com.0", "com.1", "com.2"):
        data[c.replace("com", "com_raw")] = data[c]
        data.loc[bad, c] = np.nan
        data[c] = data[c].interpolate(limit_direction="both")
    return int(bad.sum())


def segment_trials(data, layout):
    """Return a list of dicts, one per trial, from the task-event sequence."""
    events = data["task_event"].dropna()
    trials = []
    current = None  # trial being built

    for row, ev in events.items():
        if ev == START_EVENT:
            current = {"start_row": row, "reach_row": None, "reach_valid": None}
        elif current is None:
            continue
        elif ev in ABORT_EVENTS:
            current = None
        elif ev in REACH_EVENTS:
            current["reach_row"] = row
            current["reach_valid"] = ev == "fruit_reached_valid"
        elif ev in VALID_END_EVENTS | INVALID_END_EVENTS:
            current["end_row"] = row
            current["end_event"] = ev
            current["valid"] = ev in VALID_END_EVENTS and bool(current["reach_valid"])
            trials.append(current)
            current = None

    out = []
    for tr in trials:
        start = data.loc[tr["start_row"]]
        lb = layout[int(start["block_idx"])]
        trial = int(start["current_trial_idx"])
        cfg = lb["cfg"]
        side = int(start["pacman_start_side"])
        seg = data.loc[tr["start_row"]:tr["end_row"]].copy()
        seg["time_rel"] = seg["marker_timestamp"] - seg["marker_timestamp"].iloc[0]
        seg["direction"] = "RIGHTWARD" if side == -1 else "LEFTWARD"
        out.append({
            **tr,
            "block": lb["gblock"],      # global block index on the session timeline
            "local_block": int(start["block_idx"]),
            "block_label": lb["label"],
            "prefix": lb["prefix"],
            "followup": lb["followup"],
            "n_in_block": lb["n"],
            "seq": lb["start"] + trial,  # position of the trial in the whole session
            "trial": trial,
            "start_side": side,
            "direction": seg["direction"].iloc[0],
            "force_mode": start["force_mode"],
            "catch_trial": trial in cfg.get("catch_trial_idxs", []),
            "channel_trial": trial in cfg.get("channel_trial_idxs", []),
            "data": seg,
        })
    return out


def centered_com_cm(tr):
    """COM centred at onset, in cm, mirrored so the movement goes to +x."""
    seg = tr["data"]
    x = (seg["com.0"].to_numpy(float) - seg["com.0"].iloc[0]) * 100.0
    y = (seg["com.1"].to_numpy(float) - seg["com.1"].iloc[0]) * 100.0
    if tr["start_side"] == 1:  # starts on the right, moves left
        x = -x
    return x, y


def com_speed_cms(tr):
    """Horizontal COM speed (cm/s) vs time from onset.
    The stream is irregular (dt 13-19 ms), so COM is resampled at VEL_FS,
    low-passed (2nd-order Butterworth, zero lag) and then differentiated."""
    seg = tr["data"]
    t = seg["time_rel"].to_numpy(float)
    t, keep = np.unique(t, return_index=True)
    tu = np.arange(0.0, t[-1], 1.0 / VEL_FS)
    b, a = butter(2, VEL_FC / (VEL_FS / 2.0))
    comps = []
    for c in ("com.0", "com.1"):
        xu = np.interp(tu, t, seg[c].to_numpy(float)[keep]) * 100.0
        if len(xu) > 3 * max(len(a), len(b)):
            xu = filtfilt(b, a, xu)
        comps.append(np.gradient(xu, tu))
    return tu, np.hypot(*comps)


def reach_index(tr):
    if tr["reach_row"] is None:
        return None
    return tr["data"].index.get_loc(tr["reach_row"])


# --------------------------------------------------------------------------
# Plotting
# --------------------------------------------------------------------------

def trial_tag(tr):
    tags = []
    if not tr["valid"]:
        tags.append("invalid")
    if tr["catch_trial"]:
        tags.append("catch")
    if tr["channel_trial"]:
        tags.append("channel")
    return f" [{', '.join(tags)}]" if tags else ""


def style_com_axis(ax, title, ylim=Y_LIM_MIN):
    ax.axhline(0.0, color="0.25", ls="--", lw=1.0, alpha=0.8)
    ax.axvline(0.0, color="0.25", ls="--", lw=1.0, alpha=0.8)
    ax.set_xlabel("x position (cm)  [movement direction]")
    ax.set_ylabel("y position (cm)")
    ax.set_title(title)
    ax.grid(True, alpha=0.25)
    ax.set_ylim(-ylim, ylim)
    ax.set_aspect("equal", adjustable="box")


def ylim_for(trials):
    m = max((np.abs(centered_com_cm(t)[1]).max() for t in trials), default=0)
    return max(Y_LIM_MIN, np.ceil(m * 1.1))


def save_individual_plot(tr, out_dir, cond):
    x, y = centered_com_cm(tr)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    color = "tab:blue" if tr["valid"] else "tab:red"
    ax.plot(x, y, color=color, lw=2.2)
    ax.scatter(x[0], y[0], color=color, s=30, zorder=3, label="Movement onset")
    k = reach_index(tr)
    if k is not None:
        ax.scatter(x[k], y[k], color=color, marker="D", s=35, zorder=3, label="Target reached")
    ax.scatter(x[-1], y[-1], color=color, marker="x", s=50, zorder=3, label="Target validated")
    style_com_axis(ax, f"{CONDITION_LABEL[cond]} - {tr['block_label']} - Trial {tr['trial']}"
                       f" ({tr['direction'].lower()}){trial_tag(tr)}", ylim_for([tr]))
    ax.legend(frameon=False, loc="best")
    fig.tight_layout()
    fig.savefig(out_dir / f"{tr['prefix']}_trial_{tr['trial']}_com.png", dpi=200,
                bbox_inches="tight")
    plt.close(fig)


def trial_color(tr, cmap):
    """Colour by position in the block (first -> last), whatever the block length."""
    return cmap(tr["trial"] / max(1, tr["n_in_block"] - 1))


def block_norm(trials):
    return Normalize(vmin=0, vmax=max(t["n_in_block"] for t in trials) - 1)


POS_NORM = Normalize(vmin=0, vmax=1)
POS_LABEL = "Trial position in block (0 = first, 1 = last)"


def draw_block(ax, trials, cmap):
    for tr in trials:
        x, y = centered_com_cm(tr)
        c = trial_color(tr, cmap)
        ls = "-" if tr["valid"] else ":"
        ax.plot(x, y, color=c, lw=1.3, alpha=0.8, ls=ls)
        ax.scatter(x[0], y[0], color=c, s=8, alpha=0.8, zorder=3)
        ax.scatter(x[-1], y[-1], color=c, marker="x", s=14, alpha=0.8, zorder=3)


def save_block_plot(trials, out_dir, cond, ylim):
    if not trials:
        return
    cmap = plt.get_cmap("viridis")
    norm = block_norm(trials)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    draw_block(ax, trials, cmap)
    n_inv = sum(not t["valid"] for t in trials)
    extra = f", {n_inv} invalid (dotted)" if n_inv else ""
    style_com_axis(ax, f"{CONDITION_LABEL[cond]} - {trials[0]['block_label']} "
                       f"({trials[0]['force_mode']}) - n={len(trials)}{extra}", ylim)
    cb = fig.colorbar(ScalarMappable(norm=norm, cmap=cmap), ax=ax, pad=0.03)
    cb.set_label("Trial")
    fig.tight_layout()
    stem = out_dir / f"{trials[0]['prefix']}_all_trials_com"
    fig.savefig(stem.with_suffix(".png"), dpi=300, bbox_inches="tight")
    fig.savefig(stem.with_suffix(".svg"), bbox_inches="tight")
    plt.close(fig)


def save_comparison_plot(all_trials, ylim):
    blocks = sorted(BLOCKS)
    cmap = plt.get_cmap("viridis")
    fig, axes = plt.subplots(len(all_trials), len(blocks), figsize=(4 * len(blocks), 3.2 * len(all_trials)),
                             sharex=True, sharey=True, squeeze=False)
    for r, (cond, trs) in enumerate(all_trials.items()):
        for c, b in enumerate(blocks):
            ax = axes[r, c]
            bt = [t for t in trs if t["block"] == b]
            draw_block(ax, bt, cmap)
            if not bt:
                ax.text(0.5, 0.5, "no data", transform=ax.transAxes, ha="center", va="center", color="0.5")
            ax.axhline(0, color="0.25", ls="--", lw=0.8); ax.axvline(0, color="0.25", ls="--", lw=0.8)
            ax.grid(True, alpha=0.25)
            ax.set_ylim(-ylim, ylim)
            if r == 0:
                ax.set_title(f"{BLOCKS[b]['label']} ({BLOCKS[b]['force_mode']})")
            if c == 0:
                ax.set_ylabel(f"{CONDITION_LABEL[cond]}\ny (cm)")
            if r == len(all_trials) - 1:
                ax.set_xlabel("x (cm)")
    fig.colorbar(ScalarMappable(norm=POS_NORM, cmap=cmap), ax=axes, pad=0.01, label=POS_LABEL)
    fig.suptitle("COM trajectories, onset to target validation (valid trials, peak speed ≤ 60 cm/s)")
    fig.savefig(OUT_DIR / "comparison_blocks_com.png", dpi=200, bbox_inches="tight")
    fig.savefig(OUT_DIR / "comparison_blocks_com.svg", bbox_inches="tight")
    plt.close(fig)


def draw_block_speed(ax, trials, cmap):
    for tr in trials:
        t, v = com_speed_cms(tr)
        c = trial_color(tr, cmap)
        ax.plot(t, v, color=c, lw=1.2, alpha=0.8, ls="-" if tr["valid"] else ":")
        k = reach_index(tr)
        if k is not None:  # mark when the target was reached
            tk = tr["data"]["time_rel"].iloc[k]
            ax.scatter(tk, np.interp(tk, t, v), color=c, marker="D", s=10, alpha=0.8, zorder=3)


def style_speed_axis(ax, vmax, tmax):
    ax.grid(True, alpha=0.25)
    ax.set_xlim(0, tmax)
    ax.set_ylim(0, vmax)


def speed_limits(trials):
    # limits from valid trials only (an invalid one lasts 16 s and squashes the rest)
    valid = [t for t in trials if t["valid"]] or trials
    vmax = max(com_speed_cms(t)[1].max() for t in valid)
    tmax = max(t["data"]["time_rel"].iloc[-1] for t in valid)
    return np.ceil(vmax * 1.05), tmax


def save_block_speed_plot(trials, out_dir, cond, lims):
    if not trials:
        return
    cmap, norm = plt.get_cmap("viridis"), block_norm(trials)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    draw_block_speed(ax, trials, cmap)
    style_speed_axis(ax, *lims)
    n_inv = sum(not t["valid"] for t in trials)
    extra = f", {n_inv} invalid (dotted)" if n_inv else ""
    ax.set_title(f"{CONDITION_LABEL[cond]} - {trials[0]['block_label']} ({trials[0]['force_mode']}) "
                 f"- n={len(trials)}{extra}")
    ax.set_xlabel("Time from movement onset (s)")
    ax.set_ylabel("COM speed (cm/s)")
    fig.colorbar(ScalarMappable(norm=norm, cmap=cmap), ax=ax, pad=0.03, label="Trial")
    fig.tight_layout()
    stem = out_dir / f"{trials[0]['prefix']}_all_trials_com_speed"
    fig.savefig(stem.with_suffix(".png"), dpi=300, bbox_inches="tight")
    fig.savefig(stem.with_suffix(".svg"), bbox_inches="tight")
    plt.close(fig)


def save_comparison_speed_plot(all_trials, lims):
    blocks = sorted(BLOCKS)
    cmap = plt.get_cmap("viridis")
    fig, axes = plt.subplots(len(all_trials), len(blocks), figsize=(4 * len(blocks), 3.2 * len(all_trials)),
                             sharex=True, sharey=True, squeeze=False)
    for r, (cond, trs) in enumerate(all_trials.items()):
        for c, b in enumerate(blocks):
            ax = axes[r, c]
            bt = [t for t in trs if t["block"] == b]
            draw_block_speed(ax, bt, cmap)
            style_speed_axis(ax, *lims)
            if not bt:
                ax.text(0.5, 0.5, "no data", transform=ax.transAxes, ha="center", va="center", color="0.5")
            if r == 0:
                ax.set_title(f"{BLOCKS[b]['label']} ({BLOCKS[b]['force_mode']})")
            if c == 0:
                ax.set_ylabel(f"{CONDITION_LABEL[cond]}\nCOM speed (cm/s)")
            if r == len(all_trials) - 1:
                ax.set_xlabel("Time from onset (s)")
    fig.colorbar(ScalarMappable(norm=POS_NORM, cmap=cmap), ax=axes, pad=0.01, label=POS_LABEL)
    fig.suptitle("Horizontal COM speed, onset to target validation "
                 "(diamond = target reached, valid trials, peak speed ≤ 60 cm/s)")
    fig.savefig(OUT_DIR / "comparison_blocks_com_speed.png", dpi=200, bbox_inches="tight")
    fig.savefig(OUT_DIR / "comparison_blocks_com_speed.svg", bbox_inches="tight")
    plt.close(fig)


FORCE_ON_N = 1.0  # N, a trial counts as perturbed if |motor_force| exceeds this


def force_on(tr):
    return tr["data"]["motor_force"].abs().max() > FORCE_ON_N


def path_area_cm2(tr):
    """Unsigned area between the COM path and the ideal straight line (y = 0,
    from the start point towards the target): sum of |y| dx along the path,
    trapezoidal, onset to target validation."""
    x, y = centered_com_cm(tr)
    return float(np.sum(0.5 * (np.abs(y[1:]) + np.abs(y[:-1])) * np.abs(np.diff(x))))


def trial_seq(t):
    """Position of a trial in the whole session timeline (follow-up included)."""
    return t["seq"]


BLOCK_W = 20  # x-axis units per block: every block has the same width, whatever its trial count


def block_at(seq):
    """Block info of the block containing session position seq."""
    return next(b for b in BLOCKS.values() if b["start"] <= seq < b["start"] + b["n"])


def trial_w(seq):
    """Width on the x axis of one trial of the block containing seq."""
    return BLOCK_W / block_at(seq)["n"]


def seq_x(seq):
    """x position of session trial seq. A block spans [g*W - 0.5, (g+1)*W - 0.5];
    for 20-trial blocks this gives x = seq as before."""
    b = block_at(int(np.floor(seq)))
    return b["gblock"] * BLOCK_W + (seq - b["start"] + 0.5) * BLOCK_W / b["n"] - 0.5


def trial_x(t):
    return seq_x(trial_seq(t))


def block_edge(b):
    return b * BLOCK_W - 0.5


def session_length():
    return len(BLOCKS) * BLOCK_W


def session_figwidth():
    return max(14.0, 14.0 * len(BLOCKS) / 6)


def decorate_session_axis(ax, ref, ymin, ymax, annotate=True):
    """Block separators, force-field shading, perturbation onset (first trial
    with motor force, from the data) and catch trials, on a trial-sequence x axis.
    The block layout is the global one (BLOCKS), so every panel shares the x axis."""
    on_set = {trial_seq(t) for t in ref if force_on(t)}
    on = sorted(on_set)
    if on:
        first = on[0]
        labelled = False
        for b in sorted(BLOCKS):  # shade every force block, from the onset on
            info = BLOCKS[b]
            lo, hi = max(info["start"], first), info["start"] + info["n"]
            if info["force_mode"] == "none" or lo >= hi:
                continue
            ax.axvspan(seq_x(lo) - trial_w(lo) / 2, block_edge(info["gblock"] + 1),
                       color="0.85", alpha=0.5, zorder=0,
                       label=None if labelled else "Force field on")
            labelled = True
        ax.axvline(seq_x(first) - trial_w(first) / 2, color="red", lw=2, label="Perturbation onset")
        off = sorted({trial_seq(t) for t in ref
                      if t["force_mode"] != "none" and not force_on(t) and trial_seq(t) > first} - on_set)
        for s in off:  # catch trials: no force inside the force period
            ax.axvspan(seq_x(s) - trial_w(s) / 2, seq_x(s) + trial_w(s) / 2, color="white", zorder=0)
        if annotate:
            ytxt = ymax - 0.03 * (ymax - ymin)
            t0 = next(t for t in ref if trial_seq(t) == first)
            ax.text(seq_x(first) - trial_w(first) / 2 + 0.2, ytxt, f"Perturbation onset\n({t0['block_label']}, "
                    f"trial {t0['trial']})", color="red", va="top", fontsize=9)
            for s in off:
                ax.text(seq_x(s), ytxt, "catch", rotation=90, va="top", ha="center", fontsize=8, color="0.3")

    blocks = sorted(BLOCKS)
    for b in blocks[1:]:
        info = BLOCKS[b]
        if info["followup"] and not BLOCKS[b - 1]["followup"]:
            ax.axvline(block_edge(b), color="k", lw=1.8)
            if annotate:
                ax.text(block_edge(b) + 1, ymin + 0.03 * (ymax - ymin), "Follow-up (cond 01 only) →",
                        fontsize=9, va="bottom")
        else:
            ax.axvline(block_edge(b), color="0.3", ls=":", lw=1)
    ax.set_xticks([(block_edge(b) + block_edge(b + 1)) / 2 for b in blocks])
    ax.set_xticklabels([f"{BLOCKS[b]['label']}\n({BLOCKS[b]['force_mode']})" for b in blocks])
    # minor tick every 5 trials of each block
    ax.set_xticks([seq_x(BLOCKS[b]["start"] + j) for b in blocks
                   for j in range(0, BLOCKS[b]["n"], 5)], minor=True)
    ax.set_xlim(-1, session_length())
    ax.set_ylim(ymin, ymax)
    ax.grid(True, axis="y", alpha=0.25)


def all_session_trials(all_trials):
    return [t for trs in all_trials.values() for t in trs]


def save_area_plot(all_trials):
    """Area per trial across the whole session, both conditions, with the
    perturbation onset (first trial with motor force) marked."""
    fig, ax = plt.subplots(figsize=(session_figwidth(), 5))
    for c, trs in all_trials.items():
        for fu in (False, True):  # no line across the main session / follow-up gap
            part = [t for t in trs if t["followup"] == fu]
            if not part:
                continue
            seq = np.array([trial_x(t) for t in part])
            area = np.array([path_area_cm2(t) for t in part])
            ax.plot(seq, area, color=COND_COLOR[c], lw=1, alpha=0.6)
            ax.scatter(seq, area, color=COND_COLOR[c], s=18, zorder=3,
                       label=None if fu else CONDITION_LABEL[c])
    decorate_session_axis(ax, all_session_trials(all_trials), 0, ax.get_ylim()[1] * 1.15)
    ax.set_ylabel("Area between COM path and\nstraight start-target line (cm²)")
    ax.set_title("COM path deviation area per trial (∫|y| dx, onset to target validation, valid trials, peak speed ≤ 60 cm/s)")
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.14), fontsize=9, ncol=5)
    fig.tight_layout()
    fig.savefig(OUT_DIR / "com_area_per_trial.png", dpi=200, bbox_inches="tight")
    fig.savefig(OUT_DIR / "com_area_per_trial.svg", bbox_inches="tight")
    plt.close(fig)


def forward_backward_cm(tr):
    """Max forward (+y) and max backward (-y) COM displacement from the
    onset position, onset to target validation. Backward is returned negative."""
    y = centered_com_cm(tr)[1]
    return max(y.max(), 0.0), min(y.min(), 0.0)


def save_forward_backward_plot(all_trials):
    """One panel per condition: max forward / max backward COM displacement
    per trial across the session, with the perturbation onset marked."""
    conds = list(all_trials)
    vals = {c: np.array([forward_backward_cm(t) for t in all_trials[c]]) for c in conds}
    lim = max(np.abs(v).max() for v in vals.values()) * 1.25
    fig, axes = plt.subplots(len(conds), 1, figsize=(session_figwidth(), 4.2 * len(conds)),
                             sharex=True, squeeze=False)
    for i, c in enumerate(conds):
        ax = axes[i, 0]
        trs = all_trials[c]
        seq = np.array([trial_x(t) for t in trs])
        fwd, bwd = vals[c][:, 0], vals[c][:, 1]
        ax.axhline(0, color="0.25", lw=0.8)
        ax.plot(seq, fwd, color="tab:green", lw=1, alpha=0.6)
        ax.scatter(seq, fwd, color="tab:green", marker="^", s=22, zorder=3, label="Max forward")
        ax.plot(seq, bwd, color="tab:purple", lw=1, alpha=0.6)
        ax.scatter(seq, bwd, color="tab:purple", marker="v", s=22, zorder=3, label="Max backward")
        decorate_session_axis(ax, trs, -lim, lim, annotate=(i == 0))
        ax.set_ylabel(f"{CONDITION_LABEL[c]}\nCOM y displacement (cm)")
        ax.set_title(CONDITION_LABEL[c], loc="left", fontsize=11, color=COND_COLOR[c], fontweight="bold")
    axes[0, 0].set_title("Max forward (+) and backward (−) COM displacement per trial, "
                         "relative to onset (valid trials, peak speed ≤ 60 cm/s)")
    axes[-1, 0].legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.2), fontsize=9, ncol=4)
    fig.tight_layout()
    fig.savefig(OUT_DIR / "com_forward_backward_per_trial.png", dpi=200, bbox_inches="tight")
    fig.savefig(OUT_DIR / "com_forward_backward_per_trial.svg", bbox_inches="tight")
    plt.close(fig)


BIN_SIZE = 10  # trials per violin in the binned session plots


def bin_groups(trs, metric):
    """Group a per-trial metric into consecutive bins of BIN_SIZE trials of the
    session (bin k = trials k*10 ... k*10+9). Returns {bin: values}."""
    out = {}
    for t in trs:
        out.setdefault(trial_seq(t) // BIN_SIZE, []).append(metric(t))
    return {k: np.asarray(v) for k, v in sorted(out.items())}


def drop_pre_onset(trs):
    """Remove the trials of a force-field block that come before the first
    perturbed trial (no motor force yet, e.g. block 1 trials 0-3)."""
    on = [trial_seq(t) for t in trs if force_on(t)]
    if not on:
        return list(trs)
    first = min(on)
    return [t for t in trs
            if not (t["force_mode"] != "none" and not force_on(t) and trial_seq(t) < first)]


def bin_center(k):
    """x centre of bin k (block lengths are multiples of BIN_SIZE, so a bin
    never straddles two blocks)."""
    return seq_x(k * BIN_SIZE + (BIN_SIZE - 1) / 2)


def bin_width(k):
    return BIN_SIZE * trial_w(k * BIN_SIZE)


def draw_violins(ax, groups, color, offset=0.0, width=0.8, label=None, marker="o"):
    """Violin per bin, individual trials as jittered dots, and the bin mean
    joined by a line across the session. offset and width are fractions of
    the bin width on the x axis (bins of long blocks are narrower)."""
    rng = np.random.default_rng(0)
    keys = [k for k, v in groups.items() if len(v) > 1]
    bw = np.array([bin_width(k) for k in keys])
    pos = np.array([bin_center(k) for k in keys]) + offset * bw
    parts = ax.violinplot([groups[k] for k in keys], positions=pos, widths=width * bw,
                          showextrema=False, showmedians=False)
    for body in parts["bodies"]:
        body.set_facecolor(color); body.set_edgecolor(color); body.set_alpha(0.35)
    for p, k, w in zip(pos, keys, bw * width):
        d = groups[k]
        ax.scatter(p + rng.uniform(-w * 0.15, w * 0.15, len(d)), d,
                   color=color, s=8, alpha=0.6, zorder=3, linewidths=0)
    means = np.array([groups[k].mean() for k in keys])
    ax.plot(pos, means, color=color, lw=1.2, alpha=0.9, zorder=4)
    ax.scatter(pos, means, color=color, edgecolor="k", marker=marker, s=40, zorder=5,
               label=label)


def save_area_binned_plot(all_trials):
    """Same as com_area_per_trial, but trials pooled 10 by 10: one violin per
    bin and condition."""
    fig, ax = plt.subplots(figsize=(session_figwidth(), 5))
    conds = list(all_trials)
    w = 0.8 / len(conds)  # fraction of the bin width per condition
    ymax = 0
    for i, c in enumerate(conds):
        groups = bin_groups(drop_pre_onset(all_trials[c]), path_area_cm2)
        draw_violins(ax, groups, COND_COLOR[c], offset=(i - (len(conds) - 1) / 2) * w,
                     width=w * 0.95, label=f"{CONDITION_LABEL[c]} (bin mean)")
        ymax = max(ymax, max(v.max() for v in groups.values()))
    decorate_session_axis(ax, all_session_trials(all_trials), 0, ymax * 1.3)
    ax.set_ylabel("Area between COM path and\nstraight start-target line (cm²)")
    ax.set_title(f"COM path deviation area, trials pooled by {BIN_SIZE} "
                 "(∫|y| dx, onset to target validation, valid trials, peak speed ≤ 60 cm/s,\n"
                 "unperturbed trials before the perturbation onset excluded)")
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.14), fontsize=9, ncol=5)
    fig.tight_layout()
    fig.savefig(OUT_DIR / f"com_area_per_{BIN_SIZE}_trials.png", dpi=200, bbox_inches="tight")
    fig.savefig(OUT_DIR / f"com_area_per_{BIN_SIZE}_trials.svg", bbox_inches="tight")
    plt.close(fig)


def save_forward_backward_binned_plot(all_trials):
    """Same as com_forward_backward_per_trial, but trials pooled 10 by 10:
    one violin per bin for max forward and for max backward displacement."""
    conds = list(all_trials)
    vals = {c: np.array([forward_backward_cm(t) for t in all_trials[c]]) for c in conds}
    lim = max(np.abs(v).max() for v in vals.values()) * 1.25
    fig, axes = plt.subplots(len(conds), 1, figsize=(session_figwidth(), 4.2 * len(conds)),
                             sharex=True, squeeze=False)
    for i, c in enumerate(conds):
        ax = axes[i, 0]
        trs = drop_pre_onset(all_trials[c])
        ax.axhline(0, color="0.25", lw=0.8)
        draw_violins(ax, bin_groups(trs, lambda t: forward_backward_cm(t)[0]), "tab:green",
                     label="Max forward (bin mean)", marker="^")
        draw_violins(ax, bin_groups(trs, lambda t: forward_backward_cm(t)[1]), "tab:purple",
                     label="Max backward (bin mean)", marker="v")
        decorate_session_axis(ax, all_trials[c], -lim, lim, annotate=(i == 0))
        ax.set_ylabel(f"{CONDITION_LABEL[c]}\nCOM y displacement (cm)")
        ax.set_title(CONDITION_LABEL[c], loc="left", fontsize=11, color=COND_COLOR[c], fontweight="bold")
    axes[0, 0].set_title(f"Max forward (+) and backward (−) COM displacement, trials pooled by "
                         f"{BIN_SIZE}, relative to onset (valid trials, peak speed ≤ 60 cm/s,\n"
                         "unperturbed trials before the perturbation onset excluded)")
    axes[-1, 0].legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.2), fontsize=9, ncol=4)
    fig.tight_layout()
    fig.savefig(OUT_DIR / f"com_forward_backward_per_{BIN_SIZE}_trials.png", dpi=200, bbox_inches="tight")
    fig.savefig(OUT_DIR / f"com_forward_backward_per_{BIN_SIZE}_trials.svg", bbox_inches="tight")
    plt.close(fig)


def p_stars(p):
    return "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else "n.s."


def save_block_stats_plot(all_trials, value, name, ylabel, title):
    """Boxplot of one per-trial value per block and condition, valid trials
    only. Welch t-test (means) and Levene test (spread) between conditions
    for each block. Saves <name>_per_block.png/.svg and <name>_stats.csv."""
    conds = list(all_trials)
    blocks = sorted(BLOCKS)
    vals = {(c, b): np.array([value(t) for t in all_trials[c]
                              if t["block"] == b and t["valid"]])
            for c in conds for b in blocks}

    rows = []
    for b in blocks:
        a, o = vals[(conds[0], b)], vals[(conds[1], b)]
        if len(a) > 1 and len(o) > 1:
            t_stat, p_t = ttest_ind(a, o, equal_var=False)
            _, p_lev = levene(a, o, center="median")
        else:  # e.g. follow-up blocks: no data for one condition yet
            t_stat = p_t = p_lev = np.nan
        mean = lambda v: v.mean() if len(v) else np.nan
        sd = lambda v: v.std(ddof=1) if len(v) > 1 else np.nan
        rows.append({
            "block": BLOCKS[b]["label"],
            f"n_{conds[0]}": len(a), f"mean_{conds[0]}_cm": mean(a), f"sd_{conds[0]}_cm": sd(a),
            f"n_{conds[1]}": len(o), f"mean_{conds[1]}_cm": mean(o), f"sd_{conds[1]}_cm": sd(o),
            "welch_t": t_stat, "welch_p": p_t, "levene_p": p_lev,
        })
    stats = pd.DataFrame(rows)
    stats.to_csv(OUT_DIR / f"{name}_stats.csv", index=False)

    fig, ax = plt.subplots(figsize=(max(11, 1.5 * len(blocks)), 5))
    width, rng = 0.35, np.random.default_rng(0)
    for i, c in enumerate(conds):
        keep = [j for j, b in enumerate(blocks) if len(vals[(c, b)])]
        pos = np.array(keep) + (i - 0.5) * width
        data = [vals[(c, blocks[j])] for j in keep]
        bp = ax.boxplot(data, positions=pos, widths=width * 0.8, patch_artist=True,
                        showfliers=False, medianprops=dict(color="k"))
        for box in bp["boxes"]:
            box.set_facecolor(COND_COLOR[c]); box.set_alpha(0.35)
        for p, d in zip(pos, data):
            ax.scatter(p + rng.uniform(-width * 0.25, width * 0.25, len(d)), d,
                       color=COND_COLOR[c], s=14, alpha=0.85, zorder=3,
                       label=CONDITION_LABEL[c] if p == pos[0] else None)

    # y range: data range (always including 0) plus headroom for the p-values
    allv = np.concatenate([v for v in vals.values() if len(v)])
    lo, hi = min(allv.min(), 0.0), max(allv.max(), 0.0)
    span = hi - lo if hi > lo else 1.0
    for j, r in stats.iterrows():
        if np.isnan(r.welch_p):
            continue
        ax.text(j, hi + 0.05 * span, f"{p_stars(r.welch_p)}\n" + ("p<0.001" if r.welch_p < 0.001 else f"p={r.welch_p:.3f}"),
                ha="center", va="bottom", fontsize=9)
    ax.axhline(0, color="0.25", ls="--", lw=0.8)
    ax.set_xticks(range(len(blocks)))
    ax.set_xticklabels([f"{BLOCKS[b]['label']}\n({BLOCKS[b]['force_mode']})" for b in blocks])
    ax.set_ylabel(ylabel)
    ax.set_ylim(lo - 0.05 * span, hi + 0.30 * span)
    ax.set_title(f"{title}, valid trials only, peak speed ≤ {MAX_SPEED_CMS:g} cm/s "
                 "(Welch t-test between conditions)")
    ax.grid(True, axis="y", alpha=0.25)
    ax.legend(frameon=False, loc="lower right" if hi > -lo else "upper right")
    fig.tight_layout()
    fig.savefig(OUT_DIR / f"{name}_per_block.png", dpi=200, bbox_inches="tight")
    fig.savefig(OUT_DIR / f"{name}_per_block.svg", bbox_inches="tight")
    plt.close(fig)
    return stats


def save_final_y_plot(all_trials):
    """Final COM y (at target validation, relative to onset) per block."""
    return save_block_stats_plot(
        all_trials, lambda t: centered_com_cm(t)[1][-1], "final_com_y",
        "Final COM y position (cm)\nrelative to movement onset",
        "Final COM y position at target validation")


def save_forward_backward_block_plots(all_trials):
    """Max forward and max backward COM displacement per block."""
    fwd = save_block_stats_plot(
        all_trials, lambda t: forward_backward_cm(t)[0], "max_forward_com_y",
        "Max forward COM y (cm)\nrelative to movement onset",
        "Max forward COM displacement (onset to target validation)")
    bwd = save_block_stats_plot(
        all_trials, lambda t: forward_backward_cm(t)[1], "max_backward_com_y",
        "Max backward COM y (cm)\nrelative to movement onset",
        "Max backward COM displacement (onset to target validation)")
    return fwd, bwd


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main():
    all_trials = {}
    for cond, name in {**CONDITIONS, **EXTRA_CONDITIONS}.items():
        cdir = OUT_DIR / f"cond{cond}_{name}"
        trial_dir = cdir / "trials"
        ind_dir = cdir / "com_plots" / "individual_trials"
        blk_dir = cdir / "com_plots" / "blocks"
        for d in (trial_dir, ind_dir, blk_dir):
            d.mkdir(parents=True, exist_ok=True)

        trials, block_offset, seq_offset = [], 0, 0
        for file_id in CONDITION_FILES[cond]:
            data_file = DATA_DIR / f"experiment_data_{file_id}.tsv"
            if not data_file.exists():
                print(f"{cond}: {data_file.name} not found, skipped")
                continue
            data = pd.read_csv(data_file, sep="\t", low_memory=False)
            if DATA_DIR.name in RECOMPUTE_COM_SESSIONS:
                for line in recompute_com(data, DATA_DIR / f"experiment_config_{file_id}.json"):
                    print(f"{file_id}: COM recomputed offline, {line}")
            n_fixed = fix_marker_dropouts(data)
            print(f"{file_id}: {n_fixed} frames with all markers occluded -> COM interpolated")
            layout = file_layout(file_id, data, load_block_config(file_id), block_offset, seq_offset)
            for info in layout.values():
                BLOCKS.setdefault(info["gblock"], info)
            trs = segment_trials(data, layout)
            for t in trs:
                t["file"] = file_id
            trials += trs
            block_offset += len(layout)
            seq_offset = max(i["start"] + i["n"] for i in layout.values())
            print(f"{file_id} -> condition {cond}: {len(trs)} trials segmented, "
                  f"{sum(not t['valid'] for t in trs)} invalid")
        for t in trials:
            t["peak_speed"] = com_speed_cms(t)[1].max()
            t["too_fast"] = t["peak_speed"] > MAX_SPEED_CMS
        n_fast = sum(t["valid"] and t["too_fast"] for t in trials)
        print(f"{cond}: {n_fast} valid trials excluded (peak COM speed > {MAX_SPEED_CMS:g} cm/s): "
              + ", ".join(f"{t['block_label']} trial {t['trial']} ({t['peak_speed']:.0f} cm/s)"
                          for t in trials if t["valid"] and t["too_fast"]))
        # invalid and too-fast trials are kept in the CSV files but excluded from every plot
        all_trials[cond] = [t for t in trials if t["valid"] and not t["too_fast"]]

        rows = []
        for tr in trials:
            tr["data"].to_csv(trial_dir / f"{tr['prefix']}_trial_{tr['trial']}.csv", index=False)
            plot_file = ind_dir / f"{tr['prefix']}_trial_{tr['trial']}_com.png"
            if tr["valid"] and not tr["too_fast"]:
                save_individual_plot(tr, ind_dir, cond)
            else:
                plot_file.unlink(missing_ok=True)  # remove plots from earlier runs
            x, y = centered_com_cm(tr)
            k = reach_index(tr)
            t = tr["data"]["time_rel"].to_numpy()
            rows.append({
                "condition": cond, "file": tr["file"], "followup": tr["followup"],
                "block": tr["block"], "block_label": tr["block_label"],
                "local_block": tr["local_block"], "trial": tr["trial"], "session_trial": tr["seq"],
                "force_mode": tr["force_mode"], "direction": tr["direction"],
                "valid": tr["valid"], "excluded_too_fast": tr["too_fast"], "end_event": tr["end_event"],
                "catch_trial": tr["catch_trial"], "channel_trial": tr["channel_trial"],
                "n_samples": len(x),
                "movement_time_s": t[k] if k is not None else np.nan,
                "total_time_s": t[-1],
                "x_at_reach_cm": x[k] if k is not None else np.nan,
                "max_abs_y_cm": np.abs(y).max(),
                "y_at_reach_cm": y[k] if k is not None else np.nan,
                "force_on": force_on(tr),
                "path_area_cm2": path_area_cm2(tr),
                "max_forward_cm": forward_backward_cm(tr)[0],
                "max_backward_cm": forward_backward_cm(tr)[1],
                "peak_speed_cms": com_speed_cms(tr)[1].max(),
                "time_to_peak_speed_s": com_speed_cms(tr)[0][np.argmax(com_speed_cms(tr)[1])],
            })
        pd.DataFrame(rows).to_csv(cdir / "trials_summary.csv", index=False)

        valid = all_trials[cond]
        ylim = ylim_for(valid)
        for b in sorted({t["block"] for t in valid}):
            save_block_plot([t for t in valid if t["block"] == b], blk_dir, cond, ylim)

        n_inv = sum(not t["valid"] for t in trials)
        print(f"{cond} ({name}): {len(trials)} trials segmented, {n_inv} invalid -> {cdir}")

    all_trials = {c: all_trials[c] for c in CONDITIONS}  # extra conditions: no comparison
    save_comparison_plot(all_trials, ylim_for([t for trs in all_trials.values() for t in trs]))
    print(f"Comparison figure -> {OUT_DIR / 'comparison_blocks_com.png'}")
    # same speed axes for both conditions
    lims = speed_limits([t for trs in all_trials.values() for t in trs])
    for cond, trials in all_trials.items():
        blk_dir = OUT_DIR / f"cond{cond}_{CONDITIONS[cond]}" / "com_plots" / "blocks"
        for b in sorted({t["block"] for t in trials}):
            save_block_speed_plot([t for t in trials if t["block"] == b], blk_dir, cond, lims)
    save_comparison_speed_plot(all_trials, lims)
    print(f"Speed comparison  -> {OUT_DIR / 'comparison_blocks_com_speed.png'}")
    save_area_plot(all_trials)
    print(f"Path area         -> {OUT_DIR / 'com_area_per_trial.png'}")
    save_forward_backward_plot(all_trials)
    print(f"Forward/backward  -> {OUT_DIR / 'com_forward_backward_per_trial.png'}")
    save_area_binned_plot(all_trials)
    print(f"Path area (bins)  -> {OUT_DIR / f'com_area_per_{BIN_SIZE}_trials.png'}")
    save_forward_backward_binned_plot(all_trials)
    print(f"Fwd/bwd (bins)    -> {OUT_DIR / f'com_forward_backward_per_{BIN_SIZE}_trials.png'}")
    stats = save_final_y_plot(all_trials)
    print(f"Final COM y       -> {OUT_DIR / 'final_com_y_per_block.png'}")
    print(stats.round(3).to_string(index=False))
    fwd, bwd = save_forward_backward_block_plots(all_trials)
    print(f"Max forward       -> {OUT_DIR / 'max_forward_com_y_per_block.png'}")
    print(fwd.round(3).to_string(index=False))
    print(f"Max backward      -> {OUT_DIR / 'max_backward_com_y_per_block.png'}")
    print(bwd.round(3).to_string(index=False))


if __name__ == "__main__":
    configure(sys.argv[1] if len(sys.argv) > 1 else ROOT / DEFAULT_SESSION)
    main()
