"""
Shared helpers: reading the streamed markers of the experiment TSV, reading
c3d files, gap filling / filtering, TRC and MOT/STO input-output.

All marker arrays are (n_frames, n_markers, 3) in metres, lab (Vicon) frame,
on a uniform Vicon frame-number grid. NaN = marker not visible.
"""

import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.interpolate import CubicSpline
from scipy.signal import butter, filtfilt

import pipeline_config as cfg


# --------------------------------------------------------------------------
# Experiment TSV
# --------------------------------------------------------------------------

def tsv_path(session, file_id):
    return cfg.session_dir(session) / f"experiment_data_{file_id}.tsv"


def read_tsv(session, file_id, usecols=None):
    return pd.read_csv(tsv_path(session, file_id), sep="\t", low_memory=False, usecols=usecols)


def streamed_marker_names(columns):
    pre = f"vicon_markers.{cfg.VICON_SUBJECT}."
    return sorted({c[len(pre):].rsplit(".", 1)[0] for c in columns
                   if c.startswith(pre) and c.endswith(".x_m")})


FRAME_OUTLIER = 15  # frames (0.25 s) away from the timestamp clock = glitch


def clean_frame_numbers(data):
    """Vicon frame number of each TSV row, with glitches removed.

    When Nexus starts/stops a recording the stream briefly reports frame 1 (or
    a few frames out of order). The frame counter otherwise follows the PC
    clock: frame - 60 * marker_timestamp is constant up to slow drift. Rows
    further than FRAME_OUTLIER frames from its rolling median are glitches.
    Returns (frame numbers with glitches = NaN, frame numbers predicted from
    the clock for every row)."""
    fn = pd.to_numeric(data["vicon_markers.frame_number"], errors="coerce").to_numpy(float)
    ts = pd.to_numeric(data["marker_timestamp"], errors="coerce").to_numpy(float)
    resid = pd.Series(fn - cfg.VICON_RATE * ts)
    ref = resid.rolling(601, center=True, min_periods=1).median().to_numpy()
    pred = ref + cfg.VICON_RATE * ts
    clean = np.where(np.abs(fn - pred) <= FRAME_OUTLIER, fn, np.nan)
    return clean, pred


def markers_from_tsv(data):
    """Streamed markers of one experiment file on a uniform frame grid.
    Returns frames (Vicon frame numbers), vicon labels, array (n, m, 3)."""
    pre = f"vicon_markers.{cfg.VICON_SUBJECT}."
    names = [n for n in streamed_marker_names(data.columns) if n in cfg.MARKER_MAP]
    fn, _ = clean_frame_numbers(data)
    ok = np.isfinite(fn)
    fn = fn[ok].astype(np.int64)
    # the stream can repeat a frame (two TSV rows) or skip one: keep the last
    # row of each frame and leave skipped frames empty (filled later)
    order = np.argsort(fn, kind="stable")
    fn_sorted = fn[order]
    last = np.r_[fn_sorted[1:] != fn_sorted[:-1], True]
    rows = np.flatnonzero(ok)[order][last]
    uframes = fn_sorted[last]
    frames = np.arange(uframes[0], uframes[-1] + 1)
    pos = uframes - frames[0]

    xyz = np.full((len(frames), len(names), 3), np.nan)
    for j, n in enumerate(names):
        occ = data[f"{pre}{n}.occluded"].astype(str).str.lower().eq("true").to_numpy()
        for k, ax in enumerate("xyz"):
            v = pd.to_numeric(data[f"{pre}{n}.{ax}_m"], errors="coerce").to_numpy(float)
            v[occ] = np.nan
            xyz[pos, j, k] = v[rows]
    return frames, names, xyz


# --------------------------------------------------------------------------
# c3d (read with OpenSim, no ezc3d needed)
# --------------------------------------------------------------------------

def markers_from_c3d(path):
    """Labelled markers of a c3d file. Returns c3d frame index (0..n-1),
    vicon labels, array (n, m, 3) in metres. Unlabelled (*12) markers dropped."""
    import opensim as osim
    adapter = osim.C3DFileAdapter()
    adapter.setLocationForForceExpression(osim.C3DFileAdapter.ForceLocation_CenterOfPressure)
    mk = adapter.getMarkersTable(adapter.read(str(path)))
    labels = list(mk.getColumnLabels())
    units = mk.getTableMetaDataAsString("Units") if mk.hasTableMetaDataKey("Units") else "mm"
    scale = 0.001 if units.strip().lower() == "mm" else 1.0
    n = mk.getNumRows()
    table = mk.flatten()     # keep references: SWIG temporaries are freed
    matrix = table.getMatrix()  # before to_numpy() reads them (segfault)
    flat = np.array(matrix.to_numpy()).reshape(n, len(labels), 3)  # x,y,z per marker
    keep = [i for i, l in enumerate(labels) if l in cfg.MARKER_MAP]
    xyz = flat[:, keep, :] * scale
    xyz[np.abs(xyz).sum(axis=2) == 0] = np.nan  # Vicon writes 0,0,0 for gaps
    return np.arange(n), [labels[i] for i in keep], xyz


def c3d_has_markers(path):
    """Cheap check (header only) of whether a c3d has labelled markers."""
    import struct
    with open(path, "rb") as f:
        head = f.read(512)
    n_points = struct.unpack("<H", head[2:4])[0]
    return n_points > 0


def match_c3d_to_stream(c3d_xyz, c3d_names, frames, names, xyz):
    """Find the offset such that  stream frame number = c3d frame index + offset.
    Coarse lag by cross-correlation of the mean vertical marker position, then
    refined on the 3D distance of all common markers.
    Returns offset, mean distance (m), number of overlapping frames."""
    common = [n for n in names if n in c3d_names]
    if not common:
        return None, np.inf, 0
    ia = [c3d_names.index(n) for n in common]
    ib = [names.index(n) for n in common]
    with warnings.catch_warnings():  # frames with no visible marker
        warnings.simplefilter("ignore", RuntimeWarning)
        a = np.nanmean(c3d_xyz[:, ia, 2], axis=1)
        b = np.nanmean(xyz[:, ib, 2], axis=1)
    a = np.nan_to_num(a - np.nanmean(a))
    b = np.nan_to_num(b - np.nanmean(b))
    nfft = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    corr = np.fft.irfft(np.fft.rfft(a, nfft) * np.conj(np.fft.rfft(b, nfft)), nfft)
    lags = np.r_[np.arange(0, len(a)), np.arange(-len(b) + 1, 0)]
    corr = np.r_[corr[:len(a)], corr[nfft - len(b) + 1:]]
    # lag L: c3d index i  <->  stream index i - L
    best = None
    for L in lags[np.argsort(corr)[::-1][:5]]:
        for d in range(-3, 4):
            lag = L + d
            i0, i1 = max(0, lag), min(len(a), len(b) + lag)
            if i1 - i0 < 60:
                continue
            diff = c3d_xyz[i0:i1][:, ia] - xyz[i0 - lag:i1 - lag][:, ib]
            err = np.nanmean(np.linalg.norm(diff, axis=2))
            if best is None or err < best[1]:
                best = (lag, err, i1 - i0)
    if best is None:
        return None, np.inf, 0
    lag, err, n = best
    # stream frame number of c3d index i = frames[i - lag] = frames[0] + i - lag
    return int(frames[0] - lag), float(err), int(n)


# --------------------------------------------------------------------------
# Gap filling and filtering
# --------------------------------------------------------------------------

def _runs(mask):
    """(start, stop) of the True runs of a boolean array."""
    d = np.diff(np.r_[0, mask.astype(int), 0])
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


def fill_gaps(xyz, max_gap_frames):
    """Cubic-spline fill of gaps shorter than max_gap_frames (per marker),
    only between two valid samples. Returns filled copy, number of filled samples."""
    out = xyz.copy()
    n_filled = 0
    t = np.arange(xyz.shape[0])
    for j in range(xyz.shape[1]):
        valid = np.isfinite(xyz[:, j, 0])
        if valid.sum() < 4:
            continue
        gaps = [(s, e) for s, e in _runs(~valid) if s > 0 and e < len(valid) and e - s <= max_gap_frames]
        if not gaps:
            continue
        cs = CubicSpline(t[valid], xyz[valid, j], axis=0)
        for s, e in gaps:
            out[s:e, j] = cs(t[s:e])
            n_filled += e - s
    return out, n_filled


def lowpass_markers(xyz, fs, fc, order=4):
    """Zero-lag Butterworth on each contiguous valid run of each marker."""
    if not fc:
        return xyz
    b, a = butter(order // 2, fc / (fs / 2.0))  # filtfilt doubles the order
    out = xyz.copy()
    padlen = 3 * max(len(a), len(b))
    for j in range(xyz.shape[1]):
        valid = np.isfinite(xyz[:, j, 0])
        for s, e in _runs(valid):
            if e - s > padlen:
                out[s:e, j] = filtfilt(b, a, xyz[s:e, j], axis=0)
    return out


def lowpass_1d(x, fs, fc, order=4):
    b, a = butter(order // 2, fc / (fs / 2.0))
    out = np.array(x, float)
    for s, e in _runs(np.isfinite(out)):
        if e - s > 3 * max(len(a), len(b)):
            out[s:e] = filtfilt(b, a, out[s:e])
    return out


# --------------------------------------------------------------------------
# TRC / MOT / STO
# --------------------------------------------------------------------------

def to_opensim_frame(xyz):
    return xyz[..., list(cfg.VICON_TO_OSIM_AXES)]


def write_trc(path, frames, time, names, xyz_osim, rate):
    """xyz_osim: (n, m, 3) metres, OpenSim frame. NaN written as empty fields
    (OpenSim treats them as missing markers)."""
    path = Path(path)
    n, m, _ = xyz_osim.shape
    with open(path, "w") as f:
        f.write(f"PathFileType\t4\t(X/Y/Z)\t{path.name}\n")
        f.write("DataRate\tCameraRate\tNumFrames\tNumMarkers\tUnits\tOrigDataRate\t"
                "OrigDataStartFrame\tOrigNumFrames\n")
        f.write(f"{rate:g}\t{rate:g}\t{n}\t{m}\tm\t{rate:g}\t{int(frames[0])}\t{n}\n")
        f.write("Frame#\tTime\t" + "\t\t\t".join(names) + "\t\t\n")
        f.write("\t\t" + "\t".join(f"X{i+1}\tY{i+1}\tZ{i+1}" for i in range(m)) + "\n")
        f.write("\n")
        for i in range(n):
            vals = ["" if not np.isfinite(v) else f"{v:.6f}" for v in xyz_osim[i].ravel()]
            f.write(f"{int(frames[i])}\t{time[i]:.6f}\t" + "\t".join(vals) + "\n")


def read_trc(path):
    """Returns frames, time, marker names, xyz (n, m, 3) as written by write_trc."""
    lines = Path(path).read_text().splitlines()
    hdr = next(i for i, l in enumerate(lines) if l.startswith("Frame#"))
    names = [x for x in lines[hdr].split("\t")[2:] if x.strip()]
    rows = [l.split("\t") for l in lines[hdr + 2:] if l.strip()]
    frames = np.array([int(float(r[0])) for r in rows])
    time = np.array([float(r[1]) for r in rows])
    vals = np.array([[float(v) if v.strip() else np.nan for v in (r[2:] + [""] * (3 * len(names)))[:3 * len(names)]]
                     for r in rows])
    return frames, time, names, vals.reshape(len(rows), len(names), 3)


def read_sto(path):
    """OpenSim .mot/.sto (text) -> DataFrame with a 'time' column."""
    lines = Path(path).read_text().splitlines()
    end = next(i for i, l in enumerate(lines) if l.strip().lower() == "endheader")
    return pd.read_csv(path, sep=r"\s+", skiprows=end + 1, engine="python")


def sto_in_degrees(path):
    for line in Path(path).read_text().splitlines():
        if line.strip().lower() == "endheader":
            return False
        if line.lower().startswith("indegrees"):
            return line.split("=")[1].strip().lower() == "yes"
    return False


def osim_name(vicon_label):
    return cfg.MARKER_MAP[vicon_label]


def marker_preset(model_names):
    return "full" if cfg.FULL_SET_REQUIRED <= set(model_names) else "reduced"


def quiet_opensim():
    import opensim as osim
    osim.Logger.setLevelString("error")  # missing .vtp meshes only matter for display
    try:
        osim.ModelVisualizer.addDirToGeometrySearchPaths(str(cfg.GEOMETRY_DIR))
    except Exception:
        pass
    return osim


class cwd:
    """Context manager: run OpenSim tools from the output folder."""
    def __init__(self, path):
        self.path = Path(path)

    def __enter__(self):
        import os
        self.old = os.getcwd()
        os.chdir(self.path)

    def __exit__(self, *exc):
        import os
        os.chdir(self.old)
