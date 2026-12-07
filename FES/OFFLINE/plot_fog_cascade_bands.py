"""FP-elimination cascade on the activity-band base.

Same four progressive AND-gates as `plot_fog_detector_bachlin_emg.py`
(D1 IMU-ratio -> D2 +IMU-energy -> D3 +small-step -> D4 +EMG-tremor), but each
panel is drawn on the EAF activity-band background (straight walking / turns /
narrow corridor / FOG), exactly like the per-sensor FI figure. This makes the
false positives VISIBLE: every detection that is NOT on the red FOG band is a
FP, and you watch them disappear over the turn / transition bands as each gate
is added. All four panels plot the SAME R_shin Freeze Index (linear, capped),
same band colours + legend, so only the overlaid detections change.

Detections: hatched magenta spans (identical colour in every panel).
True FOG: red band (from the EAF, comparison only -- never used to decide).
Per-panel counts: TP (detections touching a FOG) / FP (detections that do not).

Usage:
    python plot_fog_cascade_bands.py FOG002 narrow
"""
import argparse
import os
import sys

import h5py
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import core as C
from config import resolve
from plot_emg_ta import _emg_path
from plot_emg_fog_features import emg_freeze_index, SHIN_PAIRS
from plot_fog_detector_bachlin_emg import (
    _shin_acc, _rolling_var, _foot_swing,
    VAR_WIN, SWING_WIN, FI_WIN_IMU, FI_STEP_IMU, FI_PCT, P_PCT, S_PCT,
    NOISE_VAR_PCT, E_PCT, EMG_LOOKBACK, DET_MIN_DUR,
)

DET_COLOR = "magenta"          # same detection colour in every panel


def _compute(cfg):
    """Return t_fi, fi_imu, fi_thr and the four gate interval lists."""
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
    s_thr = np.percentile(swing_at_fi[moving], S_PCT) if moving.any() else 0.0
    p_floor = np.percentile(pwr_imu, P_PCT)

    # EMG TA (both sides), bilateral max, causal look-back.
    emg_path = _emg_path(cfg["sid"], cfg["task"])
    if not os.path.exists(emg_path):
        raise FileNotFoundError(emg_path)
    _, T0 = C.open_session(cfg)
    with h5py.File(emg_path, "r") as f:
        ts_e = f["ProcEMG/timestamps"][:] - T0
        fs_e = float(f["ProcEMG/data"].attrs.get("sfreq_hz", 2000.0))
        rect_R = np.abs(f["ProcEMG/data"][:, SHIN_PAIRS["R"][0]].astype(np.float64))
        rect_L = np.abs(f["ProcEMG/data"][:, SHIN_PAIRS["L"][0]].astype(np.float64))
    cR, fiR = emg_freeze_index(rect_R, fs_e)
    cL, fiL = emg_freeze_index(rect_L, fs_e)
    t_emg = cR + ts_e[0]
    fi_emg_max = np.maximum(np.interp(t_fi, t_emg, fiR, left=0.0, right=0.0),
                            np.interp(t_fi, t_emg, fiL, left=0.0, right=0.0))
    e_thr = np.percentile(fi_emg_max[moving], E_PCT) if moving.any() else np.inf

    d1 = fi_imu > fi_thr
    d2 = d1 & (pwr_imu > p_floor)
    d3 = d2 & (swing_at_fi < s_thr)
    emg_fired = fi_emg_max > e_thr
    dt_fi = float(np.median(np.diff(t_fi)))
    k_back = max(1, int(round(EMG_LOOKBACK / dt_fi)))
    emg_recent = np.zeros_like(emg_fired)
    for k in np.where(emg_fired)[0]:
        emg_recent[k:min(len(emg_fired), k + k_back + 1)] = True
    d4 = d3 & emg_recent

    def intervals(mask):
        return [(a, b) for a, b in C.mask_to_intervals(t_fi, mask)
                if b - a >= DET_MIN_DUR]

    return (t_fi, fi_imu, fi_thr,
            [intervals(d1), intervals(d2), intervals(d3), intervals(d4)])


def _tp_fp(ivs, fog):
    """Split detected intervals into TP (overlaps any FOG) and FP counts."""
    tp = sum(any(a <= fb and b >= fa for fa, fb in fog) for a, b in ivs)
    return tp, len(ivs) - tp


def main(sid, task):
    cfg = resolve(sid, task)
    annots = C.parse_eaf(cfg["eaf_path"]) if os.path.exists(cfg["eaf_path"]) else []
    fog = C.fog_spans(annots)
    t_fi, fi, fi_thr, gates = _compute(cfg)

    t0, t1 = float(t_fi[0]), float(t_fi[-1])
    # Linear cap like the per-sensor FI figure so the walking baseline, the
    # threshold and the FOG rise are all legible (tall spikes clipped).
    cap = max(fi_thr * 4, np.nanpercentile(fi, 93) * 1.3, 1.0)

    titles = ("D1 — IMU FI > thr (Bachlin ratio)",
              "D2 — D1 + freeze_power > P_floor (Bachlin energy)",
              "D3 — D2 + foot_swing < S_thr (small step)",
              f"D4 — D3 + EMG_FI in [t-{EMG_LOOKBACK:.0f}s, t]  ←  HYBRID FINAL")

    fig, axs = plt.subplots(4, 1, figsize=(15, 10), sharex=True)
    for ax, title, ivs in zip(axs, titles, gates):
        C.draw_bands(ax, annots, 0.0, t1 + 10)            # activity + FOG bands
        ax.plot(t_fi, fi, lw=0.7, color="0.15")
        ax.axhline(fi_thr, color="crimson", lw=1.0, ls="--",
                   label=f"thr={fi_thr:.2f}")
        for k, (a, b) in enumerate(ivs):
            ax.axvspan(a, b, facecolor="none", edgecolor=DET_COLOR,
                       hatch="////", lw=0.0,
                       label="detected" if k == 0 else None)
        tp, fp = _tp_fp(ivs, fog)
        n_clip = int((fi > cap).sum())
        ax.text(0.006, 0.90, f"TP {tp} / FP {fp}", transform=ax.transAxes,
                ha="left", va="top", fontsize=9, fontweight="bold",
                color="darkgreen" if fp == 0 else "crimson")
        if n_clip:
            ax.text(0.006, 0.70, f"↑{n_clip} clipped", transform=ax.transAxes,
                    ha="left", va="top", fontsize=6.5, color="0.5")
        ax.set_ylim(0, cap)
        ax.set_ylabel("FI (R_shin)", fontsize=8)
        ax.set_title(title, fontsize=10, loc="left")
        ax.grid(alpha=0.25)
        ax.legend(loc="upper right", fontsize=7)
    axs[-1].set_xlim(t0, t1)
    axs[-1].set_xlabel("time from recording start (s)", fontsize=9)

    handles = C.legend_patches() + [
        Patch(facecolor="none", edgecolor="crimson", ls="--", label="FI threshold"),
        Patch(facecolor="none", edgecolor=DET_COLOR, hatch="////", label="detected")]
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, -0.01),
               ncol=9, fontsize=7.5)
    fig.suptitle(f"{sid} {task} — FOG detector cascade on activity bands "
                 f"(FP shrink as each gate is added; detections = magenta)",
                 y=0.998, fontsize=12)
    fig.tight_layout(rect=(0, 0.03, 1, 0.98))
    p = os.path.join(C.figures_dir(sid), f"{sid}_{task}_cascade_bands.png")
    fig.savefig(p, dpi=120)
    plt.close(fig)
    for title, ivs in zip(titles, gates):
        tp, fp = _tp_fp(ivs, fog)
        print(f"   {title[:24]:24s}  fires={len(ivs):2d}  TP={tp}  FP={fp}")
    print("saved", p)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("subject")
    ap.add_argument("task")
    a = ap.parse_args()
    main(a.subject, a.task)
