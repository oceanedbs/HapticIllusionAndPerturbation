#!/usr/bin/env python3
"""
EXPLORATORY statistical parametric mapping (SPM1D) of the COM y(t) between the
two conditions (with vs without vibration), per block, 4 participants pooled.

Input: Average_4_participants/group_trials.csv (written by
average_4_participants.py: the kept trials) and the segmented trial files
(<session>/Segmented_trial/cond<file>_*/trials/Block_<b>_trial_<t>.csv).

Method: each trial's COM path is resampled on N_POINTS of normalised time
(0 = onset, 1 = target validation), as in average_4_participants.py. For each
block, a two-sample SPM t-test compares y(t) with - without vibration
(unequal variances, two-tailed, random field theory threshold at ALPHA),
node t = 0 excluded (every path starts at 0: zero variance).
All trials of the 4 participants are pooled and treated as independent
samples: this is pseudo-replication (trials of one participant are not
independent), so the result is only descriptive / exploratory.

Outputs (in Average_4_participants/):
    mean_com_trajectory_spm.png/.svg
        top row: mean COM path of the pooled trials per condition (thick),
        participant means (thin); area between the two mean paths shaded
        where y(t) differs significantly.
        bottom row: SPM{t} over normalised time with the critical threshold
        (t > 0: y higher with vibration).
    mean_com_trajectory_spm_clusters.csv
        significant clusters: block, start/end (% normalised time),
        direction, peak t, critical t, cluster p, number of trials.

Requires spm1d (pip install spm1d).
"""

import warnings
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
import numpy as np
import pandas as pd
import spm1d

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "Average_4_participants"
PARTICIPANTS = {
    "Armand": ROOT / "Armand_17_dec",
    "Alexis": ROOT / "Alexis_17_dec",
    "Apolline": ROOT / "Apolline_16_dec",
    "Oceane": ROOT / "Oceane_16_dec",
}
# data file (experiment_data_<file>.tsv) of each condition, per participant
COND_FILE = {
    "Armand": {"00": "00", "01": "01"},
    "Alexis": {"00": "00", "01": "01"},
    "Apolline": {"00": "01", "01": "00"},  # vibration first, then no vibration
    "Oceane": {"00": "01", "01": "00"},    # vibration first, then no vibration
}
CONDITIONS = {"00": "without_vibration", "01": "with_vibration"}
CONDITION_LABEL = {"00": "Without vibration", "01": "With vibration"}
COND_COLOR = {"00": "tab:orange", "01": "tab:blue"}
# participant lines: dashed = 17_dec session (naive), dotted = 16_dec session (non-naive)
PART_LS = {"Armand": "--", "Alexis": "--", "Apolline": ":", "Oceane": ":"}
PART_LABEL = {  # anonymised names shown in the figure
    "Armand": "Participant 1 (naive)",
    "Alexis": "Participant 2 (naive)",
    "Apolline": "Participant 3 (non-naive)",
    "Oceane": "Participant 4 (non-naive)",
}
N_POINTS = 101  # samples of the time-normalised trajectory
ALPHA = 0.05
SIG_COLOR = "crimson"
# nodes tested: all but t = 0, where every path is 0 (centred at onset, zero variance)
ROI = np.r_[False, np.ones(N_POINTS - 1, bool)]


def cond_dir(participant, cond):
    found = sorted((PARTICIPANTS[participant] / "Segmented_trial").glob(f"cond{COND_FILE[participant][cond]}_*"))
    if len(found) != 1:
        raise FileNotFoundError(f"{participant}: expected one folder cond{COND_FILE[participant][cond]}_*, found {found}")
    return found[0]


def normalised_path(row):
    """COM path (cm, centred at onset, movement towards +x) of one trial,
    resampled on N_POINTS of normalised time."""
    f = cond_dir(row.participant, row.condition) / "trials" / f"Block_{row.local_block}_trial_{row.trial}.csv"
    seg = pd.read_csv(f, usecols=["com.0", "com.1", "pacman_start_side", "time_rel"])
    x = (seg["com.0"].to_numpy(float) - seg["com.0"].iloc[0]) * 100.0
    y = (seg["com.1"].to_numpy(float) - seg["com.1"].iloc[0]) * 100.0
    if int(seg["pacman_start_side"].iloc[0]) == 1:
        x = -x
    t = seg["time_rel"].to_numpy(float)
    tn = (t - t[0]) / (t[-1] - t[0])
    u = np.linspace(0, 1, N_POINTS)
    return np.interp(u, tn, x), np.interp(u, tn, y)


def runs(mask):
    """(start, end) index pairs (inclusive) of the consecutive True runs of mask."""
    idx = np.flatnonzero(np.diff(np.r_[0, mask.astype(int), 0]))
    return list(zip(idx[::2], idx[1::2] - 1))


def main():
    trials = pd.read_csv(OUT_DIR / "group_trials.csv", dtype={"condition": str})
    trials["condition"] = trials["condition"].str.zfill(2)
    trials = trials[~trials["followup"]]
    blocks = {r.block: (r.block_label, r.force_mode)
              for r in trials.drop_duplicates("block").sort_values("block").itertuples()}

    paths = {}  # (cond, block, participant) -> list of (x, y)
    for r in trials.itertuples():
        paths.setdefault((r.condition, r.block, r.participant), []).append(normalised_path(r))

    conds = list(CONDITIONS)
    u = np.linspace(0, 100, N_POINTS)
    fig, axes = plt.subplots(2, len(blocks), figsize=(3.6 * len(blocks), 6.6), sharey="row",
                             squeeze=False, gridspec_kw={"height_ratios": [1.6, 1]})
    rows, ylim = [], 0
    for k, b in enumerate(blocks):
        ax, axt = axes[0, k], axes[1, k]
        if blocks[b][1] != "none":
            ax.set_facecolor("0.93")
            axt.set_facecolor("0.93")
        pooled = {}
        for c in conds:
            xy = [v for p in PARTICIPANTS for v in paths.get((c, b, p), [])]
            pooled[c] = (np.array([v[0] for v in xy]), np.array([v[1] for v in xy]))
            for p in PARTICIPANTS:
                pxy = paths.get((c, b, p))
                if pxy:
                    py = np.mean([v[1] for v in pxy], axis=0)
                    ax.plot(np.mean([v[0] for v in pxy], axis=0), py,
                            color=COND_COLOR[c], lw=0.8, alpha=0.35, ls=PART_LS[p])
                    ylim = max(ylim, np.abs(py).max())
        gx = {c: pooled[c][0].mean(axis=0) for c in conds}
        gy = {c: pooled[c][1].mean(axis=0) for c in conds}

        # SPM two-sample t-test on y(t): with (01) - without (00) vibration
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ti = spm1d.stats.ttest2(pooled["01"][1], pooled["00"][1], cov_model="unstructured",
                                    roi=ROI).inference(ALPHA, dirn=0)
        z, zc = np.ma.filled(np.ma.asarray(ti.z, dtype=float), np.nan), float(ti.zc)
        spm_cl = [(float(cl.endpoints[0]), float(cl.endpoints[1]), float(cl.p)) for cl in ti.clusters]

        for i0, i1 in runs(np.nan_to_num(np.abs(z)) > zc):
            i1e = min(i1 + 1, N_POINTS - 1)  # close the shaded area on the next node
            sl = slice(i0, i1e + 1)
            ax.fill(np.r_[gx["01"][sl], gx["00"][sl][::-1]], np.r_[gy["01"][sl], gy["00"][sl][::-1]],
                    color=SIG_COLOR, alpha=0.35, lw=0, zorder=3)
            axt.axvspan(u[i0], u[i1e], color=SIG_COLOR, alpha=0.2, lw=0)
            zz = z[i0:i1 + 1]
            rows.append({"block": b, "block_label": blocks[b][0], "force_mode": blocks[b][1],
                         "start_pct": u[i0], "end_pct": u[i1],
                         "direction": "with > without" if zz.mean() > 0 else "with < without",
                         "t_peak": float(zz[np.argmax(np.abs(zz))]), "t_crit": zc,
                         # cluster-level p of the spm1d cluster overlapping this run
                         "p_cluster": min((pv for e0, e1, pv in spm_cl if e0 <= i1 + 1 and e1 >= i0 - 1),
                                          default=np.nan),
                         "n_without": len(pooled["00"][1]), "n_with": len(pooled["01"][1])})

        for c in conds:
            ax.plot(gx[c], gy[c], color=COND_COLOR[c], lw=2.6, zorder=4)
            ax.scatter(gx[c][-1], gy[c][-1], color=COND_COLOR[c], marker="x", s=40, lw=2, zorder=5)
        ax.axhline(0, color="0.25", ls="--", lw=0.8)
        ax.grid(True, alpha=0.25)
        ax.set_title(f"{blocks[b][0]} ({blocks[b][1]})")
        ax.set_xlabel("x (cm)")

        axt.plot(u, z, color="k", lw=1.5)
        for s in (1, -1):
            axt.axhline(s * zc, color=SIG_COLOR, ls="--", lw=1)
        axt.axhline(0, color="0.25", lw=0.6)
        axt.text(1, zc, f"t* = {zc:.2f}", color=SIG_COLOR, fontsize=8, va="bottom")
        axt.grid(True, alpha=0.25)
        axt.set_xlim(0, 100)
        axt.set_xlabel("normalised time (%)")
        axt.set_title(f"n = {len(pooled['00'][1])} without / {len(pooled['01'][1])} with",
                      fontsize=8, color="0.3")

    axes[0, 0].set_ylabel("y (cm)")
    axes[1, 0].set_ylabel("SPM{t}  (with − without)")
    axes[0, 0].set_ylim(-max(1.0, ylim * 1.2), max(1.0, ylim * 1.2))
    h = [plt.Line2D([], [], color=COND_COLOR[c], lw=2.6) for c in conds]
    l = [f"{CONDITION_LABEL[c]} (mean of pooled trials)" for c in conds]
    for p in PARTICIPANTS:
        h.append(plt.Line2D([], [], color="0.4", lw=0.9, ls=PART_LS[p]))
        l.append(PART_LABEL[p])
    h += [Patch(color=SIG_COLOR, alpha=0.35), plt.Line2D([], [], color=SIG_COLOR, ls="--")]
    l += [f"y(t) differs (p < {ALPHA:g})", "critical t (RFT, two-tailed)"]
    fig.legend(h, l, frameon=False, fontsize=9, ncol=4, loc="lower center", bbox_to_anchor=(0.5, -0.09))
    fig.suptitle("EXPLORATORY: SPM two-sample t-test on COM y(t) between conditions, per block, "
                 "all trials of the 4 participants pooled (trials treated as independent: pseudo-replication)")
    fig.tight_layout()
    for ext in ("png", "svg"):
        fig.savefig(OUT_DIR / f"mean_com_trajectory_spm.{ext}", dpi=200, bbox_inches="tight")
    plt.close(fig)

    out = pd.DataFrame(rows, columns=["block", "block_label", "force_mode", "start_pct", "end_pct", "direction",
                                      "t_peak", "t_crit", "p_cluster", "n_without", "n_with"])
    out.to_csv(OUT_DIR / "mean_com_trajectory_spm_clusters.csv", index=False)
    print("Significant clusters (exploratory, pooled trials):")
    print(out.round(3).to_string(index=False) if len(out) else "none")
    print(f"Figure and table -> {OUT_DIR}")


if __name__ == "__main__":
    main()
