"""Single source of truth: paths + per-subject sensor maps + per-task overrides.

To add a subject or task, edit only this file -- the analysis scripts pick up
the new entries automatically through ``resolve(sid, task_id)``.
"""

import os

# Local copy of the data, kept alongside this file in FES/OFFLINE.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

ROOT = os.path.join(BASE_DIR, "Group_FOG") + "/"
EAF_ROOT = os.path.join(BASE_DIR, "Group_FOG")+ "/"

# Each task: H5 subfolder + EAF filename template ({sid} placeholder).
TASKS = {
    "narrow":    ("Narrow Corridor_1", "task_narrowCorridor_{sid}.eaf"),
    "narrow2":   ("Narrow Corridor_2", "task_narrowCorridor_2_{sid}.eaf"),
    "circuit8":  ("8 Shape Circuit_1", "task_circuit8_{sid}.eaf"),
    "obstacles": ("Obstacles_1",       "task_obstacles_{sid}.eaf"),
    "stop":      ("Stop Task_1",       "task_stop_{sid}.eaf"),
}
# Values starting with "/" are taken as absolute paths (override both
# EAF_ROOT and the default naming convention). Used for FOG005/FOG010
# whose EAFs are stored under ~/Downloads, not OneDrive.
EAF_OVERRIDE = {
    ("FOG006", "narrow"): "task_narrowcorridor_FOG006.eaf",
    ("FOG005", "narrow"):
        os.path.join(BASE_DIR, "downloads", "task_narrowCorridor_1_FOG005.eaf"),
    ("FOG005", "narrow2"):
        os.path.join(BASE_DIR, "downloads", "task_narrowCorridor_2_FOG005.eaf"),
    ("FOG005", "circuit8"):
        os.path.join(BASE_DIR, "downloads", "task_circuit8_FOG005.eaf"),
    ("FOG010", "narrow"):
        os.path.join(BASE_DIR, "downloads", "task_narrowCorridor_FOG010.eaf"),
    ("FOG010", "circuit8"):
        os.path.join(BASE_DIR, "downloads", "task_circuit8_FOG010.eaf"),
    ("FOG009", "narrow"):
        os.path.join(BASE_DIR, "downloads", "task_narrowcorridor_FOG009.eaf"),
    ("FOG009", "circuit8"):
        os.path.join(BASE_DIR, "downloads", "task_circuit8_FOG009.eaf"),
}

# ── COMETA montage: FIXED for every subject (study protocol) ────────────────
# The 8 COMETA sensors are always placed on the same muscles (block = sensor #-1
# on the placement sheet). This is a SINGLE shared constant, not repeated per
# subject. Knee = thigh(RF) vs shin(TA); we use the anterior sensors.
#   blk0=R RF (thigh ant), blk1=L RF (thigh ant),
#   blk2=R TA (shin ant),  blk3=L TA (shin ant),
#   blk4=R BF (thigh post),blk5=L BF (thigh post),
#   blk6=R GAS (shin post),blk7=L GAS (shin post).
STANDARD_COMETA_MAP = {("R", "thigh"): 0, ("R", "shin"): 2,
                       ("L", "thigh"): 1, ("L", "shin"): 3}

# Per subject: ONLY what changes per patient — WIMU device map (WIMU placement
# varies!), postural recording + calib window, and use_vqf (fusion choice).
# COMETA is the shared STANDARD_COMETA_MAP above; do NOT set it per subject.
# use_vqf: True only for subjects whose knee flattens one leg at rep onset with
# the default imufusion (FOG002, FOG006). Elsewhere imufusion is better.
SUBJECTS = {
    "FOG002": {
        "wimu_map": {"R_foot": "dev5", "L_foot": "dev2",
                     "wrist": "dev3", "cervical": "dev6", "pelvis": "dev7"},
        "calib": (0.0, 10.0),
        # FOG002 has two postural records; #2 is the standing+sitting one.
        "postural": "Postural Records_2",
        # imufusion flattens one knee at rep onset here -> use VQF mag-free.
        "use_vqf": True,
        "task_overrides": {},
    },
    "FOG004": {
        "wimu_map": {"R_foot": "dev7", "L_foot": "dev2",
                     "pelvis": "dev5", "cervical": "dev3", "wrist": "dev6"},
        "calib": (0.0, 10.0),
        "postural": "Postural Records_1",
        # Postural rec enumerates R_foot as dev1 (no dev7), like 8-Shape.
        "postural_wimu_map": {"R_foot": "dev1", "L_foot": "dev2",
                              "pelvis": "dev5"},
        # Video: standing (frontal) 0-28s. Auto window (6-23) was already inside
        # it; pinned for reproducibility. Residual knee offset = drift/transfer.
        "calib_win": (5.0, 25.0),
        "task_overrides": {
            # R_foot enumerated as dev1 (no dev7) in 8-Shape; same for others
            # by safe default -- edit here if a recording shows a different map.
            "circuit8": {"wimu_map": {"R_foot": "dev1", "L_foot": "dev2",
                                      "pelvis": "dev5", "cervical": "dev3",
                                      "wrist": "dev6"}},
        },
    },
    "FOG006": {
        # Only 3 WIMU on this subject.
        "wimu_map": {"R_foot": "dev6", "L_foot": "dev2", "pelvis": "dev5"},
        "calib": (0.0, 10.0),
        "postural": "Postural Records_1",
        # Video: standing (frontal) 25-44s; before 25s is setup. Auto would pick
        # the pre-standing still period, so pin the real standing bout.
        "calib_win": (28.0, 42.0),
        # imufusion leaves a moderate onset asymmetry here -> use VQF mag-free.
        "use_vqf": True,
        "task_overrides": {},
    },
    "FOG005": {
        # WIMU: R_foot=dev3, L_foot=dev2, back/pelvis=dev7, cervical=dev6,
        # wrist=dev5. Two Narrow Corridor recordings (narrow + narrow2).
        "wimu_map": {"R_foot": "dev3", "L_foot": "dev2",
                     "pelvis": "dev7", "cervical": "dev6", "wrist": "dev5"},
        "calib": (0.0, 10.0),
        "postural": "Postural Records_1",
        "task_overrides": {},
    },
    "FOG010": {
        # WIMU: R_foot=dev5, L_foot=dev6, back/pelvis=dev7, cervical=dev3,
        # wrist=dev2.
        "wimu_map": {"R_foot": "dev5", "L_foot": "dev6",
                     "pelvis": "dev7", "cervical": "dev3", "wrist": "dev2"},
        "calib": (0.0, 10.0),
        "postural": "Postural Records_1",
        # Video: subject SITS first (0-30s); standing (frontal) only 48-64s.
        # Earliest-still would calibrate on the seated pose, so pin standing.
        "calib_win": (50.0, 62.0),
        "task_overrides": {},
    },
    "FOG009": {
        # WIMU: R_foot=dev7, L_foot=dev2, back/pelvis=dev5, cervical=dev6,
        # wrist=dev3.
        "wimu_map": {"R_foot": "dev7", "L_foot": "dev2",
                     "pelvis": "dev5", "cervical": "dev6", "wrist": "dev3"},
        "calib": (0.0, 10.0),
        "postural": "Postural Records_1",
        # COMETA yaw drift corrupts relative angles after the 90-deg body turn
        # (~60-100s); only the first standing bout is trustworthy.
        "calib_win": (3.0, 27.0),
        "task_overrides": {},
    },

    # ── TEMPLATE for a NEW patient — copy, rename, fill in ──────────────────
    # COMETA is fixed (STANDARD_COMETA_MAP) — do NOT add cometa_map here.
    # Only WIMU placement + calibration change per patient.
    # "FOGxxx": {
    #     # WIMU placement -> device id (read it off the recording; it VARIES!):
    #     "wimu_map": {"R_foot": "devN", "L_foot": "devN",
    #                  "pelvis": "devN", "cervical": "devN", "wrist": "devN"},
    #     "calib": (0.0, 10.0),               # fallback calib window in the task
    #     "postural": "Postural Records_1",   # dedicated standing recording
    #     # "postural_wimu_map": {...},       # if the postural rec numbers WIMU differently
    #     # "calib_win": (lo, hi),            # pin the standing window if auto-detect fails
    #     "use_vqf": False,                   # True only if one knee flattens at rep onset
    #     "task_overrides": {},               # per-task {wimu_map/calib} overrides
    # },
    # If the EAF is not at the standard path, add a line to EAF_OVERRIDE above.
}


def resolve(sid, task_id):
    """Return cfg {h5_path, eaf_path, wimu_map, cometa_map (standard), calib,
    use_vqf, + calib_h5/calib_wimu_map/calib_win when a postural rec exists}."""
    if sid not in SUBJECTS:
        raise KeyError(f"unknown subject {sid}; have {list(SUBJECTS)}")
    if task_id not in TASKS:
        raise KeyError(f"unknown task {task_id}; have {list(TASKS)}")
    s = SUBJECTS[sid]
    folder, eaf_tpl = TASKS[task_id]
    eaf_name = EAF_OVERRIDE.get((sid, task_id), eaf_tpl.format(sid=sid))
    # Absolute path bypasses EAF_ROOT (used for ad-hoc EAFs in Downloads).
    # Default naming convention lives inside the task's own MAPP subfolder,
    # same place as recording_data.h5 -- was previously missing "MAPP/{folder}/",
    # which silently resolved to a non-existent path and produced 0 annotations.
    eaf_path = (eaf_name if eaf_name.startswith("/")
               else EAF_ROOT + f"{sid}/MAPP/{folder}/{eaf_name}")
    cfg = {
        "sid": sid, "task": task_id,
        "h5_path": ROOT + f"{sid}/MAPP/{folder}/recording_data.h5",
        "eaf_path": eaf_path,
        "wimu_map": s["wimu_map"],
        # COMETA placement is fixed by protocol -> shared standard map.
        "cometa_map": STANDARD_COMETA_MAP,
        "calib": s["calib"],
        # Fusion choice per subject (default imufusion); read by plot_angles.
        "use_vqf": s.get("use_vqf", False),
    }
    # Dedicated postural recording = neutral-pose calibration source (standing
    # window auto-detected in core.calib_reference).
    if "postural" in s:
        cfg["calib_h5"] = ROOT + f"{sid}/MAPP/{s['postural']}/recording_data.h5"
        # Postural rec may enumerate WIMU devices differently than the task.
        cfg["calib_wimu_map"] = s.get("postural_wimu_map", s["wimu_map"])
        # Optional explicit standing window (overrides auto-detection) for
        # subjects whose postural rec defeats the auto picker (yaw drift).
        if "calib_win" in s:
            cfg["calib_win"] = s["calib_win"]
    cfg.update(s.get("task_overrides", {}).get(task_id, {}))
    return cfg
