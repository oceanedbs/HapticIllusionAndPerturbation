#!/usr/bin/env python3
"""
COM and COP x and y vs time for the sensibility recordings of one session.

Usage:  python plot_sensibility_com.py <session folder>   (default: Guillaume_18_dec)

The sensibility TSVs hold no COM column, only the raw Vicon markers, so the COM
is recomputed with compute_com() from CodeExpe/NewWholeBodyExp/com_computation.py,
using the same 9 markers (vicon.MARKER_NAMES) and the height/weight adjustment
ratios logged in the session's experiment_data files.
The constant calibration offset is irrelevant here: the COM is shown as the
displacement from its mean over the first second, in cm; the COP (cop.x_m,
cop.y_m, combined from both force plates) is shown the same way, with its sign
flipped: the force-plate frame is rotated 180 deg about z relative to the Vicon
marker frame (COP anticorrelated with COM on x and y in every session), so
-COP displacement is the COP displacement in the marker frame.
Recordings with no Vicon data (vicon_is_recording == 0 throughout) are skipped.

Output: <session>/Sensibility/sensibility_com.png/.svg
"""

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "CodeExpe" / "NewWholeBodyExp"))
from com_computation import compute_com  # noqa: E402

MARKER_NAMES = {  # copy of vicon.MARKER_NAMES (vicon.py needs the Vicon SDK)
    "LTOE": "Left_foot2", "LMT": "Left_foot3", "LHEE": "Left_foot_heel",
    "RTOE": "Right_foot2", "RMT": "Right_foot3", "RHEE": "Right_foot_heel",
    "LTHI": "Upper_body_left_thigh", "C7": "Upper_body_neck",
    "RTHI": "Upper_body_right_thigh",
}
PREFIX = "vicon_markers.WholeBodyExp."
COP_SIGN_FIX = -1.0  # force-plate frame is rotated 180 deg about z vs the marker frame


def adjustment_ratios(session):
    for f in sorted(session.glob("experiment_data_*.tsv")):
        d = pd.read_csv(f, sep="\t", nrows=1,
                        usecols=["height_adjustment_ratio", "weight_adjustment_ratio"])
        return float(d.iloc[0, 0]), float(d.iloc[0, 1])
    raise FileNotFoundError("no experiment_data_*.tsv to read the adjustment ratios from")


def com_series(data, h_ratio, w_ratio):
    xyz = {name: data[[f"{PREFIX}{v}.{a}_m" for a in "xyz"]].to_numpy(float)
           for v, name in MARKER_NAMES.items()}
    return np.array([compute_com({k: v[i] for k, v in xyz.items()}, h_ratio, w_ratio)
                     for i in range(len(data))])


def main():
    session = ROOT / (sys.argv[1] if len(sys.argv) > 1 else "Guillaume_18_dec")
    h_ratio, w_ratio = adjustment_ratios(session)

    recs = []
    for f in sorted(session.glob("sensibility_trial*.tsv")):
        data = pd.read_csv(f, sep="\t")
        if not data["vicon_is_recording"].astype(bool).any():
            print(f"skip {f.name}: no Vicon data ({len(data)} rows)")
            continue
        com = com_series(data, h_ratio, w_ratio)
        t = data["time_s"].to_numpy(float)
        disp = (com[:, :2] - com[t < 1.0, :2].mean(axis=0)) * 100.0
        cop = data[["cop.x_m", "cop.y_m"]].to_numpy(float)
        cop_disp = COP_SIGN_FIX * (cop - cop[t < 1.0].mean(axis=0)) * 100.0
        vib = data["vibration_do"].to_numpy(int) == 1
        recs.append((f.stem, t, disp, cop_disp, vib))
        print(f"{f.name}: {len(data)} rows, {t[-1]:.1f} s, "
              f"vibration {t[vib][0]:.1f}-{t[vib][-1]:.1f} s" if vib.any() else "")

    fig, axes = plt.subplots(2, len(recs), figsize=(6 * len(recs), 6),
                             sharex=True, sharey="row", squeeze=False)
    for j, (name, t, disp, cop_disp, vib) in enumerate(recs):
        for i, lab in enumerate(["x (medio-lateral)", "y (antero-posterior)"]):
            ax = axes[i, j]
            if vib.any():
                ax.axvspan(t[vib][0], t[vib][-1], color="0.85", label="vibration")
            ax.plot(t, cop_disp[:, i], color="tab:orange", lw=0.6, alpha=0.7, label="COP (sign flipped)")
            ax.plot(t, disp[:, i], color="tab:blue", lw=1.3, label="COM")
            ax.axhline(0, color="k", lw=0.5)
            ax.grid(alpha=0.3)
            if j == 0:
                ax.set_ylabel(f"{lab} [cm]")
            if i == 0:
                ax.set_title(name)
            if i == 1:
                ax.set_xlabel("time [s]")
    axes[0, 0].legend(loc="upper left")
    fig.suptitle(f"{session.name} - sensibility recordings: COM and COP displacement "
                 "from their mean over the first second")
    fig.tight_layout()

    out = session / "Sensibility"
    out.mkdir(exist_ok=True)
    fig.savefig(out / "sensibility_com.png", dpi=200, bbox_inches="tight")
    fig.savefig(out / "sensibility_com.svg", bbox_inches="tight")
    print(f"saved {out / 'sensibility_com.png'}")


if __name__ == "__main__":
    main()
