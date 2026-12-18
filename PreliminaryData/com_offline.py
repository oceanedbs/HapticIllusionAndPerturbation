#!/usr/bin/env python3
"""
Offline recomputation of the COM from the Vicon markers of a data file.

Why: when one of the markers used by the online COM model is occluded, the
Vicon stream gives (0, 0, 0) for it and the online model uses that value as
is. The logged com.* / com_approx.* are then wrong (steps of 2-3 cm for LTHI).

What it does, per data file:
  1. The model markers (LHEE, RHEE, LTHI, RTHI, C7, see vicon.MARKER_NAMES)
     are set to NaN on occluded frames.
  2. Gaps <= SHORT_GAP_S are filled by cubic interpolation in time.
  3. Longer gaps are rebuilt as a rigid body: the marker's position in the
     local frame of a cluster of 3-4 visible markers is averaged over the
     frames where everything is visible, then mapped back on the gap frames
     (least-squares rigid fit, SVD). The cluster is chosen per marker and per
     file by cross-validation on visible frames (lowest median error).
  4. com_approx is recomputed with the online compute_com() (same height and
     weight ratios), and com = com_approx + the offset logged online
     (com - com_approx, which does not depend on the markers).

The logged values are kept in com_online.* / com_approx_online.*, and the
column com_recomputed_marker_fill flags the frames where a marker was filled.
"""

import itertools
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "CodeExpe" / "NewWholeBodyExp"))
from com_computation import NOMINAL_HEIGHT, NOMINAL_WEIGHT, compute_com  # noqa: E402

PREFIX = "vicon_markers.WholeBodyExp."
# Vicon name -> name used by compute_com (copy of vicon.MARKER_NAMES, whose
# module needs the Vicon SDK to import)
MODEL_MARKERS = {
    "LHEE": "Left_foot_heel",
    "RHEE": "Right_foot_heel",
    "LTHI": "Upper_body_left_thigh",
    "RTHI": "Upper_body_right_thigh",
    "C7": "Upper_body_neck",
}
SHORT_GAP_S = 0.25
# candidate markers for the rigid clusters
CLUSTER_POOL = ["LASI", "RASI", "LPSI", "RPSI", "LKNE", "RKNE", "LTIB", "RTIB",
                "LTHI", "RTHI", "T10", "C7", "CLAV", "LSHO", "RSHO"]
MAX_CALIB_FRAMES = 3000


def marker_xyz(data, m):
    """(n, 3) positions with NaN on occluded frames."""
    xyz = data[[f"{PREFIX}{m}.{c}_m" for c in "xyz"]].to_numpy(float).copy()
    occ = data[f"{PREFIX}{m}.occluded"].astype(bool).to_numpy()
    xyz[occ | ~np.isfinite(xyz).all(1) | (np.abs(xyz).sum(1) == 0)] = np.nan
    return xyz


def gaps(mask):
    """(start, end) index pairs of runs of True (end exclusive)."""
    e = np.flatnonzero(np.diff(np.r_[0, mask.astype(int), 0]))
    return list(zip(e[::2], e[1::2]))


def rigid_fit(src, dst):
    """Batched R, t minimising |R src + t - dst|. src: (k, 3), dst: (n, k, 3)
    -> R (n, 3, 3), t (n, 3)."""
    cs, cd = src.mean(0), dst.mean(1)
    h = np.einsum("ki,nkj->nij", src - cs, dst - cd[:, None])
    u, _, vt = np.linalg.svd(h)
    d = np.sign(np.linalg.det(np.einsum("nji,nkj->nik", vt, u)))
    fix = np.ones((len(dst), 3)); fix[:, 2] = d
    r = np.einsum("nji,nj,nkj->nik", vt, fix, u)
    return r, cd - np.einsum("nij,j->ni", r, cs)


def local_coords(cluster, target):
    """Position of target in the frame of the cluster at each frame.
    cluster: (n, k, 3), target: (n, 3). Uses the first frame as reference."""
    ref = cluster[0]
    r, t = rigid_fit(ref, cluster)
    return ref, np.einsum("nji,nj->ni", r, target - t)


def reconstruct(cluster, ref, local):
    r, t = rigid_fit(ref, cluster)
    return np.einsum("nij,j->ni", r, local) + t


def rank_clusters(markers, target, gap_frames, rng, keep=None):
    """Clusters of 3-4 markers ranked by how well they predict the target on
    visible frames (half to calibrate, half to test). Only markers visible on
    at least half of the gap frames are candidates."""
    tgt = markers[target]
    vis_t = np.isfinite(tgt).all(1)
    pool = [m for m in CLUSTER_POOL if m != target and m in markers
            and np.isfinite(markers[m][gap_frames]).all(1).mean() >= 0.5]
    ranked = []
    for k in (3, 4):
        for combo in itertools.combinations(pool, k):
            ok = vis_t & np.all([np.isfinite(markers[m]).all(1) for m in combo], axis=0)
            idx = np.flatnonzero(ok)
            if len(idx) < 200:
                continue
            idx = rng.choice(idx, min(len(idx), 1200), replace=False)
            cal, test = idx[::2], idx[1::2]
            cl = np.stack([markers[m] for m in combo], 1)
            ref, loc = local_coords(cl[cal], tgt[cal])
            pred = reconstruct(cl[test], ref, np.median(loc, 0))
            err = np.median(np.linalg.norm(pred - tgt[test], axis=1)) * 1000
            ranked.append((err, combo))
    return sorted(ranked)[:keep]


def fill_marker(markers, m, t, rng, log):
    xyz = markers[m]
    miss = ~np.isfinite(xyz).all(1)
    if not miss.any():
        return miss
    todo = np.zeros(len(xyz), bool)  # frames in long gaps
    for s, e in gaps(miss):
        dur = t[min(e, len(t) - 1)] - t[max(s - 1, 0)]
        if dur > SHORT_GAP_S or s == 0 or e == len(t):
            todo[s:e] = True
    if todo.any():
        # best cluster first; each frame is rebuilt by the best cluster visible on it
        for err, combo in rank_clusters(markers, m, np.flatnonzero(todo), rng):
            vis = np.all([np.isfinite(markers[c]).all(1) for c in combo], axis=0)
            frames = np.flatnonzero(todo & vis)
            if not len(frames):
                continue
            cl = np.stack([markers[c] for c in combo], 1)
            ok = np.flatnonzero(~miss & vis)
            cal = ok if len(ok) <= MAX_CALIB_FRAMES else rng.choice(ok, MAX_CALIB_FRAMES, replace=False)
            ref, loc = local_coords(cl[cal], xyz[cal])
            xyz[frames] = reconstruct(cl[frames], ref, np.median(loc, 0))
            todo[frames] = False
            log.append(f"{m}: {len(frames)} frames rebuilt from {'+'.join(combo)} "
                       f"(cross-validated median error {err:.1f} mm)")
            if not todo.any():
                break
    short = ~np.isfinite(xyz).all(1)
    if short.any():
        for j in range(3):
            xyz[:, j] = pd.Series(xyz[:, j]).interpolate("cubic", limit_direction="both").to_numpy()
        log.append(f"{m}: {int(short.sum())} frames interpolated "
                   f"(short gaps, or no visible cluster)")
    return miss


def recompute_com(data, config_file, seed=0):
    """Replace com.* and com_approx.* in data by the offline values.
    Returns a list of log lines."""
    part = json.load(open(config_file))["participant"]
    h_ratio = part["height"] / NOMINAL_HEIGHT
    w_ratio = part["weight"] / NOMINAL_WEIGHT
    rng = np.random.default_rng(seed)
    t = data["marker_timestamp"].to_numpy(float)
    names = {c.split(".")[-2] for c in data.columns if c.startswith(PREFIX) and c.endswith(".occluded")}
    markers = {m: marker_xyz(data, m) for m in names}
    log, filled = [], np.zeros(len(data), bool)
    for m in MODEL_MARKERS:
        filled |= fill_marker(markers, m, t, rng, log)

    com_approx = np.array([
        compute_com({MODEL_MARKERS[m]: markers[m][i] for m in MODEL_MARKERS}, h_ratio, w_ratio)
        for i in range(len(data))])
    old_approx = data[[f"com_approx.{j}" for j in range(3)]].to_numpy(float)
    old_com = data[[f"com.{j}" for j in range(3)]].to_numpy(float)
    offset = old_com - old_approx  # online calibration offset

    clean = ~filled & np.isfinite(old_approx).all(1)
    if clean.any():
        dev = np.abs(com_approx[clean] - old_approx[clean]).max() * 1000
        log.append(f"check on {int(clean.sum())} clean frames: max |offline - online| = {dev:.3f} mm")
    if filled.any():
        d = np.linalg.norm((com_approx - old_approx)[filled][:, :2], axis=1) * 100
        log.append(f"{int(filled.sum())} frames corrected: horizontal COM change median "
                   f"{np.nanmedian(d):.2f} cm, max {np.nanmax(d):.2f} cm")

    for j in range(3):
        data[f"com_online.{j}"] = old_com[:, j]
        data[f"com_approx_online.{j}"] = old_approx[:, j]
        data[f"com_approx.{j}"] = com_approx[:, j]
        data[f"com.{j}"] = com_approx[:, j] + offset[:, j]
    data["com_recomputed_marker_fill"] = filled
    return log
