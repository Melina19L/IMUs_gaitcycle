"""Reusable maths for offline FOG-patient H5 analysis.

Loads MAPP `recording_data.h5` (COMETA WaveX IMU @2000 Hz + WIMU MK3 @~100 Hz),
fuses COMETA into quaternions, computes bilateral knee / hip / ankle joint
angles, Method-1 gait detection, per-sensor Freeze Index, and parses ELAN
(.eaf) annotations and the H5 repetition markers.

Reuses the live thesis maths from ``stimulator.closed_loop`` and
``stimulator.gait_detection_imu`` so offline numbers match the real-time GUI.
"""
import os
import sys
import xml.etree.ElementTree as ET

import h5py
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_GUI = next((os.path.join(p, "GUI") for p in
             (os.path.join(_HERE, *([".."] * n)) for n in range(1, 5))
             if os.path.isdir(os.path.join(p, "GUI", "stimulator"))), None)
if _GUI and _GUI not in sys.path:
    sys.path.insert(0, _GUI)
import imufusion
from scipy.signal import butter, filtfilt, find_peaks
from stimulator.closed_loop import (
    angle_between_quaternions, rotate_vector_by_quaternion,
    detect_most_vertical_axis, detect_most_horizontal_axis, AXIS_VECTORS,
)


def _filter_peaks_by_min_distance(peaks, min_distance):
    if len(peaks) < 2:
        return peaks
    kept = [peaks[0]]
    for p in peaks[1:]:
        if p - kept[-1] >= min_distance:
            kept.append(p)
    return np.array(kept)


def identify_gait_phases(data, peak_threshold, distance, min_distance_between_peaks, prominence):
    """Local mirror of stimulator.gait_detection_imu.identify_gait_phases --
    inlined to avoid the pylsl import chain when running offline."""
    peaks, _ = find_peaks(data, height=peak_threshold, prominence=prominence,
                          distance=distance)
    return _filter_peaks_by_min_distance(peaks, min_distance_between_peaks), None


def identify_valleys(data, valley_height, distance_valleys, min_distance_between_valleys):
    valleys, _ = find_peaks(-data, height=valley_height, distance=distance_valleys)
    return _filter_peaks_by_min_distance(valleys, min_distance_between_valleys)

COMETA_FS = 2000.0
FI_WIN, FI_STEP = 4.0, 0.25            # s
FI_LOCO, FI_FREEZE = (0.5, 3.0), (3.0, 8.0)   # Hz


# ── EAF + repetition parsing ──────────────────────────────────────────────
BAND_STYLE = [
    ("fog", "red", 0.40, "FOG"),
    ("straight walking", "green", 0.22, "straight walking"),
    ("turn - left", "orange", 0.32, "turn left"),
    ("turn - right", "gold", 0.34, "turn right"),
    ("narrow corridor", "lightblue", 0.30, "narrow corridor"),
    ("obstacle", "plum", 0.30, "obstacle"),
    ("stop", "khaki", 0.30, "stop"),
]


def parse_eaf(path):
    """Return [(start_s, end_s, tier, value)] from an ELAN .eaf file."""
    root = ET.parse(path).getroot()
    ts = {s.get("TIME_SLOT_ID"): int(s.get("TIME_VALUE"))
          for s in root.iter("TIME_SLOT") if s.get("TIME_VALUE") is not None}
    out = []
    for tier in root.iter("TIER"):
        tid = tier.get("TIER_ID")
        for aa in tier.iter("ALIGNABLE_ANNOTATION"):
            v = (aa.find("ANNOTATION_VALUE").text or "").strip()
            a, b = ts.get(aa.get("TIME_SLOT_REF1")), ts.get(aa.get("TIME_SLOT_REF2"))
            if a is not None and b is not None:
                out.append((a / 1000.0, b / 1000.0, tid, v))
    return out


def band_style(tier, value):
    s = (tier + " " + value).lower()
    for key, col, alpha, lab in BAND_STYLE:
        if key in s:
            return col, alpha, lab
    return None, 0.0, None


def fog_spans(annots):
    return [(a, b) for a, b, ti, v in annots if "fog" in (ti + v).lower()]


def task_spans(annots):
    """All non-FOG annotations (straight walking + turns + ...). Used as the
    'whole task' negative for FOG separability."""
    return [(a, b) for a, b, ti, v in annots if "fog" not in (ti + v).lower()]


def turn_spans(annots):
    return [(a, b) for a, b, ti, v in annots if "turn" in v.lower()]


def spans_mask(t, spans):
    m = np.zeros(len(t), bool)
    for a, b in spans:
        m |= (t >= a) & (t <= b)
    return m


def parse_reps(f, T0):
    """Repetition windows from logs/events: pair MARKER START..STOP, label from
    the next REPETITION row. Returns [(label, t_start, t_stop), ...]."""
    starts, stops, labels = [], [], []
    for r in f["logs/events"][:]:
        ty, ta = str(r["type"]), str(r["task"])
        t = float(r["timestamp"]) - T0
        if "MARKER" in ty and "START" in ta:
            starts.append(t)
        elif "MARKER" in ty and "STOP" in ta:
            stops.append(t)
        elif "REPETITION" in ty:
            labels.append(ta.strip("b'\" ").replace("Repetition", "Rep"))
    reps = []
    for i, (a, b) in enumerate(zip(starts, stops)):
        lab = labels[i] if i < len(labels) else f"Rep {i + 1}"
        if b - a < 5.0:          # spurious aborted marker (double-press)
            continue
        reps.append((lab, a, b))
    return reps


# ── H5 IO ─────────────────────────────────────────────────────────────────
def open_session(cfg):
    """Open the H5 + return (file, T0). T0 = first camera frame timestamp =
    video t=0 (absolute device clock; the logs/events `elapsed` column drifts
    and must not be used).
    """
    f = h5py.File(cfg["h5_path"], "r")
    T0 = float(f["Cameras/camera_2/frames"][0]["timestamp"])
    return f, T0


def load_cometa(f, T0):
    """Return (data dataset, timestamps in seconds-from-video-start)."""
    return f["Cometa/WaveX_IMU/data"], f["Cometa/WaveX_IMU/timestamps"][:] - T0


def load_wimu(f, dev, T0):
    return (f[f"WIMU/WIMU_MK3/data_{dev}"][:],
            f[f"WIMU/WIMU_MK3/timestamps_{dev}"][:] - T0)


def cometa_block(d, block, i0=None, i1=None, mag=False):
    """One COMETA block slice: returns acc(g) (N,3), gyro(deg/s) (N,3), and the
    magnetometer (N,3) when ``mag=True``.
    72 channels = 8 blocks × [acc 0:3, gyro 3:6, mag 6:9]."""
    if i0 is None:
        seg = d[:, block * 9:block * 9 + 9].astype(np.float64)
    else:
        seg = d[i0:i1, block * 9:block * 9 + 9].astype(np.float64)
    if mag:
        return seg[:, 0:3], seg[:, 3:6], seg[:, 6:9]
    return seg[:, 0:3], seg[:, 3:6]


# ── Fusion + quaternion utilities ─────────────────────────────────────────
def fuse(acc_g, gyro_dps, fs=COMETA_FS, mag=None, use_vqf=False):
    """imufusion AHRS -> quaternion (N,4) wxyz.

    Without ``mag`` each sensor's yaw is unobserved and drifts independently, so
    relative angles between two COMETA sensors corrupt after large body turns.
    Passing the magnetometer locks every sensor to an absolute Earth heading, so
    the yaw no longer drifts and cross-sensor / cross-system (COMETA<->WIMU)
    angles stay consistent. A per-sensor hard-iron bias is constant and cancels
    in the neutral-pose offset; only moving indoor field distortion is a risk.

    ``use_vqf`` swaps the AHRS for VQF (Laidig & Seel 2023), a 6-DOF mag-free
    filter with online gyro-bias estimation + motion-adaptive accelerometer
    rejection. It tracks the fast gait-initiation strides better than imufusion,
    which on some subjects (e.g. FOG002) flattens one knee at each rep onset.
    Use SELECTIVELY: on subjects with no onset artifact VQF's own yaw drift can
    make angles worse. Mag-free, so ``mag`` is ignored when set.
    """
    if use_vqf:
        from vqf import VQF
        g = np.ascontiguousarray(np.deg2rad(np.asarray(gyro_dps, float)), float)
        a = np.ascontiguousarray(np.asarray(acc_g, float) * 9.80665, float)
        return VQF(1.0 / fs).updateBatch(g, a)["quat6D"]
    ahrs = imufusion.Ahrs()
    dt = 1.0 / fs
    q = np.empty((len(acc_g), 4))
    if mag is None:
        for i in range(len(acc_g)):
            ahrs.update_no_magnetometer(gyro_dps[i], acc_g[i], dt)
            q[i] = ahrs.quaternion.wxyz
    else:
        for i in range(len(acc_g)):
            ahrs.update(gyro_dps[i], acc_g[i], mag[i], dt)
            q[i] = ahrs.quaternion.wxyz
    return q


def avg_quat(q):
    """Sign-aligned mean quaternion, normalised."""
    ref = q[0]
    qa = np.where((q @ ref)[:, None] < 0, -q, q)
    m = qa.mean(axis=0)
    return m / np.linalg.norm(m)


def long_axis_pitch(q, axis_vec):
    """Elevation of a sensor-local axis above the horizontal plane (deg).
    Yaw-immune: uses only the global-Z (gravity) component of the rotated axis,
    so it is robust across COMETA (no mag) ↔ WIMU (mag-referenced) angles."""
    g = rotate_vector_by_quaternion(axis_vec, q)
    g = g / (np.linalg.norm(g) + 1e-9)
    return np.degrees(np.arcsin(np.clip(g[2], -1.0, 1.0)))


def _qmul_arr(a, b):
    w1, x1, y1, z1 = a.T
    w2, x2, y2, z2 = b.T
    return np.stack([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
                     w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
                     w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2], axis=1)


def quat_angular_velocity(q, t):
    """Body-frame angular velocity (deg/s, (N,3)) from a quaternion stream.

    WIMU exports only orientation + free-acceleration (no raw gyro). Method-1
    gait needs sagittal angular velocity, so reconstruct it:
        omega_body = 2 * conj(q) ⊗ dq/dt
    Central-difference derivative is noisy, so low-pass at min(8 Hz, ~Nyquist).
    """
    from scipy.signal import butter, filtfilt
    q = q / np.linalg.norm(q, axis=1, keepdims=True)
    qdot = np.gradient(q, t, axis=0)
    qconj = q * np.array([1.0, -1.0, -1.0, -1.0])
    w = 2.0 * _qmul_arr(qconj, qdot)[:, 1:]                # rad/s, body frame
    wdeg = np.degrees(w)
    fs = 1.0 / np.median(np.diff(t))
    fc = min(8.0, 0.45 * fs)
    b, a = butter(2, fc / (fs / 2.0), "low")
    return filtfilt(b, a, wdeg, axis=0)


def nearest_match(t_src, t_tgt):
    idx = np.searchsorted(t_src, t_tgt)
    idx = np.clip(idx, 1, len(t_src) - 1)
    left, right = t_src[idx - 1], t_src[idx]
    idx -= (np.abs(t_tgt - left) < np.abs(t_tgt - right)).astype(int)
    return idx


# ── Joint angles (full recording) ─────────────────────────────────────────
def standing_window(mot, t, min_len=8.0, cap=20.0):
    """Pick the EARLIEST sustained still (low-motion) span in a postural record
    and return its trimmed central ``(lo, hi)`` seconds.

    Subjects begin the postural record standing, so the first long still bout is
    the neutral standing pose. We deliberately do NOT use a knee/posture split:
    COMETA yaw drift (and indoor magnetometer distortion) corrupt the relative
    thigh-shin angle after big body turns, so a late "legs-straight" reading is
    not trustworthy -- the earliest still window is. Still = low gyro motion
    (drift- and mag-independent). Override with ``cfg['calib_win']`` if a subject
    does not start standing.
    """
    dt = np.median(np.diff(t))
    k = max(1, int(round(0.5 / dt)))
    sm = np.convolve(mot, np.ones(k) / k, mode="same")
    still = sm < max(12.0, 2.5 * np.median(sm))
    n = len(t)
    runs, i = [], 0
    while i < n:
        if still[i]:
            j = i
            while j < n and still[j]:
                j += 1
            runs.append((i, j - 1))
            i = j
        else:
            i += 1
    if not runs:
        return t[0], t[-1]
    early = [r for r in runs if t[r[1]] - t[r[0]] >= min_len]
    a, b = early[0] if early else max(runs, key=lambda r: t[r[1]] - t[r[0]])
    lo, hi = t[a], t[b]
    span = hi - lo
    lo, hi = lo + 0.2 * span, hi - 0.2 * span
    if hi - lo > cap:
        c = 0.5 * (lo + hi)
        lo, hi = c - cap / 2, c + cap / 2
    return lo, hi


def calib_reference(cfg, qco, qwi, t_co, twi, use_mag=False, use_vqf=False):
    """Neutral-pose reference quaternions per segment, used as the zero offset.

    Source = a dedicated postural recording (``cfg['calib_h5']``) when given,
    otherwise the task recording's own ``cfg['calib']`` window. Returns avg-quats
    keyed by (side,'thigh'), (side,'shin'), 'pelvis', 'R_foot', 'L_foot'.

    For the postural recording the standing window is auto-detected (subject may
    sit between standing bouts) unless ``cfg['calib_win']`` pins it explicitly.

    Cross-recording calibration is valid for knee (intrinsic COMETA-COMETA, the
    world frame cancels) and ankle (gravity-referenced pitch, yaw-immune). Hip
    stays cross-system (pelvis WIMU vs thigh COMETA) so its offset carries the
    usual yaw-frame limitation, slightly worse across recordings.
    """
    ref = {}
    if cfg.get("calib_h5"):
        f = h5py.File(cfg["calib_h5"], "r")
        tcf = f["Cometa/WaveX_IMU/timestamps"][:]
        tcf = tcf - tcf[0]
        dcf = f["Cometa/WaveX_IMU/data"]
        fs = 1.0 / np.median(np.diff(tcf))
        qb, gn = {}, {}
        for blk in set(cfg["cometa_map"].values()):
            acc, gyr, mg = cometa_block(dcf, blk, mag=True)
            qb[blk] = fuse(acc, gyr, mag=mg if use_mag else None, use_vqf=use_vqf)
            gn[blk] = np.linalg.norm(gyr, axis=1)
        qcf = {key: qb[blk] for key, blk in cfg["cometa_map"].items()}
        win = cfg.get("calib_win")
        if win is None:
            step = max(1, int(round(fs / 20.0)))
            idx = np.arange(0, len(tcf), step)
            mot = sum(gn[blk][idx] for blk in set(cfg["cometa_map"].values()))
            win = standing_window(mot, tcf[idx])
            print(f"[calib] FOG postural auto standing window "
                  f"{win[0]:.1f}-{win[1]:.1f}s (of {tcf[-1]:.0f}s record)")
        lo, hi = win
        cm = (tcf >= lo) & (tcf <= hi)
        for key in qcf:
            ref[key] = avg_quat(qcf[key][cm])
        for name, dev in cfg.get("calib_wimu_map", cfg["wimu_map"]).items():
            if name not in ("pelvis", "R_foot", "L_foot"):
                continue
            dd = f[f"WIMU/WIMU_MK3/data_{dev}"][:]
            tt = f[f"WIMU/WIMU_MK3/timestamps_{dev}"][:]
            tt = tt - tt[0]
            mw = (tt >= lo) & (tt <= hi)
            ref[name] = avg_quat(dd[mw, 4:8])
        f.close()
        return ref
    lo, hi = cfg["calib"]
    cm = (t_co >= lo) & (t_co <= hi)
    for key, q in qco.items():
        ref[key] = avg_quat(q[cm])
    for name in ("pelvis", "R_foot", "L_foot"):
        if name in qwi:
            tw = twi[name]
            ref[name] = avg_quat(qwi[name][(tw >= lo) & (tw <= hi)])
    return ref


def compute_angles(cfg, plot_fs=20.0, use_mag=False, use_vqf=False):
    """Bilateral knee / hip / ankle for the full recording, decimated to
    ``plot_fs`` Hz for plotting. ``use_mag`` fuses the COMETA magnetometer so
    yaw does not drift across body turns (fixes turn-corrupted angles + hip
    cross-system). Returns:
        angles : {(side, joint): (t_s, deg)}, with side in {"R","L"} and
                 joint in {"knee","hip","ankle"}
        reps   : [(label, t_start, t_stop), ...]
        annots : list from parse_eaf (or [] if EAF missing)
        qwi    : {wimu name: (N,4) quat}
        twi    : {wimu name: (N,) time}
    """
    f, T0 = open_session(cfg)
    reps = parse_reps(f, T0)
    annots = parse_eaf(cfg["eaf_path"]) if os.path.exists(cfg["eaf_path"]) else []
    t_co = f["Cometa/WaveX_IMU/timestamps"][:] - T0
    d_co = f["Cometa/WaveX_IMU/data"]
    calib = cfg["calib"]
    cm_co = (t_co >= calib[0]) & (t_co <= calib[1])

    # COMETA: fuse only the leg blocks we actually need.
    qb = {}
    for blk in set(cfg["cometa_map"].values()):
        acc, gyr, mg = cometa_block(d_co, blk, mag=True)
        qb[blk] = fuse(acc, gyr, mag=mg if use_mag else None, use_vqf=use_vqf)
    qco = {key: qb[blk] for key, blk in cfg["cometa_map"].items()}

    # WIMU: load all configured devices.
    qwi, twi, dwi = {}, {}, {}
    for name, dev in cfg["wimu_map"].items():
        d, t = load_wimu(f, dev, T0)
        dwi[name], twi[name] = d, t
        qwi[name] = d[:, 4:8]
    f.close()

    step = max(1, int(round(COMETA_FS / plot_fs)))
    idx_co = np.arange(0, len(t_co), step)
    angles = {}

    # Neutral-pose references (separate standing recording or task calib window).
    ref = calib_reference(cfg, qco, qwi, t_co, twi, use_mag=use_mag, use_vqf=use_vqf)

    # Knee (COMETA-COMETA, common fused frame, SAA via angle_between).
    for side in ("R", "L"):
        qt, qs = qco[(side, "thigh")], qco[(side, "shin")]
        off = angle_between_quaternions(ref[(side, "thigh")], ref[(side, "shin")])
        knee = np.array([angle_between_quaternions(qt[i], qs[i]) for i in idx_co]) - off
        angles[(side, "knee")] = (t_co[idx_co], knee)

    # Hip (pelvis WIMU ↔ thigh COMETA) -- optional (requires "pelvis").
    if "pelvis" in qwi:
        pel, tp = qwi["pelvis"], twi["pelvis"]
        pidx = np.arange(0, len(tp), max(1, int(round(len(tp) / len(idx_co)))))
        for side in ("R", "L"):
            qt = qco[(side, "thigh")]
            off = angle_between_quaternions(ref["pelvis"], ref[(side, "thigh")])
            midx = nearest_match(t_co, tp[pidx])
            hip = np.array([angle_between_quaternions(pel[j], qt[midx[k]])
                            for k, j in enumerate(pidx)]) - off
            angles[(side, "hip")] = (tp[pidx], hip)

    # Ankle (shin COMETA ↔ foot WIMU, gravity-referenced long-axis pitch).
    for side in ("R", "L"):
        foot = "R_foot" if side == "R" else "L_foot"
        if foot not in qwi:
            continue
        qs = qco[(side, "shin")]
        tf = twi[foot]
        sref = ref[(side, "shin")]
        fref = ref[foot]
        sax = AXIS_VECTORS[detect_most_vertical_axis(sref)]
        fax = AXIS_VECTORS[detect_most_horizontal_axis(fref)]
        off = long_axis_pitch(fref, fax) - long_axis_pitch(sref, sax)
        fidx = np.arange(0, len(tf), max(1, int(round(len(tf) / len(idx_co)))))
        sidx = nearest_match(t_co, tf[fidx])
        ank = np.array([long_axis_pitch(qwi[foot][j], fax)
                        - long_axis_pitch(qs[sidx[k]], sax)
                        for k, j in enumerate(fidx)]) - off
        angles[(side, "ankle")] = (tf[fidx], ank)

    return angles, reps, annots, qwi, twi


# ── Detrend ───────────────────────────────────────────────────────────────
def remove_drift(t, a, cutoff=0.04):
    """Remove slow sensor drift from a FULL continuous joint-angle trace while
    preserving the physiological offset and the gait/posture content.

    The old per-repetition linear detrend was wrong: fitting a line to each rep
    tilts clean walking (dragged by the turn humps) and subtracts the rep mean,
    destroying the calibrated DC offset (knee fell to -40..+40 instead of 0..60).

    Here we low-pass the whole trace to estimate only the ultra-slow drift
    (COMETA has no magnetometer, so its fused orientation wanders over tens of
    seconds), then subtract just that drift's deviation from its own median.
    Gait cycles and real turning posture (faster than ``1/cutoff`` s) and the
    calibrated offset are all kept; only the slow wander is flattened.
    """
    if len(a) < 16:
        return a
    fs = 1.0 / np.median(np.diff(t))
    if cutoff >= fs / 2.0:
        return a
    b, c = butter(2, cutoff / (fs / 2.0), "low")
    base = filtfilt(b, c, a)
    return a - (base - np.median(base))


def roll_median_detrend(t, a, win_s=4.0):
    """Edge-safe slow-wander removal for a SINGLE repetition slice.

    ``remove_drift`` (Butterworth low-pass) is meant for the full continuous
    trace; on a finite ~60 s rep its ``filtfilt`` produces large edge artifacts
    (up to ~30 deg at the rep ends). A rolling MEDIAN baseline has no such
    ringing: the median is robust to the fast gait swings, tracks only the slow
    baseline wander, and the edge-padded window leaves the rep boundaries flat.

    Subtracting the rolling median and adding back the global median removes the
    slow drift + slow turn humps while preserving the gait cycles AND the
    calibrated DC offset. Note: this also flattens *real* on-spot turning posture
    (knee/hip held flexed through a turn), so it favours cycle legibility over
    posture fidelity -- the delivered figures use this by choice.
    """
    return roll_baseline_detrend(t, a, win_s=win_s, pct=50.0)


def roll_baseline_detrend(t, a, win_s=4.0, pct=50.0, keep_offset=True):
    """Edge-safe rolling-percentile baseline removal for a SINGLE rep slice.

    ``remove_drift`` (Butterworth low-pass) is meant for the full continuous
    trace; on a finite ~60 s rep its ``filtfilt`` produces large edge artifacts
    (up to ~30 deg at the rep ends). A rolling percentile has no such ringing:
    it is robust to the fast gait swings, tracks only the slow baseline, and the
    edge-padded window leaves the rep boundaries flat.

    ``pct`` picks WHICH baseline, chosen per joint by its physiology:
      * ``pct=50`` (rolling MEDIAN) -- BIPOLAR joints (hip, ankle) that swing
        around a neutral. Subtract the median, add back the global median: slow
        drift + turn humps go, gait cycles AND the calibrated DC offset stay.
      * ``pct~15`` (rolling LOWER ENVELOPE) -- the UNIPOLAR knee, which fully
        extends (~0 deg) every stance. Subtract the low envelope (no offset add)
        so each cycle's extension returns to ~0 on BOTH legs; this also removes a
        left/right montage/calibration offset that would otherwise float one
        knee ~30 deg above the other (the median baseline cannot: it preserves
        that offset by design).

    Trade-off (accepted): both modes also flatten *real* on-spot turn posture
    (knee/hip held flexed through a turn) -- favours cycle legibility.
    """
    if len(a) < 8:
        return a
    fs = 1.0 / np.median(np.diff(t))
    k = max(3, int(round(win_s * fs)) | 1)   # odd window length
    pad = k // 2
    ap = np.pad(a, pad, mode="edge")
    base = np.array([np.percentile(ap[i:i + k], pct) for i in range(len(a))])
    if pct == 50.0 and keep_offset:
        return a - base + np.median(a)       # keep calibrated offset
    return a - base                          # centre at 0 (or lower envelope)


# ── Gait detection (Method 1) ─────────────────────────────────────────────
def detect_gait(gyro_y, t, fs):
    """Method-1 style on foot sagittal angular velocity: mid-swing positive
    peaks + valleys. Heel-strike = first valley after a peak; toe-off = valley
    before a peak (IMUGaitFSM convention)."""
    height = 0.3 * np.percentile(np.abs(gyro_y), 95)
    dist = int(0.3 * fs)
    peaks, _ = identify_gait_phases(gyro_y, peak_threshold=height, distance=dist,
                                    min_distance_between_peaks=dist,
                                    prominence=height)
    valleys = identify_valleys(gyro_y, valley_height=0.0,
                               distance_valleys=dist,
                               min_distance_between_valleys=dist)
    hs, to = [], []
    for v in valleys:
        prev_pk = peaks[peaks < v]
        next_pk = peaks[peaks > v]
        d_prev = v - prev_pk[-1] if len(prev_pk) else np.inf
        d_next = next_pk[0] - v if len(next_pk) else np.inf
        (hs if d_prev <= d_next else to).append(v)
    hs = np.array(sorted(hs), dtype=int)
    to = np.array(sorted(to), dtype=int)
    return {"peaks": peaks, "hs": hs, "to": to,
            "t_hs": t[hs] if len(hs) else np.array([]),
            "t_to": t[to] if len(to) else np.array([])}


def foot_gyro_y(qwi_foot, twi_foot):
    """Reconstructed sagittal angular velocity (deg/s) for a foot WIMU, with
    sign flipped so mid-swing is a positive peak (Method-1 convention)."""
    w = quat_angular_velocity(qwi_foot, twi_foot)
    gy = w[:, int(np.argmax(w.std(axis=0)))]
    if abs(gy.min()) > abs(gy.max()):
        gy = -gy
    return gy


def shin_sagittal_gyro(cfg, side):
    """Sagittal angular velocity (deg/s) of one SHIN from the COMETA gyro.

    The shank sagittal gyro is the clean Salarian signal for HS/TO (one dominant
    mid-swing peak + two flanking valleys per stride), far better than the foot
    WIMU which is double-peaked/noisy and collapses in turns. Low-pass 8 Hz, pick
    the max-variance axis as sagittal, sign so mid-swing is a positive peak.
    Returns ``(gy, t, fs)`` over the whole recording. Works for any subject
    (COMETA shin block = ``cfg['cometa_map'][(side, 'shin')]``)."""
    f, T0 = open_session(cfg)
    d_co, t_co = load_cometa(f, T0)
    blk = cfg["cometa_map"][(side, "shin")]
    _, gyro = cometa_block(d_co, blk)
    f.close()
    fs = 1.0 / np.median(np.diff(t_co))
    b, a = butter(2, 8.0 / (fs / 2.0), "low")
    gf = filtfilt(b, a, gyro, axis=0)
    gy = gf[:, int(np.argmax(gf.std(0)))]              # sagittal = max-variance axis
    if abs(gy.min()) > abs(gy.max()):
        gy = -gy                                       # mid-swing -> positive
    return gy, t_co, fs


def detect_shin_gait(gr, tr, fs):
    """Annotation-free HS/TO from a shank sagittal gyro (validated method).

    Per stride the sagittal gyro has one dominant mid-swing positive peak flanked
    by two negative valleys: the pre-swing valley just BEFORE the peak = toe-off
    (TO), the terminal-swing valley just AFTER = heel-strike (HS). Each event is
    anchored to the LOCAL MINIMUM NEAREST the peak (HS = deep post-swing valley in
    the first half after the peak; TO = last local min before the peak, option B)
    so it does not jump between shallow stance minima. HS is the strong, low-jitter
    event; TO is intrinsically weaker (shallower gyro deflection). Returns
    ``(hs_times, to_times, peak_times)``. Validated in validation/compare_gait_shin."""
    h = 0.3 * np.percentile(gr, 95)
    pk, _ = find_peaks(gr, height=h, distance=int(0.6 * fs), prominence=h * 0.6)
    vl, _ = find_peaks(-gr, distance=int(0.12 * fs), prominence=30)  # local minima
    hs, to = [], []
    for i, p in enumerate(pk):
        b0 = pk[i + 1] if i + 1 < len(pk) else min(len(gr) - 1, int(p + 0.6 * fs))
        hs_hi = p + (b0 - p) // 2
        if hs_hi - p > 2:
            hs.append(tr[p + int(np.argmin(gr[p:hs_hi]))])   # HS = deep post-swing valley
        before = vl[vl < p]
        if len(before):
            to.append(tr[before[-1]])                        # TO = last local min before peak
    return np.array(sorted(hs)), np.array(sorted(to)), tr[pk]


# ── Freeze Index ──────────────────────────────────────────────────────────
def freeze_index(sig, fs, win=None, step=None):
    """Sliding-window FI on a 1-D signal (typically accel norm).
    ``win`` / ``step`` (seconds) override the module defaults (FI_WIN=4 s,
    FI_STEP=0.25 s). Use smaller win/step to resolve short FOG events.
    Returns (centers_s, FI, freeze_power)."""
    n = int(round((win or FI_WIN) * fs))
    step = int(round((step or FI_STEP) * fs))
    if len(sig) < n:
        return np.array([]), np.array([]), np.array([])
    freqs = np.fft.rfftfreq(n, 1.0 / fs)
    loco_m = (freqs >= FI_LOCO[0]) & (freqs < FI_LOCO[1])
    frz_m = (freqs >= FI_FREEZE[0]) & (freqs < FI_FREEZE[1])
    centers, fis, pwrs = [], [], []
    win = np.hanning(n)
    for s in range(0, len(sig) - n + 1, step):
        seg = sig[s:s + n]
        seg = (seg - seg.mean()) * win
        p = np.abs(np.fft.rfft(seg)) ** 2
        loco = p[loco_m].sum()
        frz = p[frz_m].sum()
        fis.append(frz / loco if loco > 1e-12 else 0.0)
        pwrs.append(frz)
        centers.append((s + n / 2.0) / fs)
    return np.asarray(centers), np.asarray(fis), np.asarray(pwrs)


def compute_fi_full(cfg):
    """FI over the full recording for every known-placement sensor (COMETA
    leg blocks declared in cometa_map + every WIMU device). Returns
    {sensor name: (t_centers_s, FI)}."""
    f, T0 = open_session(cfg)
    out = {}
    d_co = f["Cometa/WaveX_IMU/data"]
    t_co = f["Cometa/WaveX_IMU/timestamps"][:] - T0
    for (side, seg), blk in cfg["cometa_map"].items():
        acc, _ = cometa_block(d_co, blk)
        norm = np.sqrt((acc ** 2).sum(1))
        c, fi, _ = freeze_index(norm, COMETA_FS)
        out[f"COM_{side}_{seg}"] = (c + t_co[0], fi)
    for name, dev in cfg["wimu_map"].items():
        d, t = load_wimu(f, dev, T0)
        fs = 1.0 / np.median(np.diff(t))
        norm = np.sqrt((d[:, 1:4].astype(np.float64) ** 2).sum(1))
        # WIMU MK3 drops samples (hundreds of scattered ~1-frame gaps), so the
        # raw sample stream spans FEWER seconds at nominal fs than the real
        # recording. freeze_index times its windows by sample index / fs, which
        # would compress the FI trace ~180 s to the left and miss late FOGs.
        # Resample the norm onto a uniform real-time grid first so window
        # centres land on true timestamps (and the FFT bins stay valid).
        grid = np.arange(t[0], t[-1], 1.0 / fs)
        norm_u = np.interp(grid, t, norm)
        c, fi, _ = freeze_index(norm_u, fs)
        out[f"WIMU_{name}"] = (c + grid[0], fi)
    f.close()
    return out


# ── Separability metrics ──────────────────────────────────────────────────
def cohen_d_auc(fog, neg):
    """Cohen's d and AUC of FOG vs a negative sample."""
    if len(fog) < 2 or len(neg) < 2:
        return 0.0, 0.5
    sp = np.sqrt((fog.var(ddof=1) + neg.var(ddof=1)) / 2.0)
    d = (fog.mean() - neg.mean()) / sp if sp > 1e-9 else 0.0
    auc = (np.greater.outer(fog, neg).mean()
           + 0.5 * np.equal.outer(fog, neg).mean())
    return d, auc


def mask_to_intervals(times, mask):
    out, i, n = [], 0, len(mask)
    while i < n:
        if mask[i]:
            j = i
            while j + 1 < n and mask[j + 1]:
                j += 1
            out.append((times[i], times[j]))
            i = j + 1
        else:
            i += 1
    return out


# ── Plot helpers ──────────────────────────────────────────────────────────
def figures_dir(sid=None):
    """Output directory for plots. With ``sid`` given, returns
    ``figures/<sid>/`` (auto-created) so each subject's PNGs are grouped."""
    d = os.path.join(_HERE, "figures")
    if sid:
        d = os.path.join(d, sid)
    os.makedirs(d, exist_ok=True)
    return d


def draw_bands(ax, annots, ta, tb, skip_fog=False):
    """Draw EAF activity bands (and FOG band unless skip_fog) on ``ax``,
    clipped to [ta, tb] and shifted to time-in-window."""
    for sa, sb, ti, v in annots:
        if sb < ta or sa > tb:
            continue
        col, alpha, _ = band_style(ti, v)
        if col is None:
            continue
        if skip_fog and col == "red":
            continue
        ax.axvspan(max(sa, ta) - ta, min(sb, tb) - ta,
                   color=col, alpha=alpha, lw=0)


def legend_patches(include_fog=True):
    """matplotlib Patch list for the EAF band legend."""
    from matplotlib.patches import Patch
    return [Patch(facecolor=c, alpha=al, label=lb)
            for k, c, al, lb in BAND_STYLE if include_fog or k != "fog"]
