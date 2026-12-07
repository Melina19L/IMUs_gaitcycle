"""=== HYBRID IMU + EMG FOG DETECTOR (AND-gated) ===

Final clinical detector for tremor-type FOG. Extends `plot_fog_detector_bachlin.py`
by adding a fourth AND-gate built on EMG Freeze Index of the Tibialis
Anterior muscle, bilateral (the max of R_TA and L_TA covers the side-
dominant variability across subjects).

Four progressive gates, all AND-ed in order:

  D1 - IMU FI ratio       IMU_FI > FI_thr
  D2 - D1 + IMU energy    AND freeze_power_IMU > P_floor       (Bachlin)
  D3 - D2 + foot swing    AND foot_swing < S_thr               (small step)
  D4 - D3 + EMG FI        AND max(R_TA, L_TA) EMG_FI > E_thr   (electrical tremor)

D4 rejects FP where the IMU sees rotational artifact (turn, foot drag) but
the muscle electrical activity does NOT show 3-8 Hz tremor power. True FOG
with tremor has BOTH (mechanical + electrical) -> survives all four gates.

Limit: festinatory FOG -- steps at 2-3 Hz inflate the locomotor band of
BOTH the IMU and EMG Freeze Index, so both ratios stay low. Not detectable
by ratio-based features alone, regardless of sensor modality.

All thresholds are percentiles of the WHOLE recording (annotation-free).
EAF FOG bands drawn in red ONLY for comparison; never used in the decision.

Usage:
    python plot_fog_detector_bachlin_emg.py FOG002 narrow
    python plot_fog_detector_bachlin_emg.py FOG010 circuit8
"""
import argparse
import os
import sys

import h5py
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import core as C
from config import resolve
from plot_emg_ta import _emg_path
from plot_emg_fog_features import emg_freeze_index, SHIN_PAIRS

# ---- thresholds (percentiles of the whole recording) ----------------------
VAR_WIN = 2.0
SWING_WIN = 3.0
FI_WIN_IMU = 2.0
FI_STEP_IMU = 0.10
FI_PCT = 97.0       # IMU FI ratio threshold percentile
P_PCT = 20.0        # IMU freeze_power floor percentile (low -> above noise)
S_PCT = 30.0        # foot-swing ceiling percentile
NOISE_VAR_PCT = 30.0
E_PCT = 85.0        # EMG FI threshold percentile of "moving" EMG_FI
EMG_LOOKBACK = 3.0  # s, CAUSAL look-back: EMG_FI must have fired somewhere in
                    # [t - EMG_LOOKBACK, t] to confirm the IMU alarm at t.
                    # Past-only -> real-time friendly (no future leakage).
                    # Physiology: muscle tetany precedes the mechanical signal.
DET_MIN_DUR = 1.0


def _shin_acc(cfg):
    """COM_R_shin accelerometer norm (Bachlin sensor)."""
    f, T0 = C.open_session(cfg)
    blk = cfg["cometa_map"][("R", "shin")]
    d_co = f["Cometa/WaveX_IMU/data"]
    t = f["Cometa/WaveX_IMU/timestamps"][:] - T0
    acc, _ = C.cometa_block(d_co, blk)
    f.close()
    return np.sqrt((acc ** 2).sum(1)), t, C.COMETA_FS


def _rolling_var(sig, fs, win_s):
    n = max(3, int(round(win_s * fs)))
    if n >= len(sig):
        return np.full_like(sig, sig.var())
    c = np.cumsum(np.insert(sig, 0, 0.0))
    cs = np.cumsum(np.insert(sig ** 2, 0, 0.0))
    s = (c[n:] - c[:-n]) / n
    s2 = (cs[n:] - cs[:-n]) / n
    var = s2 - s ** 2
    pad = (len(sig) - len(var)) // 2
    return np.pad(var, (pad, len(sig) - len(var) - pad), mode="edge")


def _foot_swing(cfg):
    f, T0 = C.open_session(cfg)
    dev = cfg["wimu_map"]["R_foot"]
    d, t = C.load_wimu(f, dev, T0)
    f.close()
    gy = C.foot_gyro_y(d[:, 4:8], t)
    fs = 1.0 / np.median(np.diff(t))
    return np.sqrt(np.clip(_rolling_var(gy, fs, SWING_WIN), 0.0, None)), t


def main(sid, task):
    cfg = resolve(sid, task)
    annots = C.parse_eaf(cfg["eaf_path"]) if os.path.exists(cfg["eaf_path"]) else []
    fog = C.fog_spans(annots)

    # ---- IMU signals (Bachlin pipeline) ----------------------------------
    acc_norm, t_acc, fs_acc = _shin_acc(cfg)
    var = _rolling_var(acc_norm, fs_acc, VAR_WIN)
    c, fi_imu, pwr_imu = C.freeze_index(acc_norm, fs_acc,
                                        win=FI_WIN_IMU, step=FI_STEP_IMU)
    t_fi = c + t_acc[0]
    swing, t_foot = _foot_swing(cfg)
    var_at_fi = np.interp(t_fi, t_acc, var)
    swing_at_fi = np.interp(t_fi, t_foot, swing)

    v_noise = np.percentile(var, NOISE_VAR_PCT)
    moving = var_at_fi > v_noise
    fi_thr = np.percentile(fi_imu[moving], FI_PCT) if moving.any() else np.inf
    s_thr = (np.percentile(swing_at_fi[moving], S_PCT)
             if moving.any() else 0.0)
    p_floor = np.percentile(pwr_imu, P_PCT)

    # ---- EMG signals (TA shin, both sides) -------------------------------
    emg_path = _emg_path(sid, task)
    if not os.path.exists(emg_path):
        raise FileNotFoundError(emg_path)
    f_main, T0 = C.open_session(cfg)
    f_main.close()
    with h5py.File(emg_path, "r") as f:
        ts_e = f["ProcEMG/timestamps"][:] - T0
        fs_e = float(f["ProcEMG/data"].attrs.get("sfreq_hz", 2000.0))
        rect_R = np.abs(f["ProcEMG/data"][:, SHIN_PAIRS["R"][0]].astype(np.float64))
        rect_L = np.abs(f["ProcEMG/data"][:, SHIN_PAIRS["L"][0]].astype(np.float64))
    cR, fiR = emg_freeze_index(rect_R, fs_e)
    cL, fiL = emg_freeze_index(rect_L, fs_e)
    t_emg = cR + ts_e[0]

    # Resample EMG_FI onto the IMU FI time grid; take max(R,L) as bilateral.
    fi_emg_R = np.interp(t_fi, t_emg, fiR, left=0.0, right=0.0)
    fi_emg_L = np.interp(t_fi, t_emg, fiL, left=0.0, right=0.0)
    fi_emg_max = np.maximum(fi_emg_R, fi_emg_L)
    e_thr = np.percentile(fi_emg_max[moving], E_PCT) if moving.any() else np.inf

    # ---- decision rule ---------------------------------------------------
    d1 = fi_imu > fi_thr
    d2 = d1 & (pwr_imu > p_floor)
    d3 = d2 & (swing_at_fi < s_thr)
    # D4 uses a CAUSAL look-back: EMG_FI must have exceeded the threshold
    # somewhere in [t - EMG_LOOKBACK, t]. Past-only -> real-time friendly,
    # no future leakage; consistent with the physiology of motor unit
    # recruitment preceding the IMU-visible signal during akinetic FOG.
    emg_fired = fi_emg_max > e_thr
    dt_fi = float(np.median(np.diff(t_fi)))
    k_back = max(1, int(round(EMG_LOOKBACK / dt_fi)))
    emg_recent = np.zeros_like(emg_fired)
    idx = np.where(emg_fired)[0]
    for k in idx:
        hi = min(len(emg_fired), k + k_back + 1)
        emg_recent[k:hi] = True            # EMG fire at k -> assert for [k, k+L]
    d4 = d3 & emg_recent

    def intervals(mask):
        return [(a, b) for a, b in C.mask_to_intervals(t_fi, mask)
                if b - a >= DET_MIN_DUR]

    i1, i2, i3, i4 = intervals(d1), intervals(d2), intervals(d3), intervals(d4)

    print(f"[{sid} {task}] hybrid IMU+EMG detector")
    print(f"   IMU: FI_thr={fi_thr:.2f}  P_floor={p_floor:.2g}  "
          f"S_thr={s_thr:.0f} deg/s")
    print(f"   EMG: E_thr ({E_PCT}-pct of moving max(R_TA,L_TA) EMG_FI) = {e_thr:.2f}  "
          f"causal look-back = {EMG_LOOKBACK}s (real-time friendly)")
    def _ivs(ivs):
        return [(round(a, 1), round(b, 1)) for a, b in ivs]
    print(f"   D1 ({len(i1)} fires): {_ivs(i1)}")
    print(f"   D2 ({len(i2)} fires): {_ivs(i2)}")
    print(f"   D3 ({len(i3)} fires): {_ivs(i3)}")
    print(f"   D4 ({len(i4)} fires)  <- FINAL: {_ivs(i4)}")
    print(f"   true FOG: {[(round(a,1),round(b,1)) for a,b in fog]}")

    # ---- plot --------------------------------------------------------------
    fig, axs = plt.subplots(4, 1, figsize=(13, 11), sharex=True)
    rows = (
        ("D1 - IMU FI > thr (Bachlin ratio)", fi_imu, "FI (R_shin)",
         "log", fi_thr, i1, "magenta"),
        ("D2 - D1 + freeze_power > P_floor (Bachlin energy)", fi_imu,
         "FI (R_shin)", "log", fi_thr, i2, "darkorange"),
        ("D3 - D2 + foot_swing < S_thr (small step)", fi_imu,
         "FI (R_shin)", "log", fi_thr, i3, "purple"),
        (f"D4 - D3 + EMG_FI > E_thr in [t-{EMG_LOOKBACK:.0f}s, t] (causal)  "
         "<- HYBRID FINAL (real-time)",
         fi_emg_max, "max(R_TA,L_TA) EMG_FI", "log", e_thr, i4, "darkgreen"),
    )
    for ax, (title, y, ylabel, scale, thr, ivs, col) in zip(axs, rows):
        ax.plot(t_fi, np.clip(y, 0.05, None), color="C0", lw=0.6)
        ax.axhline(thr, color="C3", ls="--", lw=1.0, label=f"thr={thr:.2f}")
        for a, b in fog:
            ax.axvspan(a, b, color="red", alpha=0.30, lw=0,
                       label="true FOG" if (a, b) == fog[0] else None)
        for a, b in ivs:
            ax.axvspan(a, b, facecolor="none", edgecolor=col,
                       hatch="///", lw=0.0,
                       label="detected" if (a, b) == ivs[0] else None)
        if scale == "log":
            ax.set_yscale("log")
        ax.set_ylabel(ylabel, fontsize=9)
        ax.set_title(title, fontsize=10, loc="left")
        ax.grid(alpha=0.3, which="both")
        ax.legend(loc="upper right", fontsize=7)
    axs[-1].set_xlabel("time (s)")
    fig.suptitle(f"{sid} {task} - HYBRID IMU + EMG FOG detector "
                 f"(D4 final)", y=0.995)
    p = os.path.join(C.figures_dir(sid),
                     f"{sid}_{task}_bachlin_emg_FI{int(FI_PCT*10)}_"
                     f"P{int(P_PCT*10)}_E{int(E_PCT*10)}_"
                     f"LB{int(EMG_LOOKBACK*10)}.png")
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(p, dpi=120)
    plt.close(fig)
    print("saved", p)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("subject")
    ap.add_argument("task")
    a = ap.parse_args()
    main(a.subject, a.task)
