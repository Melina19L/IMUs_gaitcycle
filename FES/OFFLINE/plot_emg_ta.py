"""EMG analysis of the Tibialis Anterior (TA, R + L) during FOG.

The COMETA sensors used for FOG detection are dual-modality (IMU + EMG).
The aggregated ranking found the shin (R_TA / L_TA) the most discriminating
body segment for FOG via the Freeze Index. Here we look at the EMG side of
the same sensor to see whether muscle activation gives extra information --
in particular for the limit case the IMU cannot solve: distinguishing
AKINETIC FOG (muscle attempting to contract but no movement) from a
voluntary motionless pause (muscle relaxed). On EMG these look different:
  * voluntary pause   -> envelope drops to rest baseline
  * akinetic FOG      -> envelope STAYS elevated (the subject is trying to walk)

Pipeline:
  1) Load EMG h5 (already band-pass + notch + artifact-cleaned by EMG_2_clean).
  2) Compute the linear envelope (rectify -> 4 Hz low-pass).
  3) Plot R_TA + L_TA envelope over the whole task with EAF FOG bands.
  4) Cohen's d / AUC of envelope: FOG vs whole-task and vs turns-only.

Usage:
    python plot_emg_ta.py FOG002 narrow
    python plot_emg_ta.py FOG006 circuit8
    python plot_emg_ta.py FOG010 circuit8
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

# EMG files are NOT under the standard recording_data.h5 tree. They live at:
# `File di Daniel Leal - Group_FOG/<SID>/EMG/EMG_2_clean/<SID>_<task name>.h5`
EMG_ROOT = os.path.join(_HERE, "File di Daniel Leal - Group_FOG") + "/"
TASK_TO_EMG_NAME = {
    "narrow":   "Narrow Corridor_1",
    "circuit8": "8 Shape Circuit_1",
}

FOG_GUARD = 2.0          # s, guard around FOG when sampling negatives
ENV_LP = 4.0             # Hz, envelope low-pass cutoff
SHIN_CH = {"R_TA": 2, "L_TA": 3}     # COMETA muscle montage order


def _emg_path(sid, task):
    if task not in TASK_TO_EMG_NAME:
        raise KeyError(f"no EMG mapping for task '{task}'")
    return f"{EMG_ROOT}{sid}/EMG/EMG_2_clean/{sid}_{TASK_TO_EMG_NAME[task]}.h5"


def linear_envelope(sig, fs, cutoff=ENV_LP):
    """Rectify + low-pass = standard EMG linear envelope (RMS-like)."""
    rect = np.abs(sig)
    b, a = butter(2, cutoff / (fs / 2.0), "low")
    return filtfilt(b, a, rect)


def main(sid, task):
    cfg = resolve(sid, task)
    emg_path = _emg_path(sid, task)
    if not os.path.exists(emg_path):
        raise FileNotFoundError(f"EMG file missing: {emg_path}")
    annots = C.parse_eaf(cfg["eaf_path"]) if os.path.exists(cfg["eaf_path"]) else []
    fog = C.fog_spans(annots)
    task_neg = C.task_spans(annots)
    turn = C.turn_spans(annots)
    guard = [(a - FOG_GUARD, b + FOG_GUARD) for a, b in fog]

    # T0 = first camera frame from the main H5 (same alignment as everything
    # else). The EMG H5 uses the same absolute device clock.
    f_main, T0 = C.open_session(cfg)
    f_main.close()

    with h5py.File(emg_path, "r") as f:
        ch_names = [n.decode() if isinstance(n, bytes) else n
                    for n in f["ProcEMG/channel_names"][:]]
        ts = f["ProcEMG/timestamps"][:] - T0
        fs = float(f["ProcEMG/data"].attrs.get("sfreq_hz", 2000.0))
        env = {}
        for label, ch in SHIN_CH.items():
            sig = f["ProcEMG/data"][:, ch].astype(np.float64)
            env[label] = linear_envelope(sig, fs, ENV_LP)
    print(f"[{sid} {task}] EMG fs={fs:.0f} Hz, duration={ts[-1] - ts[0]:.0f}s, "
          f"{len(fog)} FOG / {len(turn)} turn / {len(task_neg)} task spans")
    print(f"   channels indexed: {SHIN_CH} -> {[ch_names[i] for i in SHIN_CH.values()]}")

    # ---- Cohen's d / AUC of envelope ---------------------------------------
    m_fog = C.spans_mask(ts, fog)
    m_neg = C.spans_mask(ts, task_neg) & ~C.spans_mask(ts, guard)
    m_turn = C.spans_mask(ts, turn) & ~C.spans_mask(ts, guard)

    rows = []
    for label, e in env.items():
        d_t, auc_t = C.cohen_d_auc(e[m_fog], e[m_neg])
        d_u, auc_u = C.cohen_d_auc(e[m_fog], e[m_turn])
        rows.append((label, d_t, auc_t, d_u, auc_u))
        print(f"   {label}: d_task={d_t:+.2f} AUC={auc_t:.2f}   "
              f"d_turn={d_u:+.2f} AUC={auc_u:.2f}")

    # ---- plot --------------------------------------------------------------
    fig, axs = plt.subplots(2, 1, figsize=(13, 6), sharex=True)
    for ax, label in zip(axs, ("R_TA", "L_TA")):
        ax.plot(ts, env[label], color="C0", lw=0.4)
        for a, b in fog:
            ax.axvspan(a, b, color="red", alpha=0.30, lw=0,
                       label="true FOG" if (a, b) == fog[0] else None)
        for a, b in turn:
            ax.axvspan(a, b, color="orange", alpha=0.10, lw=0,
                       label="turn" if (a, b) == turn[0] else None)
        ax.set_ylabel(f"{label}\nenvelope (device units)", fontsize=9)
        ax.grid(alpha=0.3)
        ax.legend(loc="upper right", fontsize=8)
        ax.set_yscale("log")
        if env[label].max() > 0:
            ax.set_ylim(np.percentile(env[label], 5),
                        np.percentile(env[label], 99.9) * 1.2)
    axs[-1].set_xlabel("time (s)")
    d_R = rows[0]
    d_L = rows[1]
    axs[0].set_title(f"{sid} {task} - Tibialis Anterior EMG envelope, "
                     f"R_TA vs FOG  d_task={d_R[1]:+.2f} AUC={d_R[2]:.2f}  "
                     f"d_turn={d_R[3]:+.2f} AUC={d_R[4]:.2f}",
                     fontsize=10, loc="left")
    axs[1].set_title(f"L_TA vs FOG  d_task={d_L[1]:+.2f} AUC={d_L[2]:.2f}  "
                     f"d_turn={d_L[3]:+.2f} AUC={d_L[4]:.2f}",
                     fontsize=10, loc="left")
    p = os.path.join(C.figures_dir(sid),
                     f"{sid}_{task}_emg_TA.png")
    fig.tight_layout()
    fig.savefig(p, dpi=110)
    plt.close(fig)
    print("saved", p)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("subject")
    ap.add_argument("task")
    a = ap.parse_args()
    main(a.subject, a.task)
