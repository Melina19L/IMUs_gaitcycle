# Offline FOG analysis — kinematics / gait / Freeze Index

Offline analysis pipeline for the MAPP data (`recording_data.h5`): joint angles,
gait detection, Freeze Index and FOG detection. **One canonical script per analysis**,
always run the same way — `python3 <script>.py SID TASK` — that works for **every
patient, including new ones**, without editing any script.

- **Interpreter:** `/usr/bin/python3` (has `h5py`, `imufusion`, `vqf`, `scipy`; the GUI
  venv does NOT have `vqf`).
- **SID** = subject (`FOG002`, `FOG005`, …). **TASK** = `circuit8`, `narrow`,
  `narrow2`, `obstacles`, `stop`.
- Figures are written to `figures/<SID>/`.
- **A whole patient in one command:** `python3 run_patient.py FOG002 circuit8`
  (runs the 5 canonical scripts below in sequence).

---

## The scripts, one by one

### `config.py` — the ONLY file to edit for a new patient
Single source of truth: paths, sensor maps, calibration windows. No script is ever
edited: everything comes from here via `resolve(sid, task)`.

### `core.py` — shared library
All the reused maths: HDF5 IO, orientation fusion, joint angles, gait, Freeze Index,
ELAN parsing, colored bands. Not run on its own.

### `plot_angles.py` — kinematics (knee / hip / ankle)
`python3 plot_angles.py SID TASK` → `figures/<SID>/<SID>_<task>_angles-*.png`
- Bilateral joint angles per repetition (R blue, L red), with activity bands.
- Knee = the **reliable** joint (physiological cycles, symmetric, flattens during FOG).
  Hip and ankle = cross-system → read qualitatively (the ankle explodes in turns).
  Hip/ankle are centered on 0 so the left/right ROM is directly comparable.
- Fusion is chosen **automatically** from the subject's `use_vqf` field (see below).
  `--vqf` forces it on.

### `plot_gait.py` — gait detection (HS/TO)
`python3 plot_gait.py SID TASK` → `<SID>_<task>_gait.png`
- Gait events (heel-strike ^, toe-off v) from the **shin COMETA sagittal gyro** (the
  validated, annotation-free method), per repetition, with activity bands.

### `plot_fi_rows.py` — Freeze Index over time, per sensor
`python3 plot_fi_rows.py SID TASK [--pct 95]` → `<SID>_<task>_fi_rows.png` +
`<SID>_<task>_fi_shank_zoom.png`
- FI of every sensor over the whole recording, one row each, with bands + a "blind"
  threshold + per-row AUC (how well that sensor separates FOG from non-FOG). A dedicated
  zoom on the shin (the best sensor).

### `plot_ranking.py` — which FI works best for THIS patient
`python3 plot_ranking.py SID TASK` → `<SID>_<task>_ranking.png`
- **AUC** bars per sensor: grey = FOG vs whole task, red = FOG vs turns only (the harder
  contrast). Reference lines at 0.5 (chance) and 0.7 (good).

### `plot_ranking_aggregated.py` — which body segment works best across ALL patients
`python3 plot_ranking_aggregated.py` (no arguments) →
`figures/AGGREGATED_ranking_by_segment.png`
- Same as above but **pooled over all patients/tasks**, L+R merged per body segment.
  This is the overall conclusion (e.g. "the shin is the best segment").

### `plot_fog_detector_bachlin.py` — FOG detector (Bachlin)
`python3 plot_fog_detector_bachlin.py SID TASK` (whole task) or `... SID TASK 8` (rep 8)
→ `<SID>_<task>_repfull_bachlin_*.png`
- Three progressive filters from the shin COMETA + right-foot WIMU, with bands:
  - **D1** FI ratio > threshold · **D2** + absolute freeze-power > floor (rejects
    voluntary pauses) · **D3** + small foot-swing → final.
- Thresholds = percentiles of the whole recording: **no annotation** used in the
  decision (the red FOG band is comparison only). Options: `--sensor`, `--fi-pct`,
  `--p-pct`, `--s-pct`, `--fi-win`, `--fi-step`.

### EMG / FOG-EMG cluster (secondary, run manually)
- `plot_emg_ta.py SID TASK` — Tibialis Anterior EMG (R+L) during FOG.
- `plot_emg_fog_features.py SID TASK` — EMG FOG features (co-contraction + EMG FI).
- `plot_fog_detector_bachlin_emg.py SID TASK REP` — Bachlin **+ EMG gate** (TA tremor):
  more specific, but blind to akinetic FOG (no tremor).
- `plot_fog_cascade_bands.py SID TASK` — visualizes the D1→D4 cascade over the bands.

### `run_patient.py` — run everything
`python3 run_patient.py SID TASK` → runs angles + gait + FI + ranking + Bachlin for a
patient (each independent; if one fails the others continue).

---

## Orientation fusion: imufusion vs VQF — when to use VQF

Computing the angles needs quaternions, obtained by **fusing** accelerometer + gyroscope
(no magnetometer — unreliable indoors). Two filters:
- **imufusion** (default) — fine for most subjects.
- **VQF** (mag-free, with gyro-bias estimation + adaptive accelerometer rejection) —
  tracks the fast gait-initiation strides better.

**Rule for a new patient** (default `use_vqf: False`):
1. Generate the angles with imufusion. Look at the **knee at the start of each rep**.
2. If **one leg is nearly flat while the other swings fully** (an asymmetry the video
   does NOT confirm) → set `"use_vqf": True` in the subject entry and regenerate.
3. If the two legs already look similar → leave `False` (VQF makes these worse, adding
   yaw drift).

Currently `True` only for **FOG002** and **FOG006**. The code reads the field and picks
the fusion by itself: you never pass `--vqf` by hand (it exists only as an override).

---

## Sensors

**COMETA = FIXED protocol placement** → a single shared constant `STANDARD_COMETA_MAP`
in `config.py`, **the same for everyone, never edited**:

| block | muscle | segment |
|---|---|---|
| 0 / 1 | Rectus Femoris R/L | thigh (ant.) |
| 2 / 3 | Tibialis Anterior R/L | shin (ant.) |
| 4 / 5 | Biceps Femoris R/L | thigh (post.) |
| 6 / 7 | Gastrocnemius R/L | shin (post.) |

Knee = thigh(0/1) × shin(2/3); gait/FI use the shin(2/3).

**WIMU = per-patient placement** → the only thing to set, in the subject's `wimu_map`
(device → position).

**Colored task bands:** every time-series plot draws them automatically from the ELAN
annotations (`cfg["eaf_path"]` → `core.parse_eaf` → `core.draw_bands`): green = straight
walking, yellow/orange = turns, light blue = narrow corridor, red = FOG.

---

## Adding a NEW patient — what to change

**Edit ONLY `config.py`. No script is ever touched** (COMETA is fixed, EAF and H5 are
automatic from `TASKS`, the bands are automatic from the annotations).

1. **Copy the template** at the bottom of `SUBJECTS` (`config.py`), rename it `"FOG0xx"`,
   and fill in **only what changes from patient to patient**:
   - **`wimu_map`** — the WIMU placement → device id (this always varies!). e.g.
     `{"R_foot": "dev5", "L_foot": "dev2", "pelvis": "dev7", "cervical": "dev6", "wrist": "dev3"}`.
     The `devN` number is read from the recording (the `WIMU/WIMU_MK3/data_devN`
     channels); match each device to its position from the setup sheet/video.
   - **`postural`** — folder name of the postural recording (standing still), e.g.
     `"Postural Records_1"`. Used for the neutral-pose calibration.
   - **`postural_wimu_map`** (only if the postural rec numbers the WIMU differently from
     the task).
   - **`calib_win`** `(lo, hi)` — standing window, pin it if auto-detection is wrong
     (e.g. the subject sits first). Otherwise omit.
   - **`use_vqf`** — `False` by default; `True` only if the knee flattens one leg at
     onset (see the VQF rule above).
   - Do **NOT** add `cometa_map` (it is fixed and shared).
2. If the EAF is not at the standard path, add a line to **`EAF_OVERRIDE`**
   (key `(sid, task)` → path; absolute if it starts with `/`).
3. Run: `python3 run_patient.py FOG0xx circuit8` (and `... narrow`).
4. Open the angles: if a leg is flat at onset, set `use_vqf: True` and rerun.

---

## Folders

- **`figures/<SID>/`** — canonical outputs (angles, gait, FI, ranking, Bachlin) +
  `AGGREGATED_ranking_by_segment.png`.
- **`archive/`** — superseded experiments / negative results (FI variants, old gait
  comparisons, exploratory FOG detectors that document *why they don't work*). Reference
  / history only, not meant to be run.
- **`validation/`** — validation of the gait detector on FOG002 (algorithm vs ELAN
  video): the evidence that chose the shin COMETA sensor. Uses the local annotation
  `task_narrowCorridor_FOG002.eaf`.
