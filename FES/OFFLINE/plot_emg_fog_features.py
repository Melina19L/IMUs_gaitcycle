"""Two EMG-derived FOG features computed from the shin muscle pair (Tibialis
Anterior + Gastrocnemius Medialis, on each side).

Motivation: the single-muscle envelope of TA is not a robust FOG marker on
this dataset (some subjects hypoactive, some hyperactive, some flat). Two
features that combine agonist (TA) + antagonist (GAS) muscles may capture
the FOG signature more universally:

  1. CO-CONTRACTION INDEX (CCI):
     CCI(t) = 2 * min(env_TA, env_GAS) / (env_TA + env_GAS),  range [0, 1]
     Higher = more simultaneous activation. Walking has reciprocal alternation
     -> low CCI. Akinetic FOG often shows co-contraction -> high CCI.

  2. EMG FREEZE INDEX:
     Same FI ratio used on accelerometers but applied to the rectified EMG of
     the TA (FFT window 4 s, FI = power(3-8 Hz) / power(0.5-3 Hz)). Captures
     tremor-frequency oscillation in the muscle activity even when the limb
     barely moves (electrical tetany).

For each side and each feature: Cohen's d / AUC of FOG vs whole task and FOG
vs turn-only. EAF FOG bands in red.

Usage:
    python plot_emg_fog_features.py FOG002 narrow
    python plot_emg_fog_features.py FOG006 circuit8
"""
import argparse
import os
import sys

import h5py
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.signal import butter, filtfilt

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import core as C
from config import resolve
from plot_emg_ta import _emg_path, linear_envelope, ENV_LP

FOG_GUARD = 2.0
SHIN_PAIRS = {                       # (TA channel, GAS channel)
    "R": (2, 6),
    "L": (3, 7),
}
FI_WIN_EMG = 4.0                     # s, FFT window for EMG Freeze Index
FI_STEP_EMG = 0.25                   # s, hop


def emg_freeze_index(emg_rect, fs, win=FI_WIN_EMG, step=FI_STEP_EMG):
    """FI on the rectified EMG signal. Identical math to core.freeze_index but
    on the (already-rectified) EMG envelope-like signal. Returns
    (centers_s, FI). Centers are in seconds from the EMG t[0]."""
    n = int(round(win * fs))
    h = int(round(step * fs))
    if len(emg_rect) < n:
        return np.array([]), np.array([])
    freqs = np.fft.rfftfreq(n, 1.0 / fs)
    loco = (freqs >= C.FI_LOCO[0]) & (freqs < C.FI_LOCO[1])
    frz = (freqs >= C.FI_FREEZE[0]) & (freqs < C.FI_FREEZE[1])
    wn = np.hanning(n)
    centers, fis = [], []
    for s in range(0, len(emg_rect) - n + 1, h):
        seg = emg_rect[s:s + n]
        seg = (seg - seg.mean()) * wn
        p = np.abs(np.fft.rfft(seg)) ** 2
        lo = p[loco].sum()
        fr = p[frz].sum()
        fis.append(fr / lo if lo > 1e-12 else 0.0)
        centers.append((s + n / 2.0) / fs)
    return np.asarray(centers), np.asarray(fis)


def main(sid, task):
    cfg = resolve(sid, task)
    emg_path = _emg_path(sid, task)
    if not os.path.exists(emg_path):
        raise FileNotFoundError(emg_path)
    annots = C.parse_eaf(cfg["eaf_path"]) if os.path.exists(cfg["eaf_path"]) else []
    fog = C.fog_spans(annots)
    task_neg = C.task_spans(annots)
    turn = C.turn_spans(annots)
    guard = [(a - FOG_GUARD, b + FOG_GUARD) for a, b in fog]

    f_main, T0 = C.open_session(cfg)
    f_main.close()

    with h5py.File(emg_path, "r") as f:
        ts = f["ProcEMG/timestamps"][:] - T0
        fs = float(f["ProcEMG/data"].attrs.get("sfreq_hz", 2000.0))
        data = f["ProcEMG/data"][:].astype(np.float64)

    cci = {}        # side -> (t, CCI)
    emg_fi = {}     # side -> (t_centers, FI)
    rows = []
    for side, (ch_ta, ch_gas) in SHIN_PAIRS.items():
        env_ta = linear_envelope(data[:, ch_ta], fs, ENV_LP)
        env_gas = linear_envelope(data[:, ch_gas], fs, ENV_LP)
        cci_t = 2.0 * np.minimum(env_ta, env_gas) / (env_ta + env_gas + 1e-9)
        cci[side] = (ts, cci_t)

        rect_ta = np.abs(data[:, ch_ta])
        c, fi = emg_freeze_index(rect_ta, fs)
        emg_fi[side] = (c + ts[0], fi)

    print(f"[{sid} {task}] EMG features  fs={fs:.0f}Hz  "
          f"{len(fog)} FOG / {len(turn)} turn / {len(task_neg)} task spans")

    def _stats(sig_t, sig):
        m_fog = C.spans_mask(sig_t, fog)
        m_neg = C.spans_mask(sig_t, task_neg) & ~C.spans_mask(sig_t, guard)
        m_turn = C.spans_mask(sig_t, turn) & ~C.spans_mask(sig_t, guard)
        d_t, auc_t = C.cohen_d_auc(sig[m_fog], sig[m_neg])
        d_u, auc_u = C.cohen_d_auc(sig[m_fog], sig[m_turn])
        return d_t, auc_t, d_u, auc_u

    for side in ("R", "L"):
        t_c, c = cci[side]
        d_t, a_t, d_u, a_u = _stats(t_c, c)
        rows.append((f"{side}_CCI", d_t, a_t, d_u, a_u))
        print(f"   {side}_CCI       d_task={d_t:+.2f} AUC={a_t:.2f}   "
              f"d_turn={d_u:+.2f} AUC={a_u:.2f}")

    for side in ("R", "L"):
        t_f, f = emg_fi[side]
        d_t, a_t, d_u, a_u = _stats(t_f, f)
        rows.append((f"{side}_EMG_FI", d_t, a_t, d_u, a_u))
        print(f"   {side}_EMG_FI    d_task={d_t:+.2f} AUC={a_t:.2f}   "
              f"d_turn={d_u:+.2f} AUC={a_u:.2f}")

    # ---- plot --------------------------------------------------------------
    fig, axs = plt.subplots(4, 1, figsize=(13, 11), sharex=True)
    panels = [
        (axs[0], "R_CCI (TA vs Gastroc)", cci["R"], "linear"),
        (axs[1], "L_CCI (TA vs Gastroc)", cci["L"], "linear"),
        (axs[2], "R_EMG_FI on TA  (3-8Hz / 0.5-3Hz)", emg_fi["R"], "log"),
        (axs[3], "L_EMG_FI on TA  (3-8Hz / 0.5-3Hz)", emg_fi["L"], "log"),
    ]
    for ax, title, (tx, y), scale in panels:
        ax.plot(tx, y, color="C0", lw=0.5)
        for a, b in fog:
            ax.axvspan(a, b, color="red", alpha=0.30, lw=0,
                       label="true FOG" if (a, b) == fog[0] else None)
        for a, b in turn:
            ax.axvspan(a, b, color="orange", alpha=0.10, lw=0,
                       label="turn" if (a, b) == turn[0] else None)
        ax.set_title(title, fontsize=10, loc="left")
        ax.grid(alpha=0.3)
        ax.legend(loc="upper right", fontsize=8)
        if scale == "log" and len(y) and y.max() > 0:
            ax.set_yscale("log")
            ax.set_ylim(max(1e-2, np.percentile(y[y > 0], 5)),
                        np.percentile(y, 99.9) * 1.5)
    axs[-1].set_xlabel("time (s)")
    name_map = {r[0]: r for r in rows}
    fig.suptitle(
        f"{sid} {task} - EMG shin features  "
        f"R_CCI d_turn={name_map['R_CCI'][3]:+.2f} (AUC {name_map['R_CCI'][4]:.2f}) | "
        f"L_CCI d_turn={name_map['L_CCI'][3]:+.2f} (AUC {name_map['L_CCI'][4]:.2f}) | "
        f"R_EMG_FI d_turn={name_map['R_EMG_FI'][3]:+.2f} (AUC {name_map['R_EMG_FI'][4]:.2f}) | "
        f"L_EMG_FI d_turn={name_map['L_EMG_FI'][3]:+.2f} (AUC {name_map['L_EMG_FI'][4]:.2f})",
        y=0.995, fontsize=10,
    )
    p = os.path.join(C.figures_dir(sid),
                     f"{sid}_{task}_emg_fog_features.png")
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(p, dpi=110)
    plt.close(fig)
    print("saved", p)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("subject")
    ap.add_argument("task")
    a = ap.parse_args()
    main(a.subject, a.task)
