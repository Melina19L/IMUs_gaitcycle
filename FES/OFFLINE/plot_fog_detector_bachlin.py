"""=== FINAL OPERATIONAL FOG DETECTOR ===

Bachlin two-criterion + foot-swing filter. This is the recommended detector
after empirical evaluation on FOG002 / FOG004 / FOG005 / FOG006 / FOG010.

Compared to the exploratory companions (freezepower, festination, combined),
this one gives the best precision/recall trade-off for clinical use:
  * ~60-90 % TP on classical akinetic + tremor FOG
  * ~0.2-0.5 FP/min (in line with Bachlin 2010)
  * 0 FP on PD subjects without annotated FOG (FOG005)

Three progressive filters, all from ONE COMETA shank accelerometer + the
right-foot WIMU; no EAF in the decision (annotation-free):

  D1 - FI ratio          FI > FI_thr                # high-freq / low-freq ratio
  D2 - D1 + power gate   AND freeze_power > P_floor # motion-energy filter
  D3 - D2 + swing gate   AND foot_swing < S_thr     # foot-oscillation filter

KEY PHYSICS (D2). Voluntary pause and akinetic FOG both inflate the FI ratio
because the locomotor band (0.5-3 Hz) collapses. The discriminator is the
ABSOLUTE freeze-band power (3-8 Hz) i.e. the numerator:
  * voluntary pause: numerator collapses to sensor noise -> rejected
  * FOG with tremor: numerator stays elevated (3-8 Hz tremor) -> kept
This is Bachlin 2010's two-criterion rule. P_floor is set to a LOW percentile
of recording-wide freeze_power so it sits just above the noise floor (not
above walking median -- walking already fails D1).

D3 (foot oscillation filter): rolling std of the right-foot WIMU sagittal
angular velocity. Walking ~ large oscillation; FOG ~ small irregular shaking.

All thresholds: percentiles of the WHOLE recording (annotation-free).
EAF FOG bands are drawn in red ONLY for comparison; never used in the decision.
Default acc sensor = COM_R_shin (best per the ranking analysis).

Usage:
    python3 plot_fog_detector_bachlin.py FOG002 narrow          # whole task (default)
    python3 plot_fog_detector_bachlin.py FOG002 narrow 8        # only repetition 8
    python3 plot_fog_detector_bachlin.py FOG006 narrow --sensor COM_R_shin
"""
import argparse
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import core as C
from config import resolve


VAR_WIN = 2.0             # s, rolling variance window (used only to flag the
                          # "moving" subset of the recording for FI_thr stats)
SWING_WIN = 3.0           # s, rolling window for foot-swing amplitude
FI_PCT = 97.0             # FI threshold = this percentile of FI on moving subset
P_PCT = 20.0              # freeze-band power floor = this percentile (low) of
                          # recording-wide freeze_power -> just above noise
S_PCT = 30.0              # foot-swing floor = below this percentile of swing = "small"
NOISE_VAR_PCT = 30.0      # acc-variance percentile defining "moving" subset
                          # (used only to build FI_thr robust to idle FI spikes;
                          # higher = stricter "moving" definition for the stats)
DET_MIN_DUR = 1.0         # s, ignore detections shorter than this


def _sensor_acc(cfg, sensor):
    """Return (acc_norm, t, fs) for a sensor name like COM_R_shin or
    WIMU_R_foot. Acc-norm is the magnitude of the 3-axis accelerometer
    (COMETA: gravity included; WIMU: free-accel)."""
    f, T0 = C.open_session(cfg)
    if sensor.startswith("COM_"):
        side_seg = sensor.replace("COM_", "")
        side, seg = side_seg.split("_")
        blk = cfg["cometa_map"][(side, seg)]
        d_co = f["Cometa/WaveX_IMU/data"]
        t = f["Cometa/WaveX_IMU/timestamps"][:] - T0
        acc, _ = C.cometa_block(d_co, blk)
        f.close()
        return np.sqrt((acc ** 2).sum(1)), t, C.COMETA_FS
    if sensor.startswith("WIMU_"):
        name = sensor.replace("WIMU_", "")
        dev = cfg["wimu_map"][name]
        d, t = C.load_wimu(f, dev, T0)
        f.close()
        norm = np.sqrt((d[:, 1:4].astype(np.float64) ** 2).sum(1))
        return norm, t, 1.0 / np.median(np.diff(t))
    raise ValueError(f"unknown sensor {sensor!r}")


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


def _foot_signal(cfg):
    """Right-foot WIMU: returns (gy, t_foot, hs_times). gy = sagittal
    angular velocity reconstructed from the quaternion; hs_times = Method-1
    heel-strike events (used only to find the calibration block)."""
    f, T0 = C.open_session(cfg)
    dev = cfg["wimu_map"]["R_foot"]
    d, t = C.load_wimu(f, dev, T0)
    f.close()
    gy = C.foot_gyro_y(d[:, 4:8], t)
    fs = 1.0 / np.median(np.diff(t))
    g = C.detect_gait(gy, t, fs)
    return gy, t, g["t_hs"]


def main(sid, task, rep_idx="full", sensor="COM_R_shin",
         fi_pct=FI_PCT, p_pct=P_PCT, s_pct=S_PCT,
         fi_win=None, fi_step=None):
    cfg = resolve(sid, task)
    annots = C.parse_eaf(cfg["eaf_path"]) if os.path.exists(cfg["eaf_path"]) else []
    fog = C.fog_spans(annots)

    f, T0 = C.open_session(cfg)
    reps = C.parse_reps(f, T0)
    f.close()
    if rep_idx == "full":
        ta, tb, lab = 0.0, max(r[2] for r in reps) if reps else 1e9, "full task"
    else:
        rep_idx = int(rep_idx)
        if rep_idx < 0 or rep_idx >= len(reps):
            raise IndexError(f"rep_idx {rep_idx} out of range "
                             f"(have {len(reps)} reps)")
        lab, ta, tb = reps[rep_idx]

    # ---- raw signals -------------------------------------------------------
    acc_norm, t_acc, fs_acc = _sensor_acc(cfg, sensor)
    var = _rolling_var(acc_norm, fs_acc, VAR_WIN)
    c, fi, pwr = C.freeze_index(acc_norm, fs_acc, win=fi_win, step=fi_step)
    t_fi = c + t_acc[0]
    gy_foot, t_foot, hs_times = _foot_signal(cfg)
    fs_foot = 1.0 / np.median(np.diff(t_foot))
    swing = np.sqrt(np.clip(_rolling_var(gy_foot, fs_foot, SWING_WIN), 0.0, None))

    # ---- thresholds (annotation-free) --------------------------------------
    # Build FI_thr and S_thr only on "moving" samples (var above noise) so the
    # idle FI artifact (loco band -> 0 inflates ratio) cannot poison the FI
    # percentile. The motion mask is NOT used as a detection gate -- the gate
    # is freeze_power, which is the right discriminator (numerator of FI: if
    # real tremor it is high, if voluntary pause it is just noise).
    var_at_fi = np.interp(t_fi, t_acc, var)
    swing_at_fi = np.interp(t_fi, t_foot, swing)
    v_noise = np.percentile(var, NOISE_VAR_PCT)
    moving = var_at_fi > v_noise
    fi_thr = np.percentile(fi[moving], fi_pct) if moving.any() else np.inf
    s_thr = np.percentile(swing_at_fi[moving], s_pct) if moving.any() else 0.0
    # P_floor = LOW percentile of recording freeze_power = just above sensor
    # noise (not above walking median -- walking already fails D1 by low FI).
    p_floor = np.percentile(pwr, p_pct)

    d1 = fi > fi_thr
    d2 = d1 & (pwr > p_floor)
    d3 = d2 & (swing_at_fi < s_thr)

    def intervals(mask):
        return [(a, b) for a, b in C.mask_to_intervals(t_fi, mask)
                if b - a >= DET_MIN_DUR]

    i1_, i2_, i3_ = intervals(d1), intervals(d2), intervals(d3)
    print(f"[{sid} {task} {lab}] sensor={sensor}")
    print(f"   thresholds (whole-recording percentiles, no annotations):")
    print(f"   FI_thr ({fi_pct}-pct of moving)        = {fi_thr:.2f}")
    print(f"   P_floor ({p_pct}-pct of freeze_power)   = {p_floor:.2g}")
    print(f"   S_thr  ({s_pct}-pct swing of moving)   = {s_thr:.0f} deg/s")
    def _ivs(ivs):
        return [(round(a, 1), round(b, 1)) for a, b in ivs]
    print(f"   D1 ({len(i1_)} fires): {_ivs(i1_)}")
    print(f"   D2 ({len(i2_)} fires): {_ivs(i2_)}")
    print(f"   D3 ({len(i3_)} fires): {_ivs(i3_)}")
    print(f"   true FOG: {[(round(a,1),round(b,1)) for a,b in fog]}")
    for fa, fb in fog:
        m_in = (t_fi >= fa) & (t_fi <= fb)
        if not m_in.any():
            continue
        print(f"   [FOG {fa:.1f}-{fb:.1f}]  "
              f"FI max={fi[m_in].max():.2f}  "
              f"P max={pwr[m_in].max():.2g}  "
              f"swing min={swing_at_fi[m_in].min():.0f} deg/s")

    # ---- plot --------------------------------------------------------------
    m = (t_fi >= ta) & (t_fi <= tb)
    t_plot = t_fi[m] - ta
    fi_plot = fi[m]

    fig, axs = plt.subplots(3, 1, figsize=(13, 9), sharex=True)
    labels = ((f"D1 - FI > {fi_thr:.2f}", i1_),
              (f"D2 - D1 + freeze_power > {p_floor:.1e} (Bachlin)", i2_),
              (f"D3 - D2 + foot-swing < {s_thr:.0f} deg/s  <- FINAL", i3_))
    for ax, (title, ivs) in zip(axs, labels):
        C.draw_bands(ax, annots, ta, tb)              # activity + FOG (red) bands
        ax.plot(t_plot, fi_plot, color="C0", lw=0.9)
        ax.axhline(fi_thr, color="C3", ls="--", lw=1.0, label=f"FI thr={fi_thr:.2f}")
        for a, b in ivs:                              # detection, magenta hatch
            if b < ta or a > tb:
                continue
            ax.axvspan(max(a, ta) - ta, min(b, tb) - ta, facecolor="none",
                       edgecolor="magenta", hatch="///", lw=0.0,
                       label="detected" if (a, b) == ivs[0] else None)
        ax.set_yscale("log")
        ax.set_ylabel(f"FI ({sensor})", fontsize=8)
        ax.set_title(title, fontsize=10, loc="left")
        ax.grid(alpha=0.3, which="both")
        ax.legend(loc="upper right", fontsize=7)
    axs[-1].set_xlabel("time in window (s)")
    fig.legend(handles=C.legend_patches(), loc="lower center", ncol=8, fontsize=6.5,
               bbox_to_anchor=(0.5, -0.01))
    fig.suptitle(f"{sid} {task} {lab} - Bachlin + foot-swing FOG detector (FINAL)  "
                 f"(FI {fi_pct}-pct, P {p_pct}-pct, swing {s_pct}-pct of recording)",
                 y=0.995)
    w_tag = f"_W{int((fi_win or C.FI_WIN)*10)}S{int((fi_step or C.FI_STEP)*100)}"
    p = os.path.join(C.figures_dir(sid),
                     f"{sid}_{task}_rep{rep_idx}_bachlin_"
                     f"FI{int(fi_pct*10)}_P{int(p_pct*10)}_S{int(s_pct*10)}"
                     f"{w_tag}.png")
    fig.tight_layout(rect=(0, 0.03, 1, 0.97))
    fig.savefig(p, dpi=120)
    plt.close(fig)
    print("saved", p)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("subject")
    ap.add_argument("task")
    ap.add_argument("rep_idx", nargs="?", default="full",
                    help="repetition index (0-based) or 'full' (default: full task)")
    ap.add_argument("--sensor", default="COM_R_shin",
                    help="acc sensor name (default COM_R_shin)")
    ap.add_argument("--fi-pct", type=float, default=FI_PCT,
                    help=f"FI threshold percentile (default {FI_PCT})")
    ap.add_argument("--p-pct", type=float, default=P_PCT,
                    help=f"freeze-power floor percentile (default {P_PCT})")
    ap.add_argument("--s-pct", type=float, default=S_PCT,
                    help=f"foot-swing ceiling percentile (default {S_PCT})")
    ap.add_argument("--fi-win", type=float, default=None,
                    help="FI window length in s (default 4.0)")
    ap.add_argument("--fi-step", type=float, default=None,
                    help="FI hop in s (default 0.25)")
    a = ap.parse_args()
    main(a.subject, a.task, a.rep_idx, sensor=a.sensor,
         fi_pct=a.fi_pct, p_pct=a.p_pct, s_pct=a.s_pct,
         fi_win=a.fi_win, fi_step=a.fi_step)
