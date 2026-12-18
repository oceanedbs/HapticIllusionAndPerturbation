"""
Settings shared by every step of the OpenSim pipeline.

Everything that depends on the lab, the marker set or the model lives here, so
the step scripts only take a session folder name on the command line.
"""

from pathlib import Path

# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------

PIPELINE_DIR = Path(__file__).resolve().parent
DATA_ROOT = PIPELINE_DIR.parent  # PreliminaryData/

OPENSIM_MODELS = Path("/home/oceane/Documents/OpenSim/4.6-2026-01-29-094fa00f/Models/Rajagopal")
GENERIC_MODEL = OPENSIM_MODELS / "RajagopalLaiUhlrich2023_modif.osim"
GEOMETRY_DIR = OPENSIM_MODELS / "Geometry"

OUT_SUBDIR = "OpenSim"  # outputs go to <session>/OpenSim/

# --------------------------------------------------------------------------
# Sessions
# --------------------------------------------------------------------------
# data_files : experiment_data_<id>.tsv to process
# static     : (data file, t0, t1) of the static pose used for scaling, in s
#              from the start of the TRC. None = detected automatically
#              (most still 2 s window at the beginning of the first file).
# c3d        : {data file id: c3d path relative to the session} for --source c3d.
#              Missing entries are matched automatically (labelled c3d files
#              are compared with the streamed markers).
# mass_kg / height_m : None = read from calibration_config.json.
#              /!\ Apolline, Armand and Oceane have a copy of the same
#              participant block (55 kg, 1.60 m, "Anzej") in their json:
#              put the real values here. Mass does not change the joint
#              angles (IK), only the mass of the scaled model.

SESSIONS = {
    "Alexis_17_dec": dict(data_files=["00", "01", "02"], static=None, c3d={},
                          mass_kg=None, height_m=None),
    "Armand_17_dec": dict(data_files=["00", "01", "02"], static=None, c3d={},
                          mass_kg=None, height_m=None),
    "Apolline_16_dec": dict(data_files=["00", "01"], static=None, c3d={},
                            mass_kg=None, height_m=None),
    "Oceane_16_dec": dict(data_files=["00", "01"], static=None, c3d={},
                          mass_kg=None, height_m=None),
}

# --------------------------------------------------------------------------
# Markers
# --------------------------------------------------------------------------

VICON_RATE = 60.0  # Hz
VICON_SUBJECT = "WholeBodyExp"  # prefix of the streamed markers in the TSV

# Vicon (Nexus) label -> marker name in the OpenSim model
MARKER_MAP = {
    "C7": "C7", "T10": "T10", "CLAV": "CLAV",
    "LSHO": "LACR", "RSHO": "RACR",
    "LASI": "LASI", "RASI": "RASI", "LPSI": "LPSI", "RPSI": "RPSI",
    "LTHI": "LTH2", "RTHI": "RTH2",
    "LKNE": "LLFC", "RKNE": "RLFC",
    "LTIB": "LTB2", "RTIB": "RTB2",
    "LANK": "LLMAL", "RANK": "RLMAL",
    "LMA": "LMMAL", "RMA": "RMMAL",
    "LHEE": "LCAL", "RHEE": "RCAL",
    "LTOE": "LTOE", "RTOE": "RTOE",
    "LMT": "LMT5", "RMT": "RMT5",
}

# Lab frame (Vicon: x = subject's right, y = forward, z = up) -> OpenSim frame
# (X = forward, Y = up, Z = right). OpenSim[i] = Vicon[VICON_TO_OSIM_AXES[i]].
# This is a proper rotation (cyclic permutation), no sign change needed.
VICON_TO_OSIM_AXES = (1, 2, 0)

GAP_FILL_MAX_S = 0.25        # gaps up to this length are filled (cubic spline)
MARKER_LOWPASS_HZ = 6.0      # zero-lag 4th order Butterworth on markers before IK (None = off)
MIN_MARKERS_PER_FRAME = 10   # frames with fewer visible markers are not sent to IK
STATIC_WINDOW_S = 2.0        # automatic static window length
STATIC_SEARCH_S = 60.0       # ... searched in the first seconds of the static file

# --------------------------------------------------------------------------
# Marker sets
# --------------------------------------------------------------------------
# "full"    : 25 markers (17 Dec sessions): trunk, pelvis, legs, malleoli
# "reduced" : 15 markers (16 Dec sessions): no pelvis, no malleoli, no T10/CLAV.
#             The pelvis orientation is then only constrained through the
#             trunk (lumbar joint locked) and thighs: hip angles are less
#             reliable, use them with care.
# The preset is chosen automatically from the markers present in the data.

FULL_SET_REQUIRED = {"RASI", "LASI", "RPSI", "LPSI", "RLMAL", "LLMAL"}

# Coordinates locked in IK for every subject (no arm/hand markers; mtp not
# observable with a single toe marker).
LOCKED_COORDS = [
    "arm_flex_r", "arm_add_r", "arm_rot_r", "elbow_flex_r", "pro_sup_r",
    "wrist_flex_r", "wrist_dev_r",
    "arm_flex_l", "arm_add_l", "arm_rot_l", "elbow_flex_l", "pro_sup_l",
    "wrist_flex_l", "wrist_dev_l",
    "mtp_angle_r", "mtp_angle_l",
]
# extra locks for the reduced set
LOCKED_COORDS_REDUCED = ["lumbar_extension", "lumbar_bending", "lumbar_rotation",
                         "subtalar_angle_r", "subtalar_angle_l"]
# unlocked for IK when the full set is available (locked in the generic model)
UNLOCK_COORDS_FULL = ["subtalar_angle_r", "subtalar_angle_l"]

# Scaling measurements: name -> (marker pairs, bodies scaled by that factor).
# Pairs whose markers are not in the static trial are dropped; a measurement
# left without pairs is an error (the bodies would stay unscaled).
ARM_BODIES = ["humerus_r", "ulna_r", "radius_r", "hand_r",
              "humerus_l", "ulna_l", "radius_l", "hand_l"]
SCALE_MEASUREMENTS = {
    "full": {
        "pelvis": ([("RASI", "LASI"), ("RPSI", "LPSI"), ("RASI", "RPSI"), ("LASI", "LPSI")],
                   ["pelvis"]),
        "femur_r": ([("RASI", "RLFC"), ("RPSI", "RLFC")], ["femur_r", "patella_r"]),
        "femur_l": ([("LASI", "LLFC"), ("LPSI", "LLFC")], ["femur_l", "patella_l"]),
        "tibia_r": ([("RLFC", "RLMAL")], ["tibia_r"]),
        "tibia_l": ([("LLFC", "LLMAL")], ["tibia_l"]),
        "foot_r": ([("RCAL", "RTOE"), ("RCAL", "RMT5")], ["talus_r", "calcn_r", "toes_r"]),
        "foot_l": ([("LCAL", "LTOE"), ("LCAL", "LMT5")], ["talus_l", "calcn_l", "toes_l"]),
        "torso": ([("RACR", "RASI"), ("LACR", "LASI"), ("C7", "RPSI"), ("C7", "LPSI")],
                  ["torso"] + ARM_BODIES),
    },
    "reduced": {
        # no pelvis markers: trunk + pelvis + thigh scaled together from shoulder-knee
        "trunk_thigh": ([("RACR", "RLFC"), ("LACR", "LLFC")],
                        ["torso", "pelvis", "femur_r", "patella_r", "femur_l", "patella_l"]
                        + ARM_BODIES),
        "shank_r": ([("RLFC", "RCAL")], ["tibia_r"]),
        "shank_l": ([("LLFC", "LCAL")], ["tibia_l"]),
        "foot_r": ([("RCAL", "RTOE"), ("RCAL", "RMT5")], ["talus_r", "calcn_r", "toes_r"]),
        "foot_l": ([("LCAL", "LTOE"), ("LCAL", "LMT5")], ["talus_l", "calcn_l", "toes_l"]),
    },
}

# IK marker weights (model names); markers not listed get DEFAULT_IK_WEIGHT.
# Bony landmarks are trusted more than wand/cluster markers (thigh, tibia).
DEFAULT_IK_WEIGHT = 1.0
IK_WEIGHTS = {
    "RASI": 5, "LASI": 5, "RPSI": 5, "LPSI": 5,
    "RLFC": 3, "LLFC": 3,
    "RLMAL": 5, "LLMAL": 5, "RMMAL": 5, "LMMAL": 5,
    "RCAL": 5, "LCAL": 5, "RTOE": 5, "LTOE": 5, "RMT5": 5, "LMT5": 5,
    "C7": 2, "T10": 2, "CLAV": 2, "RACR": 2, "LACR": 2,
    "RTH2": 1, "LTH2": 1, "RTB2": 1, "LTB2": 1,
}
# markers whose position on the segment differs between labs/templates
# (thigh and tibia wands): not used to solve the static pose of the marker
# placer, but still moved onto the data.
PLACER_IGNORE = {"RTH2", "LTH2", "RTB2", "LTB2"}
IK_ACCURACY = 1e-5
IK_STEP = 2  # run IK on every n-th frame (1 = 60 Hz, 2 = 30 Hz, 3 = 20 Hz as in WholeBodySim)

# --------------------------------------------------------------------------
# Joint analysis
# --------------------------------------------------------------------------

ANGLE_LOWPASS_HZ = None   # extra filter on IK angles (None: markers are already filtered)
MAX_MARKER_RMS_M = 0.03   # frames with a larger IK marker RMS error are set to NaN
N_POINTS = 101            # samples of the time-normalised trajectories (0-100 %)

# Joint coordinates analysed. Bilateral ones are also expressed as lead/trail
# leg (lead = leg on the side the participant moves towards). Midline
# coordinates whose sign depends on left/right are flipped for leftward
# trials, so that every trial reads as a rightward movement (same as the COM
# mirroring in segment_trials.py).
BILATERAL_COORDS = ["hip_flexion", "hip_adduction", "hip_rotation",
                    "knee_angle", "ankle_angle", "subtalar_angle"]
MIDLINE_COORDS = ["pelvis_tilt", "pelvis_list", "pelvis_rotation",
                  "lumbar_extension", "lumbar_bending", "lumbar_rotation"]
MIRRORED_MIDLINE = {"pelvis_list", "pelvis_rotation", "lumbar_bending", "lumbar_rotation"}

# coordinates shown in the summary figures (after lead/trail renaming)
PLOT_COORDS = [
    "hip_flexion_lead", "hip_flexion_trail",
    "hip_adduction_lead", "hip_adduction_trail",
    "knee_angle_lead", "knee_angle_trail",
    "ankle_angle_lead", "ankle_angle_trail",
    "pelvis_tilt", "pelvis_list", "pelvis_rotation",
    "lumbar_extension", "lumbar_bending",
]

COORD_LABEL = {
    "hip_flexion": "Hip flexion", "hip_adduction": "Hip adduction",
    "hip_rotation": "Hip int. rotation", "knee_angle": "Knee flexion",
    "ankle_angle": "Ankle dorsiflexion", "subtalar_angle": "Subtalar inversion",
    "pelvis_tilt": "Pelvis tilt", "pelvis_list": "Pelvis list",
    "pelvis_rotation": "Pelvis rotation", "lumbar_extension": "Lumbar extension",
    "lumbar_bending": "Lumbar bending", "lumbar_rotation": "Lumbar rotation",
}


def session_dir(session):
    return DATA_ROOT / session


def out_dir(session):
    d = session_dir(session) / OUT_SUBDIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def session_cfg(session):
    if session not in SESSIONS:
        raise KeyError(f"{session} is not in pipeline_config.SESSIONS")
    return SESSIONS[session]


def coord_label(name):
    for suffix, txt in (("_lead", " (lead leg)"), ("_trail", " (trail leg)"),
                        ("_r", " R"), ("_l", " L")):
        if name.endswith(suffix) and name[: -len(suffix)] in COORD_LABEL:
            return COORD_LABEL[name[: -len(suffix)]] + txt
    return COORD_LABEL.get(name, name)
