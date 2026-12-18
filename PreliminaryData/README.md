# Preliminary data: processing summary

State on 18 Dec 2026. Each step below gives the script that does it and the
values it uses. Paths are relative to `PreliminaryData/`.

## 1. Sessions and conditions

| Session | Participant | `experiment_data_00` | `experiment_data_01` | `experiment_data_02` |
|---|---|---|---|---|
| `Armand_17_dec` | naive | without vibration | with vibration | follow-up of 01 |
| `Alexis_17_dec` | naive | without vibration | with vibration | follow-up of 01 |
| `Apolline_16_dec` | non-naive | **with** vibration | without vibration | – |
| `Oceane_16_dec` | non-naive | **with** vibration | without vibration | – |
| `Oceane_15_dec` | pilot | not used in the group analysis | | |

* In the 16 Dec sessions the vibration condition was recorded first. Scripts
  identify each condition by its data-file number, not by the folder name.
* **Block design** (each condition): 6 blocks of 20 trials.
  `none` → `regular` ×4 → `none`. Here `regular` means the force-field
  perturbation is on. Channel trials are set in `experiment_config_XX.json`.
* **Follow-up** (`02`, 17 Dec only): 3 blocks of 20 trials (`regular`,
  `regular`, `none`), recorded right after condition 01. It is analysed per
  participant but **not** in the group average.

## 2. Online signals (recorded by the experiment software)

These come from the `CodeExpe/NewWholeBodyExp` submodule.

* **COM** (`com.0/1/2`, in m): a segmental model of the lower body and trunk
  (`com_computation.py`), computed from the Vicon markers. Segment lengths and
  masses are scaled from nominal values (1.78 m, 77.9 kg) by the participant's
  height and mass ratios. A horizontal offset (COP − COM, measured while
  standing still) is added. This offset is re-estimated at each automatic
  recalibration.
* **Stream rate:** irregular, Δt = 13–19 ms (about 60 Hz). The control loop
  runs at 200 Hz.
* **Motor force command:** low-pass filtered online with a causal
  2nd-order Butterworth at **40 Hz** (`force_filter.py`). Motor velocity uses
  a 5-sample moving average before differentiation.

## 3. Trial segmentation: `segment_trials.py <session>`

**Cleaning**
* **Marker dropouts:** a frame is bad when more than 50 % of the markers are
  occluded. On bad frames the COM is linearly interpolated, and the raw value
  is kept in `com_raw.*`.

**Trial boundaries**, from the task events in the TSV
* **Start:** `movement_started`.
* **Target reached:** `fruit_reached_valid` or `fruit_reached_invalid`.
* **End:** `fruit_eaten` or `level_up` gives a valid trial. `fruit_not_counted`
  gives an invalid trial (it is kept but flagged). A trial is valid only if
  the target was also reached validly.
* **Discarded:** any trial interrupted by `trial_restarted_after_recalibration`.

**COM processing**
* **Centring and mirroring:** COM is re-centred on its value at movement onset
  and converted to cm. Leftward trials are mirrored, so every movement goes
  towards +x. Centring cancels the recalibration offset, because no
  recalibration happens inside a kept trial.
* **COM speed:**
  1. Resample x and y uniformly at **60 Hz**.
  2. Low-pass with a **2nd-order Butterworth, 10 Hz cut-off, zero-lag
     (`filtfilt`)**.
  3. Differentiate (`np.gradient`) and take the horizontal norm.

**Exclusion:** only valid trials with **peak COM speed ≤ 60 cm/s** are used in
the figures and statistics. Excluded trials stay in the CSV files, flagged
`excluded_too_fast`.

**Per-trial metrics** (`trials_summary.csv`, onset to target validation unless
stated otherwise)
| Metric | Definition |
|---|---|
| `movement_time_s` | onset → target reached |
| `path_area_cm2` | ∫\|y\| dx between the COM path and the straight start–target line (trapezoidal) |
| `max_forward_cm` / `max_backward_cm` | max +y / min −y relative to onset |
| `final y` | y at target validation |
| `peak_speed_cms`, `time_to_peak_speed_s` | from the filtered speed |
| `force_on` | \|motor_force\| > **1 N** at some point in the trial |

**Per-participant statistics** (`*_stats.csv`): for each block, the two
conditions are compared with a **Welch t-test** (means) and a **Levene test**,
median-centred (spread). Binned plots use **10 consecutive trials** per bin.
They leave out force-field trials that come before the first perturbed trial
(perturbation onset).

**Outputs:** `<session>/Segmented_trial/`. Per-trial CSVs and plots
(`trials/`, `com_plots/`) are not pushed to git.

## 4. Group average: `average_4_participants.py`

* Uses Armand, Alexis, Apolline and Oceane_16_dec, and only the main
  6 × 20 trials (follow-up removed). Trial selection is the same as above.
* **Averaging:** first within each participant, then across participants, so
  every participant has equal weight.
* **Mean trajectories:** each COM path is resampled on **101 points of
  normalised time** (0 = onset, 1 = target validation).
* **Outputs:** `Average_4_participants/` (`metrics_per_trial`,
  `metrics_per_block`, `mean_com_trajectory`, `group_trials.csv`,
  `group_block_means.csv`).

`average_participants.py` is the earlier version with 2 participants
(Armand + Alexis, follow-up included). Its outputs are in
`Average_Armand_Alexis/`.

## 5. Exploratory SPM: `spm_com_trajectory.py`

* **Test:** SPM1D two-sample t-test on y(t), with vs without vibration,
  for each block.
  * 101 normalised samples; node t = 0 excluded.
  * Unequal variances, two-tailed, α = 0.05, random-field-theory threshold.
* **Caveat:** trials of all 4 participants are pooled as if they were
  independent. This is **pseudo-replication**, so the results are
  descriptive only.
* **Outputs:** `mean_com_trajectory_spm.*` and `mean_com_trajectory_spm_clusters.csv`.

## 6. OpenSim joint angles: `OpenSimPipeline/` (in progress)

See `OpenSimPipeline/README.md` for details. Key settings:
* **Markers:** taken from the TSV stream. Gaps ≤ 0.25 s are filled with a
  cubic spline, then a **6 Hz low-pass** is applied.
* **Model:** `RajagopalLaiUhlrich2023_modif.osim`, arms locked.
* **Inverse kinematics:** run at 30 Hz (every 2nd frame). Frames with IK
  marker RMS > 30 mm are set to NaN.
* **Angles:** expressed relative to their value at onset, analysed as
  lead/trail leg.
* **Caution:** the 16 Dec sessions have no pelvis or malleolus markers, so
  their hip angles are unreliable.

## Running order

```bash
python segment_trials.py Armand_17_dec   # repeat for each session
python average_4_participants.py
python spm_com_trajectory.py             # needs spm1d
```
