#!/usr/bin/env python3
"""
Step 1 - Marker export: Vicon markers -> OpenSim TRC files (+ static trial).

Usage:
    python step1_export_markers.py <session> [--source tsv|c3d] [--static FILE T0 T1]

Sources
    tsv (default) : the markers streamed by Vicon into experiment_data_XX.tsv
                    (labelled in real time, same values as the c3d before any
                    Nexus post-processing). Available for every session.
    c3d           : a labelled / gap-filled c3d exported from Nexus. Each c3d
                    is aligned to the TSV with the Vicon frame number (exact,
                    the offset is found by comparing the markers), so the
                    joint angles can be put back on the experiment timeline.
                    Data files without a labelled c3d fall back to the TSV.

Processing: rename to model markers, Vicon -> OpenSim axes, cubic gap
filling (<= GAP_FILL_MAX_S), 6 Hz low-pass, frames with too few markers
dropped. Time 0 = first Vicon frame of the TSV, for both sources.

Static trial: the most still STATIC_WINDOW_S window with all markers visible
in the first STATIC_SEARCH_S of the first data file (or the window given in
pipeline_config.SESSIONS / --static). Check static_window.png.

Outputs (<session>/OpenSim/):
    markers_XX.trc             one per data file
    static.trc                 static pose for scaling
    markers_XX_info.json       source, frame range, gaps, c3d offset
    static_window.png          marker speed and chosen static window
"""

import argparse
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

import osim_utils as U
import pipeline_config as cfg


def prepare(frames, names, xyz):
    """Gap fill + filter + drop sparse frames. Returns dict for TRC writing."""
    max_gap = int(round(cfg.GAP_FILL_MAX_S * cfg.VICON_RATE))
    n_missing = int(np.isnan(xyz[..., 0]).sum())
    xyz, n_filled = U.fill_gaps(xyz, max_gap)
    xyz = U.lowpass_markers(xyz, cfg.VICON_RATE, cfg.MARKER_LOWPASS_HZ)
    n_vis = np.isfinite(xyz[..., 0]).sum(axis=1)
    keep = n_vis >= min(cfg.MIN_MARKERS_PER_FRAME, len(names))
    gaps_left = {cfg.MARKER_MAP[n]: round(100 * float(np.isnan(xyz[keep, j, 0]).mean()), 2)
                 for j, n in enumerate(names)}
    return dict(frames=frames[keep], names=names, xyz=xyz[keep],
                info=dict(n_frames=int(len(frames)), n_frames_dropped=int((~keep).sum()),
                          n_missing_samples=n_missing, n_filled_samples=int(n_filled),
                          missing_after_fill_pct={k: v for k, v in gaps_left.items() if v > 0}))


def find_c3d(session, file_id, frames, names, xyz):
    """c3d path aligned to this data file, or None."""
    sdir = cfg.session_dir(session)
    given = cfg.session_cfg(session)["c3d"].get(file_id)
    candidates = [sdir / given] if given else sorted(sdir.glob("Vicon*/**/*.c3d"))
    best = None
    for p in candidates:
        if not U.c3d_has_markers(p):
            continue
        _, cn, cxyz = U.markers_from_c3d(p)
        off, err, n = U.match_c3d_to_stream(cxyz, cn, frames, names, xyz)
        print(f"   {p.name}: offset {off}, mean marker distance {1000 * err:.2f} mm over {n} frames")
        if off is not None and err < 0.005 and n > 0.5 * len(frames) and (best is None or n > best[3]):
            best = (p, off, err, n, cn, cxyz)
    return best


def export_file(session, file_id, source):
    data = U.read_tsv(session, file_id)
    frames, names, xyz = U.markers_from_tsv(data)
    fn0 = frames[0]
    info = dict(session=session, file=file_id, source="tsv", first_frame=int(fn0))

    if source == "c3d":
        print(f"{file_id}: looking for a labelled c3d matching the stream...")
        m = find_c3d(session, file_id, frames, names, xyz)
        if m is None:
            print(f"{file_id}: no matching labelled c3d -> using the streamed markers")
        else:
            p, off, err, n, cn, cxyz = m
            c3d_frames = np.arange(len(cxyz)) + off
            inside = (c3d_frames >= frames[0]) & (c3d_frames <= frames[-1])
            frames, names, xyz = c3d_frames[inside], cn, cxyz[inside]
            info.update(source="c3d", c3d=str(p.relative_to(cfg.session_dir(session))),
                        c3d_offset=off, c3d_match_error_mm=round(1000 * err, 3))

    prep = prepare(frames, names, xyz)
    info.update(prep["info"])
    time = (prep["frames"] - fn0) / cfg.VICON_RATE
    model_names = [U.osim_name(n) for n in prep["names"]]
    info["markers"] = model_names
    info["marker_preset"] = U.marker_preset(model_names)
    odir = cfg.out_dir(session)
    trc = odir / f"markers_{file_id}.trc"
    U.write_trc(trc, prep["frames"], time, model_names, U.to_opensim_frame(prep["xyz"]), cfg.VICON_RATE)
    (odir / f"markers_{file_id}_info.json").write_text(json.dumps(info, indent=2))
    print(f"{file_id}: {info['source']}, {len(time)} frames ({time[-1]:.0f} s), "
          f"{len(model_names)} markers ({info['marker_preset']} set), "
          f"{info['n_filled_samples']} samples gap-filled, {info['n_frames_dropped']} frames dropped -> {trc.name}")
    if info["missing_after_fill_pct"]:
        print(f"   still missing (% frames): {info['missing_after_fill_pct']}")
    return trc


def export_static(session, file_id, window=None):
    odir = cfg.out_dir(session)
    frames, time, names, xyz = U.read_trc(odir / f"markers_{file_id}.trc")
    all_vis = np.isfinite(xyz[..., 0]).all(axis=1)
    speed = np.nanmean(np.linalg.norm(np.gradient(xyz, axis=0), axis=2), axis=1) * cfg.VICON_RATE
    n_win = int(cfg.STATIC_WINDOW_S * cfg.VICON_RATE)

    if window is None:
        search = time <= time[0] + cfg.STATIC_SEARCH_S
        best = None
        for s in range(0, int(search.sum()) - n_win):
            if not all_vis[s:s + n_win].all() or time[s + n_win - 1] - time[s] > 1.1 * cfg.STATIC_WINDOW_S:
                continue
            v = speed[s:s + n_win].mean()
            if best is None or v < best[1]:
                best = (s, v)
        if best is None:
            raise RuntimeError("No window with every marker visible: give one with --static FILE T0 T1")
        t0, t1 = time[best[0]], time[best[0] + n_win - 1]
    else:
        t0, t1 = window
    sel = (time >= t0) & (time <= t1)
    U.write_trc(odir / "static.trc", frames[sel], time[sel], names, xyz[sel], cfg.VICON_RATE)

    fig, ax = plt.subplots(figsize=(10, 3.5))
    lim = time <= max(t1 + 10, time[0] + cfg.STATIC_SEARCH_S)
    ax.plot(time[lim], 1000 * speed[lim], lw=0.8)
    ax.axvspan(t0, t1, color="tab:green", alpha=0.3, label=f"static {t0:.2f}-{t1:.2f} s")
    ax.set_xlabel("Time (s)"); ax.set_ylabel("Mean marker speed (mm/s)")
    ax.set_title(f"{session} - file {file_id} - static window for scaling"); ax.legend()
    fig.tight_layout(); fig.savefig(odir / "static_window.png", dpi=150); plt.close(fig)
    json.dump(dict(file=file_id, t0=float(t0), t1=float(t1), mean_speed_mm_s=float(1000 * speed[sel].mean())),
              open(odir / "static_info.json", "w"), indent=2)
    print(f"static: file {file_id}, {t0:.2f}-{t1:.2f} s, mean marker speed "
          f"{1000 * speed[sel].mean():.1f} mm/s -> static.trc")


def main(session, source="tsv", static=None, files=None):
    scfg = cfg.session_cfg(session)
    files = files or scfg["data_files"]
    for f in files:
        export_file(session, f, source)
    if static is None and scfg["static"] is not None:
        static = scfg["static"]
    if static is None:
        export_static(session, scfg["data_files"][0])
    else:
        export_static(session, static[0], (float(static[1]), float(static[2])))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session")
    ap.add_argument("--source", choices=["tsv", "c3d"], default="tsv")
    ap.add_argument("--static", nargs=3, metavar=("FILE", "T0", "T1"))
    ap.add_argument("--files", nargs="+", help="data file ids (default: all of the session)")
    a = ap.parse_args()
    main(a.session, a.source, a.static, a.files)
