#!/usr/bin/env python3
"""
Step 4 - Put the IK joint angles back on the experiment timeline.

Usage:
    python step4_merge_ik.py <session> [--files 00 01]

Every TSV row carries the Vicon frame number of its marker sample
(vicon_markers.frame_number); the TRC/IK time is (frame - first frame) / 60,
so each row gets the angles of its own Vicon frame (linear interpolation if
IK ran on every n-th frame). Frames whose IK marker RMS error exceeds
MAX_MARKER_RMS_M, or that are further than 2 IK samples from any IK frame,
are set to NaN.

Outputs (<session>/OpenSim/):
    ik_XX_on_tsv.csv     one row per TSV row (same order): tsv_row,
                         frame_number, ik.<coordinate> (deg, m for pelvis_t*),
                         ik.marker_rms_mm, ik.marker_max_mm
    ik_XX_overview.png   main angles and marker error over the whole file
"""

import argparse
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import osim_utils as U
import pipeline_config as cfg

SKIP = ("arm_", "elbow_", "pro_sup", "wrist_", "mtp_", "_beta")


def merge_file(session, file_id):
    odir = cfg.out_dir(session)
    info = json.load(open(odir / f"markers_{file_id}_info.json"))
    mot = odir / f"ik_{file_id}.mot"
    if not mot.exists():
        raise FileNotFoundError(f"{mot} not found: run step 3 first")
    ik = U.read_sto(mot)
    if not U.sto_in_degrees(mot):
        rot = [c for c in ik.columns if c != "time" and not c.startswith("pelvis_t")]
        ik[rot] = np.rad2deg(ik[rot])
    coords = [c for c in ik.columns if c != "time" and not any(s in c for s in SKIP)]
    err_file = odir / f"ik_{file_id}_marker_errors.sto"
    err = U.read_sto(err_file) if err_file.exists() else None

    t_ik = ik["time"].to_numpy()
    if cfg.ANGLE_LOWPASS_HZ:
        fs = 1.0 / np.median(np.diff(t_ik))
        for c in coords:
            ik[c] = U.lowpass_1d(ik[c].to_numpy(), fs, cfg.ANGLE_LOWPASS_HZ)

    data = U.read_tsv(session, file_id, usecols=["vicon_markers.frame_number", "marker_timestamp"])
    fn, pred = U.clean_frame_numbers(data)
    fn = np.where(np.isfinite(fn), fn, np.round(pred))  # glitch rows: frame from the clock
    t_row = (fn - info["first_frame"]) / cfg.VICON_RATE

    # rows too far from an IK sample (dropped frames, outside the IK range)
    dt_ik = np.median(np.diff(t_ik))
    idx = np.clip(np.searchsorted(t_ik, t_row), 1, len(t_ik) - 1)
    near = np.minimum(np.abs(t_row - t_ik[idx - 1]), np.abs(t_row - t_ik[idx]))
    ok = np.isfinite(t_row) & (near <= 2 * dt_ik + 1e-6)

    out = pd.DataFrame({"tsv_row": np.arange(len(data)), "frame_number": fn})
    if err is not None:
        rms = np.interp(t_row, err["time"], err["marker_error_RMS"])
        mx = np.interp(t_row, err["time"], err["marker_error_max"])
        ok &= rms <= cfg.MAX_MARKER_RMS_M
        out["ik.marker_rms_mm"] = np.where(np.isfinite(t_row), 1000 * rms, np.nan)
        out["ik.marker_max_mm"] = np.where(np.isfinite(t_row), 1000 * mx, np.nan)
    for c in coords:
        out[f"ik.{c}"] = np.where(ok, np.interp(t_row, t_ik, ik[c].to_numpy()), np.nan)
    out.to_csv(odir / f"ik_{file_id}_on_tsv.csv", index=False)
    print(f"{file_id}: {ok.sum()}/{len(ok)} TSV rows with joint angles "
          f"({(~ok).sum()} rows NaN: outside IK range, dropped frame or RMS > "
          f"{1000 * cfg.MAX_MARKER_RMS_M:g} mm) -> ik_{file_id}_on_tsv.csv")
    overview(odir, file_id, ik, err)


def overview(odir, file_id, ik, err):
    groups = [("Hip flexion", ["hip_flexion_r", "hip_flexion_l"]),
              ("Hip adduction", ["hip_adduction_r", "hip_adduction_l"]),
              ("Knee flexion", ["knee_angle_r", "knee_angle_l"]),
              ("Ankle dorsiflexion", ["ankle_angle_r", "ankle_angle_l"]),
              ("Pelvis", ["pelvis_tilt", "pelvis_list", "pelvis_rotation"]),
              ("Lumbar", ["lumbar_extension", "lumbar_bending", "lumbar_rotation"])]
    n = len(groups) + (err is not None)
    fig, axes = plt.subplots(n, 1, figsize=(14, 2.0 * n), sharex=True)
    for ax, (title, cols) in zip(axes, groups):
        for c in cols:
            if c in ik:
                ax.plot(ik["time"], ik[c], lw=0.5, label=c)
        ax.set_ylabel(f"{title}\n(deg)")
        ax.legend(loc="upper right", fontsize=7, ncol=3)
        ax.grid(alpha=0.3)
    if err is not None:
        ax = axes[-1]
        ax.plot(err["time"], 1000 * err["marker_error_RMS"], lw=0.5, label="RMS")
        ax.plot(err["time"], 1000 * err["marker_error_max"], lw=0.5, label="max")
        ax.axhline(1000 * cfg.MAX_MARKER_RMS_M, color="r", ls="--", lw=0.8, label="RMS limit")
        ax.set_ylabel("Marker error\n(mm)")
        ax.legend(loc="upper right", fontsize=7, ncol=3)
        ax.grid(alpha=0.3)
    axes[-1].set_xlabel("Time from first Vicon frame of the file (s)")
    fig.suptitle(f"{odir.parent.name} - file {file_id} - inverse kinematics")
    fig.tight_layout()
    fig.savefig(odir / f"ik_{file_id}_overview.png", dpi=130)
    plt.close(fig)


def main(session, files=None):
    for f in files or cfg.session_cfg(session)["data_files"]:
        merge_file(session, f)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session")
    ap.add_argument("--files", nargs="+")
    a = ap.parse_args()
    main(a.session, a.files)
