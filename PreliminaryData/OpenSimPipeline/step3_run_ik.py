#!/usr/bin/env python3
"""
Step 3 - Inverse kinematics (OpenSim InverseKinematicsTool) on every TRC.

Usage:
    python step3_run_ik.py <session> [--files 00 01] [--step N] [--t0 T0 --t1 T1]

Uses the scaled model of step 2 and the IK marker weights of
pipeline_config.IK_WEIGHTS. --step N runs IK on every N-th frame (faster;
the angles are interpolated back onto the experiment timeline in step 4).
--t0/--t1 restrict the time range (handy to test a setup on 30 s).

Outputs (<session>/OpenSim/):
    ik_setup_XX.xml
    ik_XX.mot                          joint angles (deg) / pelvis translations (m)
    ik_XX_marker_errors.sto            total squared error, RMS and max per frame
    ik_XX_summary.json                 RMS/max marker error statistics
"""

import argparse
import json
import time as _time

import numpy as np

import osim_utils as U
import pipeline_config as cfg


def decimated_trc(src, step):
    """TRC with every step-th frame (written next to the source)."""
    frames, time, names, xyz = U.read_trc(src)
    dst = src.with_name(f"{src.stem}_every{step}.trc")
    U.write_trc(dst, frames[::step], time[::step], names, xyz[::step], cfg.VICON_RATE / step)
    return dst


def run_file(osim, session, file_id, step, t0=None, t1=None):
    odir = cfg.out_dir(session)
    model = odir / f"{session}_scaled.osim"
    trc = odir / f"markers_{file_id}.trc"
    if not model.exists():
        raise FileNotFoundError(f"{model} not found: run step 2 first")
    if not trc.exists():
        raise FileNotFoundError(f"{trc} not found: run step 1 first")
    if step > 1:
        trc = decimated_trc(trc, step)
    _, time, names, _ = U.read_trc(trc)
    t0 = time[0] if t0 is None else max(t0, time[0])
    t1 = time[-1] if t1 is None else min(t1, time[-1])

    ik = osim.InverseKinematicsTool()
    ik.setName(f"ik_{file_id}")
    ik.set_model_file(model.name)
    ik.setMarkerDataFileName(trc.name)
    ik.setStartTime(float(t0))
    ik.setEndTime(float(t1))
    ik.setOutputMotionFileName(f"ik_{file_id}.mot")
    ik.set_accuracy(cfg.IK_ACCURACY)
    ik.set_report_errors(True)
    ik.set_report_marker_locations(False)
    ik.setResultsDir(".")
    tasks = ik.getIKTaskSet()
    for n in names:
        t = osim.IKMarkerTask()
        t.setName(n)
        t.setApply(True)
        t.setWeight(float(cfg.IK_WEIGHTS.get(n, cfg.DEFAULT_IK_WEIGHT)))
        tasks.cloneAndAppend(t)
    setup = odir / f"ik_setup_{file_id}.xml"
    ik.printToXML(str(setup))

    n_frames = int(((time >= t0) & (time <= t1)).sum())
    print(f"{file_id}: IK on {n_frames} frames ({t1 - t0:.0f} s) ...", flush=True)
    tic = _time.time()
    with U.cwd(odir):
        ok = osim.InverseKinematicsTool(setup.name).run()
    if not ok:
        raise RuntimeError(f"IK failed for {file_id}")
    dt = _time.time() - tic

    err_file = odir / f"ik_{file_id}_ik_marker_errors.sto"
    summary = dict(file=file_id, n_frames=n_frames, step=step, t0=float(t0), t1=float(t1),
                   runtime_s=round(dt, 1), markers=names)
    if err_file.exists():
        err_file = err_file.rename(odir / f"ik_{file_id}_marker_errors.sto")
        e = U.read_sto(err_file)
        summary.update(rms_mm_median=round(1000 * e["marker_error_RMS"].median(), 2),
                       rms_mm_p95=round(1000 * e["marker_error_RMS"].quantile(0.95), 2),
                       max_mm_median=round(1000 * e["marker_error_max"].median(), 2),
                       max_mm_p95=round(1000 * e["marker_error_max"].quantile(0.95), 2),
                       frames_rms_above_limit=int((e["marker_error_RMS"] > cfg.MAX_MARKER_RMS_M).sum()))
    json.dump(summary, open(odir / f"ik_{file_id}_summary.json", "w"), indent=2)
    print(f"{file_id}: done in {dt / 60:.1f} min - marker RMS median {summary.get('rms_mm_median')} mm, "
          f"95th pct {summary.get('rms_mm_p95')} mm; max error median {summary.get('max_mm_median')} mm "
          f"-> ik_{file_id}.mot")


def main(session, files=None, step=cfg.IK_STEP, t0=None, t1=None):
    osim = U.quiet_opensim()
    for f in files or cfg.session_cfg(session)["data_files"]:
        run_file(osim, session, f, step, t0, t1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session")
    ap.add_argument("--files", nargs="+")
    ap.add_argument("--step", type=int, default=cfg.IK_STEP)
    ap.add_argument("--t0", type=float)
    ap.add_argument("--t1", type=float)
    a = ap.parse_args()
    main(a.session, a.files, a.step, a.t0, a.t1)
