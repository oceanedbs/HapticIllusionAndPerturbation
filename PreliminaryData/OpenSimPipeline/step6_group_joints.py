#!/usr/bin/env python3
"""
Step 6 - Joint-angle results across participants.

Usage:
    python step6_group_joints.py [session ...]     (default: every session of
                                                    pipeline_config.SESSIONS
                                                    that has a step-5 output)

Input: <session>/Segmented_trial/joint_analysis/joint_trials_summary.csv and
joint_trajectories_normalised.csv (step 5).

Conditions are taken from the condition name (without/with vibration), never
from the file number, so the 16 Dec sessions (vibration recorded first) are
handled. Follow-up blocks are dropped (every participant: 6 main blocks).
Only valid trials not excluded for speed are used. Averages are computed
within each participant first, then across participants (equal weight).
Paired t-tests across participants (per block) are indicative only with
this few participants; use participant_block_means.csv for proper models.
Coordinates locked for some participants (lumbar with the reduced marker
set) are only averaged over the participants that have them.

Outputs (<PreliminaryData>/Average_joints/):
    group_trials.csv                 all kept trials of every participant
    participant_block_means.csv      per participant x condition x block x coordinate x metric
    group_block_stats.csv            group mean / SEM and paired t-test per block
    group_<metric>_per_block.png/.svg
    group_mean_curves_per_block.png/.svg
"""

import argparse

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import ttest_rel

import pipeline_config as cfg

OUT_DIR = cfg.DATA_ROOT / "Average_joints"
COND_ORDER = ["without_vibration", "with_vibration"]
COND_LABEL = {"without_vibration": "Without vibration", "with_vibration": "With vibration"}
COND_COLOR = {"without_vibration": "tab:orange", "with_vibration": "tab:blue"}
MARKERS = "osD^vP*X"
METRICS = {"peak": "Peak change from onset (deg)", "rom": "Range of motion (deg)"}


def load(sessions):
    trials, curves = [], []
    for s in sessions:
        adir = cfg.session_dir(s) / "Segmented_trial" / "joint_analysis"
        f = adir / "joint_trials_summary.csv"
        if not f.exists():
            print(f"{s}: {f} missing, run step 5 first - skipped")
            continue
        for name, lst in (("joint_trials_summary.csv", trials), ("joint_trajectories_normalised.csv", curves)):
            df = pd.read_csv(adir / name)
            df = df[~df["followup"] & df["valid"] & ~df["excluded_too_fast"]].copy()
            df["participant"] = s.split("_")[0]
            lst.append(df)
        print(f"{s}: {len(trials[-1])} trials kept")
    return pd.concat(trials, ignore_index=True), pd.concat(curves, ignore_index=True)


def participant_means(trials):
    rows = []
    metric_cols = [c for c in trials.columns if "__" in c]
    g = trials.groupby(["participant", "condition_name", "local_block"])
    for (p, cond, b), df in g:
        for col in metric_cols:
            coord, metric = col.split("__")
            v = df[col].dropna()
            if len(v):
                rows.append(dict(participant=p, condition=cond, block=b, coordinate=coord,
                                 metric=metric, mean=v.mean(), n=len(v),
                                 force_mode=df["force_mode"].iloc[0]))
    return pd.DataFrame(rows)


def group_stats(pm):
    rows = []
    for (coord, metric, b), df in pm.groupby(["coordinate", "metric", "block"]):
        row = dict(coordinate=coord, metric=metric, block=b, force_mode=df["force_mode"].iloc[0])
        wide = df.pivot(index="participant", columns="condition", values="mean")
        for c in COND_ORDER:
            v = wide[c].dropna() if c in wide else pd.Series(dtype=float)
            row.update({f"n_{c}": len(v), f"mean_{c}": v.mean(),
                        f"sem_{c}": v.std(ddof=1) / np.sqrt(len(v)) if len(v) > 1 else np.nan})
        if all(c in wide for c in COND_ORDER):
            both = wide[COND_ORDER].dropna()
            if len(both) > 1:
                row["paired_t"], row["paired_p"] = ttest_rel(both[COND_ORDER[0]], both[COND_ORDER[1]])
        rows.append(row)
    return pd.DataFrame(rows)


def coords_to_plot(pm):
    have = set(pm["coordinate"])
    return [c for c in cfg.PLOT_COORDS if c in have]


def plot_metric(pm, stats, metric):
    coords = coords_to_plot(pm)
    parts = sorted(pm["participant"].unique())
    blocks = sorted(pm["block"].unique())
    ncol = 2
    nrow = int(np.ceil(len(coords) / ncol))
    fig, axes = plt.subplots(nrow, ncol, figsize=(7 * ncol, 2.8 * nrow), squeeze=False, sharex=True)
    for ax, coord in zip(axes.ravel(), coords):
        d = pm[(pm.coordinate == coord) & (pm.metric == metric)]
        for i, cond in enumerate(COND_ORDER):
            off = (i - 0.5) * 0.15
            for k, p in enumerate(parts):
                dp = d[(d.condition == cond) & (d.participant == p)].sort_values("block")
                ax.scatter(dp.block + off, dp["mean"], s=14, marker=MARKERS[k % len(MARKERS)],
                           color=COND_COLOR[cond], alpha=0.5,
                           label=p if (i == 0 and coord == coords[0]) else None)
            s = stats[(stats.coordinate == coord) & (stats.metric == metric)].sort_values("block")
            ax.errorbar(s.block + off, s[f"mean_{cond}"], yerr=s[f"sem_{cond}"], color=COND_COLOR[cond],
                        lw=1.8, capsize=3, label=COND_LABEL[cond] if coord == coords[0] else None)
        ax.axhline(0, color="0.3", lw=0.6, ls="--")
        ax.set_title(cfg.coord_label(coord), fontsize=10)
        ax.grid(alpha=0.25)
        ax.set_xticks(blocks)
        modes = d.drop_duplicates("block").set_index("block")["force_mode"]
        ax.set_xticklabels([f"B{b}\n({modes.get(b, '-')})" for b in blocks], fontsize=8)
    for ax in axes.ravel()[len(coords):]:
        ax.axis("off")
    axes[0, 0].legend(frameon=False, fontsize=7, ncol=2)
    fig.suptitle(f"{METRICS[metric]}: participant means (symbols) and group mean ± SEM")
    fig.tight_layout()
    for ext in ("png", "svg"):
        fig.savefig(OUT_DIR / f"group_{metric}_per_block.{ext}", dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_curves(curves):
    pcols = [c for c in curves.columns if c.startswith("p") and c[1:].isdigit()]
    coords = [c for c in cfg.PLOT_COORDS if c in set(curves["coordinate"])]
    blocks = sorted(curves["local_block"].unique())
    x = np.linspace(0, 100, len(pcols))
    # participant means first, then group mean +- SEM
    pm = curves.groupby(["participant", "condition_name", "local_block", "coordinate"])[pcols].mean().reset_index()
    fig, axes = plt.subplots(len(coords), len(blocks), figsize=(2.6 * len(blocks), 1.9 * len(coords)),
                             sharex=True, sharey="row", squeeze=False)
    for r, coord in enumerate(coords):
        for j, b in enumerate(blocks):
            ax = axes[r, j]
            for cond in COND_ORDER:
                y = pm[(pm.coordinate == coord) & (pm.local_block == b) & (pm.condition_name == cond)][pcols].to_numpy()
                if not len(y):
                    continue
                m = y.mean(axis=0)
                sem = y.std(axis=0, ddof=1) / np.sqrt(len(y)) if len(y) > 1 else np.zeros_like(m)
                ax.plot(x, m, color=COND_COLOR[cond], lw=1.5,
                        label=COND_LABEL[cond] if (r, j) == (0, 0) else None)
                ax.fill_between(x, m - sem, m + sem, color=COND_COLOR[cond], alpha=0.2, lw=0)
            ax.axhline(0, color="0.3", lw=0.6)
            ax.grid(alpha=0.25)
            if r == 0:
                mode = curves[curves.local_block == b]["force_mode"].iloc[0]
                ax.set_title(f"Block {b}\n({mode})", fontsize=9)
            if j == 0:
                ax.set_ylabel(cfg.coord_label(coord) + "\nΔ (deg)", fontsize=8)
            if r == len(coords) - 1:
                ax.set_xlabel("% onset → target", fontsize=8)
    fig.legend(loc="upper center", ncol=2, frameon=False, bbox_to_anchor=(0.5, 1.0))
    n = curves["participant"].nunique()
    fig.suptitle(f"Joint angle change from onset, group mean ± SEM of participant means (n = {n})", y=1.015)
    fig.tight_layout()
    for ext in ("png", "svg"):
        fig.savefig(OUT_DIR / f"group_mean_curves_per_block.{ext}", dpi=150, bbox_inches="tight")
    plt.close(fig)


def main(sessions):
    OUT_DIR.mkdir(exist_ok=True)
    trials, curves = load(sessions)
    trials.to_csv(OUT_DIR / "group_trials.csv", index=False)
    pm = participant_means(trials)
    pm.to_csv(OUT_DIR / "participant_block_means.csv", index=False)
    stats = group_stats(pm)
    stats.to_csv(OUT_DIR / "group_block_stats.csv", index=False)
    for m in METRICS:
        plot_metric(pm, stats, m)
    plot_curves(curves)
    print(f"group joint analysis ({trials['participant'].nunique()} participants) -> {OUT_DIR}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sessions", nargs="*")
    a = ap.parse_args()
    main(a.sessions or list(cfg.SESSIONS))
