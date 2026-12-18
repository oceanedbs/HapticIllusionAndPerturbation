#!/usr/bin/env python3
"""
Run the OpenSim joint pipeline on one or several sessions.

Usage:
    python run_pipeline.py Alexis_17_dec                    # steps 1-5
    python run_pipeline.py Alexis_17_dec Armand_17_dec --steps 3 4 5
    python run_pipeline.py --all --source c3d               # every session, then step 6
    python run_pipeline.py --all --steps 6                  # group figures only

Steps
    1  export markers (TSV stream or c3d) -> TRC + static trial
    2  scale the generic model
    3  inverse kinematics (long: ~10-20 min per session at 30 Hz)
    4  put the angles back on the experiment timeline
    5  per-session joint analysis (trials from segment_trials.py)
    6  group analysis across participants (run once, after the sessions)
"""

import argparse

import pipeline_config as cfg
import step1_export_markers as s1
import step2_scale_model as s2
import step3_run_ik as s3
import step4_merge_ik as s4
import step5_analyze_joints as s5
import step6_group_joints as s6


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sessions", nargs="*")
    ap.add_argument("--all", action="store_true", help="every session of pipeline_config.SESSIONS")
    ap.add_argument("--steps", nargs="+", type=int, default=None,
                    help="steps to run (default: 1-5, plus 6 with --all)")
    ap.add_argument("--source", choices=["tsv", "c3d"], default="tsv", help="marker source of step 1")
    ap.add_argument("--ik-step", type=int, default=cfg.IK_STEP, help="IK on every n-th frame")
    a = ap.parse_args()

    sessions = list(cfg.SESSIONS) if a.all else a.sessions
    if not sessions and not (a.steps == [6]):
        ap.error("give session names or --all")
    steps = a.steps or ([1, 2, 3, 4, 5, 6] if a.all else [1, 2, 3, 4, 5])

    for s in sessions:
        print(f"\n===== {s} =====")
        if 1 in steps:
            print("--- step 1: export markers")
            s1.main(s, a.source)
        if 2 in steps:
            print("--- step 2: scale model")
            s2.main(s)
        if 3 in steps:
            print("--- step 3: inverse kinematics")
            s3.main(s, step=a.ik_step)
        if 4 in steps:
            print("--- step 4: merge with experiment data")
            s4.main(s)
        if 5 in steps:
            print("--- step 5: joint analysis")
            s5.main(s)
    if 6 in steps:
        print("\n===== step 6: group analysis =====")
        s6.main(sessions or list(cfg.SESSIONS))


if __name__ == "__main__":
    main()
