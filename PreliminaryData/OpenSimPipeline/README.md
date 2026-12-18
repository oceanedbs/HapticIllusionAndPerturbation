# OpenSim joint-angle pipeline

The pipeline goes from the Vicon markers to joint angles (OpenSim scaling and
inverse kinematics) to joint analysis per trial, block and condition. It is
adapted from `WholeBodySim/DataProcessing`, with three changes: every script
takes the session name on the command line (no `sub_num` edits), the OpenSim
tools are driven from Python, and synchronisation uses the Vicon frame number.

## Environment

Every step runs in the `stats` conda environment, which has OpenSim 4.5.2,
numpy, pandas, scipy and matplotlib. c3d files are read with OpenSim's own
reader, so ezc3d is not needed.

```bash
conda activate stats
cd PreliminaryData/OpenSimPipeline
python run_pipeline.py Alexis_17_dec          # steps 1-5 for one session
python run_pipeline.py --all                  # every session + group analysis
python run_pipeline.py --all --steps 6        # group figures only
```

Each step can also be run on its own (`python step3_run_ik.py Alexis_17_dec --t0 20 --t1 50`).
Use `--help` on any script for its options.

## Steps

| Step | Script | What it does | Main outputs (`<session>/OpenSim/`) |
|---|---|---|---|
| 1 | `step1_export_markers.py` | Vicon markers to TRC: model marker names, Vicon to OpenSim axes, gaps ≤ 0.25 s filled (cubic), 6 Hz low-pass. Automatic static window for scaling. | `markers_XX.trc`, `static.trc`, `static_window.png` |
| 2 | `step2_scale_model.py` | Scales `RajagopalLaiUhlrich2023_modif.osim` from marker pairs, then places the markers. Arms are locked. | `<session>_scaled.osim`, `scale_info.json` |
| 3 | `step3_run_ik.py` | Inverse kinematics with weighted markers, every 2nd frame (30 Hz) by default. | `ik_XX.mot`, `ik_XX_marker_errors.sto`, `ik_XX_summary.json` |
| 4 | `step4_merge_ik.py` | Puts the angles back on the TSV rows, using the Vicon frame number. | `ik_XX_on_tsv.csv`, `ik_XX_overview.png` |
| 5 | `step5_analyze_joints.py` | Segments the trials with `../segment_trials.py`, then computes lead/trail angles, metrics, curves, figures and Welch tests. | `<session>/Segmented_trial/joint_analysis/` |
| 6 | `step6_group_joints.py` | Averages across participants (participant means first). | `PreliminaryData/Average_joints/` |

All settings are in `pipeline_config.py`: paths, sessions, marker map, filters,
IK weights, locked coordinates, scaling measurements and the coordinates analysed.

## Marker source: TSV stream or c3d

* **`--source tsv`** (default). The experiment software saved every labelled
  Vicon marker in `experiment_data_XX.tsv` (`vicon_markers.WholeBodyExp.*`),
  together with `vicon_markers.frame_number`. These are the same values as in
  the c3d: for Alexis, file 00 matches `Cal 03.c3d` within 0.01 mm. This source
  works now for every session.
* **`--source c3d`**. Use it once the trials are reconstructed, labelled and
  gap-filled in Nexus. Step 1 finds which c3d belongs to which TSV by comparing
  the markers, and aligns them to the exact frame. Data files without a
  labelled c3d fall back to the TSV. You can also force a mapping in
  `SESSIONS[...]["c3d"]`.
  **At the moment only Alexis `Cal 03` (= `experiment_data_00`) has labelled
  markers.** All the other long c3d files contain only force-plate data.

In both cases time 0 is the first Vicon frame of the TSV, so the angles map
back onto the experiment rows exactly.

## Vicon frame-number glitches

When Nexus starts or stops a recording, the stream briefly reports frame 1
(or a few frames out of order) during WAITING_FOR_RECORDING. These rows are
detected against the PC clock (`osim_utils.clean_frame_numbers`) and ignored.
Genuine stream pauses become marker gaps, and those frames get NaN angles.

## Marker sets: what can be trusted

| Sessions | Markers | Model |
|---|---|---|
| 17 Dec (Alexis, Armand) | 25: trunk, ASI/PSI, thigh, knee, tibia, both malleoli, heel, toe, MT5 | full: pelvis, hips, knees, ankles, subtalar (clamped ±35°), lumbar |
| 16 Dec (Apolline, Oceane) | 15: C7, shoulders, thigh, knee, tibia, heel, toe, MT5 (**no pelvis, no malleoli**) | reduced: lumbar and subtalar locked, pelvis + trunk + thigh scaled together |

For the 16 Dec sessions the pelvis orientation is inferred only from the trunk
(lumbar locked) and the thigh markers. Hip angles there are much less
reliable than for 17 Dec: report them separately or with care. Knee and ankle
sagittal angles are fine in both sets.

## Analysis conventions (step 5)

* Trials, blocks, conditions and exclusions are the same as in
  `segment_trials.py`: onset to target validation, and only valid trials with
  peak COM speed ≤ 60 cm/s appear in the figures.
* **Lead / trail leg.** The lead leg is on the side the participant moves
  towards (the right leg for rightward trials). Pelvis list/rotation and
  lumbar bending/rotation are sign-flipped for leftward trials, so every
  trial reads as a rightward movement, the same way the COM is mirrored.
* Angles are taken **relative to their value at movement onset** (Δ).
  Metrics, from onset to target reached: `peak` (signed Δ of largest
  magnitude), `rom`, `reach`, `final` (at validation), and `onset` (absolute
  value at onset).
* Time-normalised curves run from onset to target reached, on 101 samples.
* Frames with an IK marker RMS error > 30 mm are set to NaN.

## Checks worth doing

1. `static_window.png`: the participant must be standing still there. If not,
   set `static=("00", t0, t1)` in `SESSIONS`.
2. `scale_info.json` / step-2 printout: scale factors (~0.9 to 1.15), and how
   far the marker placer moved each marker. More than about 5 cm on a bony
   landmark (pelvis, malleoli, feet) points to a labelling or scaling problem.
   Thigh and tibia wand markers are expected to move a lot.
   Armand's pelvis scale factor is 1.32 (wide ASIS/PSIS marker spacing).
   That shifts the hip joint centres, so check his pelvis markers in Nexus.
3. `ik_XX_summary.json`: median marker RMS should be a few mm. For Alexis it
   is 5 to 8 mm (95th percentile 8 to 16 mm). The usual OpenSim guideline is
   RMS < 2 cm and max < 4 cm.
4. Open `<session>_scaled.osim` and `ik_XX.mot` in the OpenSim GUI. Note that
   most .vtp meshes are missing from the local OpenSim install, so bones may
   not show.
5. `ik_quality_per_trial.png`: look for individual trials with large errors.

## Participant data

`mass_kg` / `height_m` are read from `calibration_config.json`. **Apolline,
Armand and Oceane have a copy of the same participant block (55 kg, 1.60 m,
"Anzej")**, so put their real values in `SESSIONS` in `pipeline_config.py`.
Mass does not change the joint angles. It only matters if the scaled model is
later used for dynamics (ID, Moco).

## Runtime

At 30 Hz, IK takes about 4.5 min per 10-min file, so about 11 min for Alexis's
three files. `--ik-step 1` (60 Hz) roughly doubles that. To test a setting
quickly, use `step3_run_ik.py <session> --files 00 --t0 20 --t1 50`.
