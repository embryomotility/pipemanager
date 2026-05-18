#!/usr/bin/env python3
"""
Interactive full-frame viewer for annotating embryo hatch stages and discards.

All detected embryo bounding boxes are displayed simultaneously on the full
brightfield frame so embryos can be annotated in spatial context. Saves
corrections back to hatch_index.csv.

Box colours
-----------
Cyan    : hatch not yet set, or current burst before hatch burst
Orange  : current burst at or past hatch burst
Red     : marked for discard (process_discard=1)

Keys
----
j / k   : prev / next burst
J / K   : prev / next 10 bursts
a / d   : prev / next frame within burst
h       : toggle hatch mode  (click nearest box to mark/clear hatch)
x       : toggle discard mode (click nearest box to toggle process_discard)
g       : jump to hatch burst of last-marked ROI
s       : save hatch_index.csv
q / Esc : quit (autosave if dirty)

Usage
-----
    python viewer/hatch_grid.py -d <data_dir> [--zoom 0.4] [--stage]
"""

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipemanager.aux import path_hatch_index, path_fold_stage, path_rois
from pipemanager.dstruct import DataPtr
from pipemanager.imgstruct import NDTiff

# ---------------------------------------------------------------------------
# Layout constants
# ---------------------------------------------------------------------------
INFO_PANEL_HEIGHT = 50
KEYMAP_HEIGHT     = 30
FONT              = cv2.FONT_HERSHEY_SIMPLEX
FONT_SCALE        = 0.5
FONT_THICKNESS    = 1
COLOR_BG          = (30, 30, 30)
COLOR_TEXT        = (220, 220, 220)

# Box colours (BGR)
COLOR_CYAN        = (255, 255, 0)    # unset or before hatch
COLOR_CYAN_DIM    = (140, 140, 0)    # hatch set but current burst < hatch burst
COLOR_ORANGE      = (0, 165, 255)    # at or past hatch burst
COLOR_RED         = (0, 0, 210)      # discard

HIT_RADIUS = 80   # full-res pixels; clicks beyond this are ignored

KEYMAP_LABEL = (
    "j/k: burst  J/K: \xb110  a/d: frame  "
    "h: hatch  x: discard  g: goto hatch  s: save  q: quit"
)

# ---------------------------------------------------------------------------
# Frame loading
# ---------------------------------------------------------------------------

class BurstReader:
    """Load frames from burst NDTiff files; cache one burst's NDTiff at a time."""

    def __init__(self, data_dir: str):
        self._D = DataPtr(data_dir)
        self._burst_idx = -1
        self._ndt: Optional[NDTiff] = None
        self._load(0)

    def _load(self, burst_idx: int) -> None:
        self._ndt = NDTiff(self._D(burst_idx))
        self._burst_idx = burst_idx

    def get_frame(self, burst_idx: int, frame_idx: int) -> np.ndarray:
        if burst_idx != self._burst_idx:
            self._load(burst_idx)
        return np.array(self._ndt[frame_idx])

    @property
    def n_bursts(self) -> int:
        return len(self._D)

    @property
    def burst_size(self) -> int:
        return self._ndt.stack_size

    @property
    def img_shape(self) -> tuple[int, int]:
        return self._ndt.shape  # (H, W)

# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

@dataclass
class HatchViewerState:
    burst_idx: int = 0
    frame_idx: int = 0
    hatch_mode: bool = False
    discard_mode: bool = False
    dirty: bool = False
    last_marked_roi: Optional[int] = None
    needs_redraw: bool = True

# ---------------------------------------------------------------------------
# Data helpers
# ---------------------------------------------------------------------------

def _load_hatch(data_dir: str) -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """Return (hatch_df, hatch_indices, discards) loaded from hatch_index.csv."""
    hpath = path_hatch_index(data_dir)
    hatch_df = pd.read_csv(hpath)
    col = 'corr_hatch_index' if 'corr_hatch_index' in hatch_df.columns else 'hatch_index'
    hatch_indices = hatch_df[col].to_numpy(dtype=float).copy()
    discards = hatch_df['process_discard'].to_numpy(dtype=int).copy() \
        if 'process_discard' in hatch_df.columns \
        else np.zeros(len(hatch_df), dtype=int)
    return hatch_df, hatch_indices, discards


def _save_hatch(
    data_dir: str,
    hatch_df: pd.DataFrame,
    hatch_indices: np.ndarray,
    discards: np.ndarray,
    burst_size: int,
) -> None:
    """Write corrected hatch and discard annotations back to hatch_index.csv."""
    hatch_df['corr_hatch_index']       = hatch_indices.astype(int)
    hatch_df['corr_hatch_burst_index'] = (hatch_df['corr_hatch_index'] // burst_size).astype(int)
    hatch_df['process_discard']        = discards.astype(int)
    hatch_df.to_csv(path_hatch_index(data_dir), index=False)
    print(f"Saved {path_hatch_index(data_dir)}")

# ---------------------------------------------------------------------------
# Rendering helpers
# ---------------------------------------------------------------------------

def _normalize_frame(frame: np.ndarray) -> np.ndarray:
    lo, hi = np.percentile(frame, (1, 99))
    if hi == lo:
        return np.zeros_like(frame, dtype=np.uint8)
    stretched = np.clip((frame.astype(np.float32) - lo) / (hi - lo), 0, 1)
    return (stretched * 255).astype(np.uint8)


def _box_color(
    roi: int,
    burst_idx: int,
    hatch_indices: np.ndarray,
    discards: np.ndarray,
    burst_size: int,
) -> tuple[int, int, int]:
    if discards[roi]:
        return COLOR_RED
    h = hatch_indices[roi]
    if np.isnan(h) or h < 0:
        return COLOR_CYAN
    hatch_burst = int(h) // burst_size
    return COLOR_ORANGE if burst_idx >= hatch_burst else COLOR_CYAN_DIM


def _render_frame_bgr(
    raw: np.ndarray,
    boxes: np.ndarray,
    hatch_indices: np.ndarray,
    discards: np.ndarray,
    burst_idx: int,
    burst_size: int,
    scale: float,
    fold_bursts: Optional[np.ndarray],
) -> np.ndarray:
    gray = _normalize_frame(raw)
    H, W = gray.shape
    interp = cv2.INTER_LINEAR if scale >= 1.0 else cv2.INTER_AREA
    bgr = cv2.cvtColor(
        cv2.resize(gray, (int(W * scale), int(H * scale)), interpolation=interp),
        cv2.COLOR_GRAY2BGR,
    )

    for i, box in enumerate(boxes.astype(int)):
        color = _box_color(i, burst_idx, hatch_indices, discards, burst_size)
        x1d, y1d = int(box[0] * scale), int(box[1] * scale)
        x2d, y2d = int(box[2] * scale), int(box[3] * scale)
        cv2.rectangle(bgr, (x1d, y1d), (x2d, y2d), color, 2)
        cv2.putText(bgr, str(i), (x1d + 3, y1d + 14),
                    FONT, FONT_SCALE, color, FONT_THICKNESS, cv2.LINE_AA)
        # Small yellow dot when current burst matches this embryo's fold burst.
        if fold_bursts is not None and burst_idx == int(fold_bursts[i]):
            cv2.circle(bgr, (x2d - 6, y1d + 6), 4, (0, 220, 220), -1)

    return bgr


def _make_info_panel(
    width: int,
    state: HatchViewerState,
    n_bursts: int,
    burst_size: int,
    n_rois: int,
    hatch_indices: np.ndarray,
    discards: np.ndarray,
) -> np.ndarray:
    panel = np.full((INFO_PANEL_HEIGHT, width, 3), COLOR_BG, dtype=np.uint8)

    n_hatched   = int(np.sum((~np.isnan(hatch_indices)) & (hatch_indices >= 0)))
    n_discarded = int(np.sum(discards))

    if state.hatch_mode:
        mode_tag    = "  [HATCH MODE]"
        line1_color = COLOR_ORANGE
    elif state.discard_mode:
        mode_tag    = "  [DISCARD MODE]"
        line1_color = COLOR_RED
    else:
        mode_tag    = ""
        line1_color = COLOR_TEXT

    dirty_tag = "  *" if state.dirty else ""
    line1 = (f"Burst: {state.burst_idx}/{n_bursts - 1}  "
             f"Frame: {state.frame_idx}/{burst_size - 1}"
             f"{mode_tag}{dirty_tag}")
    line2 = (f"Embryos: {n_rois}  "
             f"Hatched: {n_hatched}/{n_rois}  "
             f"Discarded: {n_discarded}")

    cv2.putText(panel, line1, (8, 17), FONT, FONT_SCALE, line1_color, FONT_THICKNESS, cv2.LINE_AA)
    cv2.putText(panel, line2, (8, 38), FONT, FONT_SCALE, COLOR_TEXT,  FONT_THICKNESS, cv2.LINE_AA)
    return panel


def _make_keymap_panel(width: int) -> np.ndarray:
    panel = np.full((KEYMAP_HEIGHT, width, 3), (20, 20, 20), dtype=np.uint8)
    cv2.putText(panel, KEYMAP_LABEL, (8, 20), FONT, FONT_SCALE, COLOR_TEXT, FONT_THICKNESS, cv2.LINE_AA)
    return panel


def _compose_canvas(
    frame_bgr: np.ndarray,
    state: HatchViewerState,
    n_bursts: int,
    burst_size: int,
    n_rois: int,
    hatch_indices: np.ndarray,
    discards: np.ndarray,
) -> np.ndarray:
    width = frame_bgr.shape[1]
    return np.concatenate([
        _make_info_panel(width, state, n_bursts, burst_size, n_rois, hatch_indices, discards),
        frame_bgr,
        _make_keymap_panel(width),
    ], axis=0)

# ---------------------------------------------------------------------------
# Mouse callback
# ---------------------------------------------------------------------------

def _make_mouse_cb(
    state: HatchViewerState,
    boxes: np.ndarray,
    hatch_indices: np.ndarray,
    discards: np.ndarray,
    scale: float,
) -> callable:
    """Return an OpenCV mouse callback for hatch and discard annotation."""

    centroids = np.column_stack([
        (boxes[:, 0] + boxes[:, 2]) / 2,
        (boxes[:, 1] + boxes[:, 3]) / 2,
    ]) if len(boxes) > 0 else np.empty((0, 2))

    def cb(event: int, x: int, y: int, flags: int, param: object) -> None:
        if event != cv2.EVENT_LBUTTONDOWN:
            return
        if not (state.hatch_mode or state.discard_mode):
            return
        if len(centroids) == 0:
            return

        y_in_frame = y - INFO_PANEL_HEIGHT
        if y_in_frame < 0:
            return

        img_x = x / scale
        img_y = y_in_frame / scale

        dists = np.hypot(centroids[:, 0] - img_x, centroids[:, 1] - img_y)
        nearest = int(np.argmin(dists))
        if dists[nearest] > HIT_RADIUS:
            return

        if state.hatch_mode:
            flat = state.burst_idx * _burst_size_ref[0] + state.frame_idx
            if not np.isnan(hatch_indices[nearest]) and int(hatch_indices[nearest]) == flat:
                hatch_indices[nearest] = np.nan
                print(f"  ROI {nearest}: hatch cleared")
            else:
                hatch_indices[nearest] = float(flat)
                hatch_burst = state.burst_idx
                frame_in_burst = state.frame_idx
                print(f"  ROI {nearest}: hatch set at burst {hatch_burst} frame {frame_in_burst} (flat {flat})")
            state.last_marked_roi = nearest
        else:
            discards[nearest] ^= 1
            print(f"  ROI {nearest}: process_discard = {discards[nearest]}")

        state.dirty = True
        state.needs_redraw = True

    _burst_size_ref = [1]  # patched after BurstReader is available
    cb._burst_size_ref = _burst_size_ref
    return cb

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("-d", "--dir", dest="data_dir", required=True,
                        help="Root data directory")
    parser.add_argument("--zoom", type=float, default=0.4,
                        help="Display scale factor (default: 0.4)")
    parser.add_argument("--stage", action="store_true",
                        help="Show fold burst reference dot on boxes (read-only)")
    args = parser.parse_args()

    data_dir = args.data_dir
    scale    = args.zoom

    print(f"Loading burst data from {data_dir} ...")
    reader = BurstReader(data_dir)
    n_bursts   = reader.n_bursts
    burst_size = reader.burst_size
    img_shape  = reader.img_shape
    print(f"  n_bursts={n_bursts}  burst_size={burst_size}  frame_shape={img_shape}")

    boxes = np.load(str(path_rois(data_dir)))
    n_rois = len(boxes)
    print(f"  {n_rois} ROIs loaded from rois.npy")

    hatch_df, hatch_indices, discards = _load_hatch(data_dir)
    if len(hatch_indices) != n_rois:
        print(f"Error: hatch_index.csv has {len(hatch_indices)} rows but rois.npy has {n_rois}",
              file=sys.stderr)
        sys.exit(1)
    print(f"  Hatch annotations loaded ({int(np.sum(~np.isnan(hatch_indices) & (hatch_indices >= 0)))} set)")

    fold_bursts: Optional[np.ndarray] = None
    if args.stage:
        try:
            stage_df  = pd.read_csv(path_fold_stage(data_dir))
            fold_col  = 'corr_t_fold_burst' if 'corr_t_fold_burst' in stage_df.columns else 't_fold_burst'
            fold_bursts = stage_df[fold_col].to_numpy(dtype=float)
            print(f"  Fold stage loaded ({fold_col})")
        except FileNotFoundError:
            print("  Warning: fold_stage.csv not found; --stage ignored")

    state = HatchViewerState()
    mouse_cb = _make_mouse_cb(state, boxes, hatch_indices, discards, scale)
    mouse_cb._burst_size_ref[0] = burst_size

    cv2.namedWindow("hatch_viewer", cv2.WINDOW_AUTOSIZE)
    cv2.setMouseCallback("hatch_viewer", mouse_cb)

    raw        = reader.get_frame(0, 0)
    frame_bgr  = _render_frame_bgr(raw, boxes, hatch_indices, discards,
                                    state.burst_idx, burst_size, scale, fold_bursts)
    prev_burst = 0
    prev_frame = 0

    while True:
        # Re-render frame only when position changes.
        if state.burst_idx != prev_burst or state.frame_idx != prev_frame:
            raw       = reader.get_frame(state.burst_idx, state.frame_idx)
            frame_bgr = _render_frame_bgr(raw, boxes, hatch_indices, discards,
                                           state.burst_idx, burst_size, scale, fold_bursts)
            prev_burst = state.burst_idx
            prev_frame = state.frame_idx
            state.needs_redraw = True

        if state.needs_redraw:
            # Boxes are re-drawn from the current (possibly stale) frame_bgr;
            # re-overlay boxes so colour changes (hatch/discard) show immediately.
            display_bgr = _render_frame_bgr(raw, boxes, hatch_indices, discards,
                                             state.burst_idx, burst_size, scale, fold_bursts)
            canvas = _compose_canvas(display_bgr, state, n_bursts, burst_size,
                                     n_rois, hatch_indices, discards)
            cv2.imshow("hatch_viewer", canvas)
            state.needs_redraw = False

        key = cv2.waitKey(30) & 0xFF
        if key == 255:
            continue

        if key in (ord('q'), 27):  # q or Esc
            if state.dirty:
                print("Unsaved changes — saving before exit ...")
                _save_hatch(data_dir, hatch_df, hatch_indices, discards, burst_size)
            break

        elif key == ord('j'):
            state.burst_idx = max(state.burst_idx - 1, 0)
            state.frame_idx = 0
        elif key == ord('k'):
            state.burst_idx = min(state.burst_idx + 1, n_bursts - 1)
            state.frame_idx = 0
        elif key == ord('J'):
            state.burst_idx = max(state.burst_idx - 10, 0)
            state.frame_idx = 0
        elif key == ord('K'):
            state.burst_idx = min(state.burst_idx + 10, n_bursts - 1)
            state.frame_idx = 0
        elif key == ord('a'):
            state.frame_idx = max(state.frame_idx - 1, 0)
        elif key == ord('d'):
            state.frame_idx = min(state.frame_idx + 1, burst_size - 1)
        elif key == ord('h'):
            state.hatch_mode   = not state.hatch_mode
            state.discard_mode = False
            state.needs_redraw = True
        elif key == ord('x'):
            state.discard_mode = not state.discard_mode
            state.hatch_mode   = False
            state.needs_redraw = True
        elif key == ord('g'):
            if state.last_marked_roi is not None:
                h = hatch_indices[state.last_marked_roi]
                if not np.isnan(h) and h >= 0:
                    state.burst_idx = int(h) // burst_size
                    state.frame_idx = int(h) % burst_size
        elif key == ord('s'):
            _save_hatch(data_dir, hatch_df, hatch_indices, discards, burst_size)
            state.dirty = False
            state.needs_redraw = True

    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
