#!/usr/bin/env python3
"""
Step 5 - Joint-angle analysis of one session, trial by trial.

Usage:
    python step5_analyze_joints.py <session>

Trials, blocks, conditions and exclusions come from ../segment_trials.py
(same functions), so the trial set is identical to the COM analysis:
movement onset -> target validation, valid trials with peak COM speed
<= MAX_SPEED_CMS in the figures, every trial in the CSV files.

Per trial (IK angles from step 4):
  * lead/trail legs: lead = leg on the side the participant moves towards
    (right leg for rightward trials). Midline coordinates whose sign depends on
    left/right (pelvis list/rotation, lumbar bending/rotation) are flipped
    for leftward trials, so every trial reads as a rightward movement.
  * angles relative to their value at movement onset (delta, deg);
  * metrics on onset -> target reached (fallback: validation):
        onset    absolute angle at onset
        peak     signed delta of largest magnitude
        rom      max - min
        reach    delta when the target is reached
        final    delta at target validation
  * time-normalised delta trajectory, onset -> target reached, N_POINTS samples.

Outputs (<session>/Segmented_trial/joint_analysis/):
    joint_trials_summary.csv              one row per trial, ids + <coord>__<metric>
    joint_trajectories_normalised.csv     one row per trial x coordinate, p000..p100
    trials/<cond>/<prefix>_trial_<t>_joints.csv   angles of every trial
    mean_curves_per_block.png/.svg        mean +- SD delta curves, conditions overlaid
    <metric>_per_block.png/.svg           boxplots per block and condition + Welch p
    joint_block_stats.csv                 Welch / Levene tests, every coord x metric x block
    rom_per_trial.png/.svg                ROM across the session (perturbation onset marked)
    ik_quality_per_trial.png              IK marker RMS error per trial
"""

import argparse
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import levene, ttest_ind

import osim_utils as U
import pipeline_config as cfg

sys.path.insert(0, str(cfg.DATA_ROOT))
import segment_trials as st  # noqa: E402

METRICS = {"peak": "Peak change from onset (deg)", "rom": "Range of motion (deg)",
           "reach": "Change at target reached (deg)", "final": "Change at target validation (deg)",
           "onset": "Angle at movement onset (deg)"}
BOX_METRICS = ["peak", "rom"]


# --------------------------------------------------------------------------
# Loading and segmentation (reuses segment_trials.py)
# --------------------------------------------------------------------------

def load_session(session):
    st.configure(cfg.session_dir(session))
    st.BLOCKS.clear()
    odir = cfg.out_dir(session)
    all_trials = {}
    for cond in st.CONDITIONS:
        trials, block_offset, seq_offset = [], 0, 0
        for file_id in st.CONDITION_FILES[cond]:
            tsv = U.tsv_path(session, file_id)
            if not tsv.exists():
                continue
            data = pd.read_csv(tsv, sep="\t", low_memory=False)
            st.fix_marker_dropouts(data)
            layout = st.file_layout(file_id, data, st.load_block_config(file_id), block_offset, seq_offset)
            for info in layout.values():
                st.BLOCKS.setdefault(info["gblock"], info)
            block_offset += len(layout)
            seq_offset = max(i["start"] + i["n"] for i in layout.values())
            ik_file = odir / f"ik_{file_id}_on_tsv.csv"
            if not ik_file.exists():
                print(f"{cond}: {ik_file.name} missing (steps 1-4 not run for file {file_id}), skipped")
                continue
            ik = pd.read_csv(ik_file)
            if len(ik) != len(data):
                raise ValueError(f"{ik_file.name}: {len(ik)} rows, TSV has {len(data)}: rerun step 4")
            data = pd.concat([data, ik.drop(columns=["tsv_row", "frame_number"])], axis=1)
            trs = st.segment_trials(data, layout)
            for t in trs:
                t["file"] = file_id
                t["cond"] = cond
                t["peak_speed"] = st.com_speed_cms(t)[1].max()
                t["too_fast"] = t["peak_speed"] > st.MAX_SPEED_CMS
                add_joint_data(t)
            trials += trs
        all_trials[cond] = trials
        print(f"{st.CONDITION_LABEL[cond]}: {len(trials)} trials with joint angles, "
              f"{sum(kept(t) for t in trials)} kept for the figures")
    return all_trials


def kept(t):
    return t["valid"] and not t["too_fast"]


def available_coords(seg):
    return sorted(c[3:] for c in seg.columns if c.startswith("ik.") and not c.startswith("ik.marker"))


def add_joint_data(t):
    """Lead/trail + mirrored angles, deltas, metrics and normalised curves."""
    seg = t["data"]
    raw = set(available_coords(seg))
    right = t["direction"] == "RIGHTWARD"
    ang = {}
    for base in cfg.BILATERAL_COORDS:
        if f"{base}_r" not in raw:
            continue
        r, l = seg[f"ik.{base}_r"].to_numpy(float), seg[f"ik.{base}_l"].to_numpy(float)
        ang[f"{base}_lead"], ang[f"{base}_trail"] = (r, l) if right else (l, r)
        ang[f"{base}_r"], ang[f"{base}_l"] = r, l
    for c in cfg.MIDLINE_COORDS:
        if c in raw:
            v = seg[f"ik.{c}"].to_numpy(float)
            ang[c] = -v if (c in cfg.MIRRORED_MIDLINE and not right) else v
    # constant coordinates (locked, e.g. lumbar with the reduced marker set) are dropped
    ang = {k: v for k, v in ang.items() if np.nanstd(v) > 1e-6 or np.isnan(v).all()}

    k_reach = st.reach_index(t)
    k_end = len(seg) - 1
    k_mov = k_reach if k_reach is not None else k_end
    time = seg["time_rel"].to_numpy(float)
    metrics, curves = {}, {}
    for name, v in ang.items():
        if np.isnan(v[0]) or np.isnan(v[:k_mov + 1]).mean() > 0.2:
            continue  # no angle at onset or too many gaps
        d = v - v[0]
        mv = d[:k_mov + 1]
        i_pk = np.nanargmax(np.abs(mv))
        metrics[name] = dict(onset=v[0], peak=mv[i_pk], rom=np.nanmax(mv) - np.nanmin(mv),
                             reach=d[k_reach] if k_reach is not None else np.nan, final=d[k_end])
        tt, dd = time[:k_mov + 1], mv
        ok = np.isfinite(dd)
        if ok.sum() > 3 and tt[-1] > 0:
            curves[name] = np.interp(np.linspace(0, tt[-1], cfg.N_POINTS), tt[ok], dd[ok])
    t["angles"] = ang
    t["joint_metrics"] = metrics
    t["joint_curves"] = curves
    t["ik_rms_mm"] = float(np.nanmean(seg["ik.marker_rms_mm"])) if "ik.marker_rms_mm" in seg else np.nan


# --------------------------------------------------------------------------
# Tables
# --------------------------------------------------------------------------

def id_columns(t):
    return {"condition": t["cond"], "condition_name": st.CONDITIONS[t["cond"]], "file": t["file"],
            "followup": t["followup"], "block": t["block"], "block_label": t["block_label"],
            "local_block": t["local_block"], "trial": t["trial"], "session_trial": t["seq"],
            "force_mode": t["force_mode"], "direction": t["direction"], "valid": t["valid"],
            "excluded_too_fast": t["too_fast"], "catch_trial": t["catch_trial"],
            "channel_trial": t["channel_trial"], "force_on": st.force_on(t),
            "reached": st.reach_index(t) is not None,
            "movement_time_s": t["data"]["time_rel"].iloc[st.reach_index(t)] if st.reach_index(t) is not None else np.nan,
            "ik_rms_mm": t["ik_rms_mm"]}


def save_tables(all_trials, adir):
    rows, curves = [], []
    for cond, trs in all_trials.items():
        tdir = adir / "trials" / f"cond{cond}_{st.CONDITIONS[cond]}"
        tdir.mkdir(parents=True, exist_ok=True)
        for t in trs:
            ids = id_columns(t)
            row = dict(ids)
            for c, m in t["joint_metrics"].items():
                for k, v in m.items():
                    row[f"{c}__{k}"] = v
            rows.append(row)
            for c, y in t["joint_curves"].items():
                curves.append({**ids, "coordinate": c,
                               **{f"p{i:03d}": v for i, v in enumerate(y)}})
            seg = t["data"]
            out = pd.DataFrame({"time_rel": seg["time_rel"].to_numpy(),
                                "marker_timestamp": seg["marker_timestamp"].to_numpy(),
                                **{f"{k}_deg": v for k, v in t["angles"].items()}})
            for c in ("ik.marker_rms_mm", "com.0", "com.1"):
                if c in seg:
                    out[c] = seg[c].to_numpy()
            out.to_csv(tdir / f"{t['prefix']}_trial_{t['trial']}_joints.csv", index=False)
    summary = pd.DataFrame(rows)
    summary.to_csv(adir / "joint_trials_summary.csv", index=False)
    pd.DataFrame(curves).to_csv(adir / "joint_trajectories_normalised.csv", index=False)
    return summary


# --------------------------------------------------------------------------
# Figures
# --------------------------------------------------------------------------

def plot_coords(all_trials):
    have = set()
    for trs in all_trials.values():
        for t in trs:
            have |= set(t["joint_curves"])
    return [c for c in cfg.PLOT_COORDS if c in have]


def save_mean_curves(all_trials, adir):
    coords = plot_coords(all_trials)
    blocks = sorted(st.BLOCKS)
    x = np.linspace(0, 100, cfg.N_POINTS)
    fig, axes = plt.subplots(len(coords), len(blocks), figsize=(2.6 * len(blocks), 1.9 * len(coords)),
                             sharex=True, sharey="row", squeeze=False)
    for r, c in enumerate(coords):
        for j, b in enumerate(blocks):
            ax = axes[r, j]
            for cond, trs in all_trials.items():
                ys = np.array([t["joint_curves"][c] for t in trs
                               if kept(t) and t["block"] == b and c in t["joint_curves"]])
                if len(ys) == 0:
                    continue
                m, s = ys.mean(axis=0), ys.std(axis=0)
                ax.plot(x, m, color=st.COND_COLOR[cond], lw=1.5,
                        label=f"{st.CONDITION_LABEL[cond]}" if (r, j) == (0, 0) else None)
                ax.fill_between(x, m - s, m + s, color=st.COND_COLOR[cond], alpha=0.2, lw=0)
            ax.axhline(0, color="0.3", lw=0.6)
            ax.grid(alpha=0.25)
            if r == 0:
                ax.set_title(f"{st.BLOCKS[b]['label']}\n({st.BLOCKS[b]['force_mode']})", fontsize=9)
            if j == 0:
                ax.set_ylabel(cfg.coord_label(c) + "\nΔ (deg)", fontsize=8)
            if r == len(coords) - 1:
                ax.set_xlabel("% onset → target", fontsize=8)
    fig.legend(loc="upper center", ncol=2, frameon=False, bbox_to_anchor=(0.5, 1.0))
    fig.suptitle("Joint angle change from movement onset (mean ± SD, valid trials)", y=1.015)
    fig.tight_layout()
    for ext in ("png", "svg"):
        fig.savefig(adir / f"mean_curves_per_block.{ext}", dpi=150, bbox_inches="tight")
    plt.close(fig)


def block_stats(all_trials):
    conds = list(all_trials)
    rows = []
    coords = sorted({c for trs in all_trials.values() for t in trs for c in t["joint_metrics"]})
    for c in coords:
        for metric in METRICS:
            for b in sorted(st.BLOCKS):
                vals = [np.array([t["joint_metrics"][c][metric] for t in all_trials[k]
                                  if kept(t) and t["block"] == b and c in t["joint_metrics"]], float)
                        for k in conds]
                vals = [v[np.isfinite(v)] for v in vals]
                row = {"coordinate": c, "metric": metric, "block": st.BLOCKS[b]["label"],
                       "force_mode": st.BLOCKS[b]["force_mode"]}
                for k, v in zip(conds, vals):
                    row.update({f"n_{k}": len(v), f"mean_{k}": v.mean() if len(v) else np.nan,
                                f"sd_{k}": v.std(ddof=1) if len(v) > 1 else np.nan})
                if len(conds) == 2 and all(len(v) > 1 for v in vals):
                    row["welch_t"], row["welch_p"] = ttest_ind(*vals, equal_var=False)
                    row["levene_p"] = levene(*vals, center="median")[1]
                rows.append(row)
    return pd.DataFrame(rows)


def save_metric_boxplots(all_trials, stats, adir, metric):
    coords = plot_coords(all_trials)
    blocks = sorted(st.BLOCKS)
    conds = list(all_trials)
    ncol = 2
    nrow = int(np.ceil(len(coords) / ncol))
    fig, axes = plt.subplots(nrow, ncol, figsize=(max(7, 1.1 * len(blocks)) * ncol, 3.0 * nrow), squeeze=False)
    width, rng = 0.35, np.random.default_rng(0)
    for ax, c in zip(axes.ravel(), coords):
        for i, k in enumerate(conds):
            for j, b in enumerate(blocks):
                v = np.array([t["joint_metrics"][c][metric] for t in all_trials[k]
                              if kept(t) and t["block"] == b and c in t["joint_metrics"]], float)
                v = v[np.isfinite(v)]
                if not len(v):
                    continue
                p = j + (i - 0.5) * width
                bp = ax.boxplot([v], positions=[p], widths=width * 0.8, patch_artist=True,
                                showfliers=False, medianprops=dict(color="k"))
                bp["boxes"][0].set_facecolor(st.COND_COLOR[k]); bp["boxes"][0].set_alpha(0.35)
                ax.scatter(p + rng.uniform(-width * 0.25, width * 0.25, len(v)), v, s=6,
                           color=st.COND_COLOR[k], alpha=0.8, zorder=3,
                           label=st.CONDITION_LABEL[k] if j == 0 else None)
        s = stats[(stats.coordinate == c) & (stats.metric == metric)]
        lo, hi = ax.get_ylim()
        ax.set_ylim(lo, hi + 0.12 * (hi - lo))  # room for the stars inside the axes
        for j, b in enumerate(blocks):
            r = s[s.block == st.BLOCKS[b]["label"]]
            if len(r) and "welch_p" in r and np.isfinite(r.welch_p.iloc[0]):
                ax.text(j, 0.97, st.p_stars(r.welch_p.iloc[0]), ha="center", va="top", fontsize=8,
                        transform=ax.get_xaxis_transform())
        ax.axhline(0, color="0.3", lw=0.6, ls="--")
        ax.set_xticks(range(len(blocks)))
        ax.set_xticklabels([st.BLOCKS[b]["label"] for b in blocks], fontsize=8)
        ax.set_title(cfg.coord_label(c), fontsize=10)
        ax.grid(axis="y", alpha=0.25)
    for ax in axes.ravel()[len(coords):]:
        ax.axis("off")
    axes[0, 0].legend(frameon=False, fontsize=8)
    fig.suptitle(f"{METRICS[metric]} per block (valid trials; Welch t-test between conditions)")
    fig.tight_layout()
    for ext in ("png", "svg"):
        fig.savefig(adir / f"{metric}_per_block.{ext}", dpi=150, bbox_inches="tight")
    plt.close(fig)


def save_session_plot(all_trials, adir, metric="rom"):
    coords = plot_coords(all_trials)
    kept_trials = {c: [t for t in trs if kept(t)] for c, trs in all_trials.items()}
    ref = [t for trs in kept_trials.values() for t in trs]
    fig, axes = plt.subplots(len(coords), 1, figsize=(st.session_figwidth(), 2.2 * len(coords)),
                             sharex=True, squeeze=False)
    for ax, c in zip(axes[:, 0], coords):
        allv = []
        for cond, trs in kept_trials.items():
            pts = [(st.trial_x(t), t["joint_metrics"][c][metric]) for t in trs if c in t["joint_metrics"]]
            if not pts:
                continue
            x, v = np.array(pts).T
            allv += list(v)
            ax.scatter(x, v, s=10, color=st.COND_COLOR[cond], label=st.CONDITION_LABEL[cond])
        hi = np.nanmax(allv) if allv else 1
        lo = min(0, np.nanmin(allv)) if allv else 0
        st.decorate_session_axis(ax, ref, lo, hi * 1.15 if hi > 0 else 1, annotate=False)
        ax.set_ylabel(cfg.coord_label(c), fontsize=8)
    axes[0, 0].legend(frameon=False, fontsize=8, ncol=2, loc="upper left")
    axes[0, 0].set_title(f"{METRICS[metric]} per trial across the session")
    fig.tight_layout()
    for ext in ("png", "svg"):
        fig.savefig(adir / f"{metric}_per_trial.{ext}", dpi=150, bbox_inches="tight")
    plt.close(fig)


def save_quality_plot(all_trials, adir):
    fig, ax = plt.subplots(figsize=(st.session_figwidth(), 3))
    ref = []
    for cond, trs in all_trials.items():
        x = [st.trial_x(t) for t in trs]
        ax.scatter(x, [t["ik_rms_mm"] for t in trs], s=10, color=st.COND_COLOR[cond],
                   label=st.CONDITION_LABEL[cond])
        ref += trs
    st.decorate_session_axis(ax, ref, 0, max(10, ax.get_ylim()[1]), annotate=False)
    ax.set_ylabel("Mean IK marker\nRMS error (mm)")
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(adir / "ik_quality_per_trial.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


def main(session):
    all_trials = load_session(session)
    if not any(all_trials.values()):
        raise RuntimeError("no trial with joint angles: run steps 1-4 first")
    adir = cfg.session_dir(session) / "Segmented_trial" / "joint_analysis"
    adir.mkdir(parents=True, exist_ok=True)
    save_tables(all_trials, adir)
    stats = block_stats(all_trials)
    stats.to_csv(adir / "joint_block_stats.csv", index=False)
    save_mean_curves(all_trials, adir)
    for m in BOX_METRICS:
        save_metric_boxplots(all_trials, stats, adir, m)
    save_session_plot(all_trials, adir, "rom")
    save_quality_plot(all_trials, adir)
    if "welch_p" in stats:
        sig = stats[(stats.welch_p < 0.05) & (stats.metric == "rom") & stats.coordinate.isin(cfg.PLOT_COORDS)]
        if len(sig):
            print("ROM differences between conditions (Welch p < 0.05, uncorrected, trial level; "
                  "full table in joint_block_stats.csv):")
            print(sig.groupby("coordinate")["block"].apply(", ".join).to_string())
    print(f"joint analysis -> {adir}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session")
    main(ap.parse_args().session)
