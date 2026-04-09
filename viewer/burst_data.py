#!/usr/bin/env python3
"""
Keyboard-driven OpenCV viewer for inspecting a 5D numpy array:
    [num_rois, num_bursts, burst_size, H, W]

Usage:
    python viewer/burst_data.py --array path/to/array.npy
"""

import argparse
import configparser
import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

from pipemanager.aux import path_tmp_burst_data, path_fold_stage, path_hatch_index

DEFAULT_VIEWER_CFG = Path(__file__).parent.parent / "configs" / "viewer.ini"


def _load_keybindings(cfg_path: Path) -> dict:
    """Load keybindings from [keybindings] section of an ini file."""
    cfg = configparser.ConfigParser()
    cfg.read(cfg_path)
    section = cfg["keybindings"]
    return {key: ord(section[key].strip()) for key in section}

# ---------------------------------------------------------------------------
# Layout constants
# ---------------------------------------------------------------------------
DISPLAY_SIZE = 400          # frame is upscaled to this (square, INTER_NEAREST)
INFO_PANEL_HEIGHT = 50      # pixels for top info text area
TIMELINE_HEIGHT = 30        # pixels for burst timeline bar
KEYMAP_HEIGHT = 30          # pixels for keymap bar at bottom

FONT = cv2.FONT_HERSHEY_SIMPLEX
FONT_SCALE = 0.5
FONT_THICKNESS = 1

COLOR_BG = (30, 30, 30)             # dark background
COLOR_TEXT = (220, 220, 220)        # light text
COLOR_CURSOR = (0, 200, 0)          # green timeline cursor
COLOR_FOLD   = (0, 200, 255)        # yellow-orange t_fold marker
COLOR_HATCH  = (255, 100, 50)       # blue hatch marker
COLOR_TIMELINE_BG = (60, 60, 60)    # timeline background
COLOR_TIMELINE_FG = (120, 120, 120) # timeline tick marks
COLOR_KEYMAP_BG = (20, 20, 20)      # keymap bar background

# ---------------------------------------------------------------------------
# Keybindings — loaded from configs/viewer.ini at startup
# ---------------------------------------------------------------------------
# Populated by _init_keybindings(); referenced by name throughout.
KEY_PREV_ROI   = None
KEY_NEXT_ROI   = None
KEY_PREV_BURST = None
KEY_NEXT_BURST = None
KEY_PREV_FRAME = None
KEY_NEXT_FRAME = None
KEY_QUIT       = None
KEY_GOTO_FOLD  = None
KEY_SET_FOLD   = None
KEY_GOTO_HATCH = None
KEY_SET_HATCH  = None

KEYMAP_LABEL = ""


def _init_keybindings(cfg_path: Path | None = None) -> None:
    global KEY_PREV_ROI, KEY_NEXT_ROI, KEY_PREV_BURST, KEY_NEXT_BURST
    global KEY_PREV_FRAME, KEY_NEXT_FRAME, KEY_QUIT
    global KEY_GOTO_FOLD, KEY_SET_FOLD, KEY_GOTO_HATCH, KEY_SET_HATCH
    global KEYMAP_LABEL

    kb = _load_keybindings(cfg_path or DEFAULT_VIEWER_CFG)
    KEY_PREV_ROI   = kb["prev_roi"]
    KEY_NEXT_ROI   = kb["next_roi"]
    KEY_PREV_BURST = kb["prev_burst"]
    KEY_NEXT_BURST = kb["next_burst"]
    KEY_PREV_FRAME = kb["prev_frame"]
    KEY_NEXT_FRAME = kb["next_frame"]
    KEY_QUIT       = kb["quit"]
    KEY_GOTO_FOLD  = kb["goto_fold"]
    KEY_SET_FOLD   = kb["set_fold"]
    KEY_GOTO_HATCH = kb["goto_hatch"]
    KEY_SET_HATCH  = kb["set_hatch"]

    def _ch(code): return chr(code)
    KEYMAP_LABEL = (
        f"{_ch(KEY_NEXT_ROI)}/{_ch(KEY_PREV_ROI)}: ROI  "
        f"{_ch(KEY_PREV_BURST)}/{_ch(KEY_NEXT_BURST)}: burst  "
        f"{_ch(KEY_PREV_FRAME)}/{_ch(KEY_NEXT_FRAME)}: frame  "
        f"{_ch(KEY_GOTO_FOLD)}: fold  {_ch(KEY_SET_FOLD)}: set fold  "
        f"{_ch(KEY_GOTO_HATCH)}: hatch  {_ch(KEY_SET_HATCH)}: set hatch  "
        f"{_ch(KEY_QUIT)}: quit"
    )

# ---------------------------------------------------------------------------
# Rendering helpers
# ---------------------------------------------------------------------------

def _normalize_frame(frame: np.ndarray) -> np.ndarray:
    """Percentile-stretch (1, 99) to uint8."""
    lo, hi = np.percentile(frame, (1, 99))
    if hi == lo:
        return np.zeros_like(frame, dtype=np.uint8)
    stretched = np.clip((frame.astype(np.float32) - lo) / (hi - lo), 0, 1)
    return (stretched * 255).astype(np.uint8)


def _make_info_panel(width: int, state: dict, shape: tuple, fold_burst: int | None = None, hatch_pos: tuple[int, int] | None = None) -> np.ndarray:
    num_rois, num_bursts, burst_size = shape[:3]
    panel = np.full((INFO_PANEL_HEIGHT, width, 3), COLOR_BG, dtype=np.uint8)

    roi_txt = f"ROI: {state['roi_idx']:04d} ({state['roi_idx']}/{num_rois - 1})"
    burst_txt = f"Burst: {state['burst_idx']}/{num_bursts - 1}"
    frame_txt = f"Frame: {state['frame_idx']}/{burst_size - 1}"

    line1 = f"{roi_txt}  |  {burst_txt}"
    line2 = frame_txt
    if fold_burst is not None:
        line2 += f"  |  t_fold: {fold_burst}"
    if hatch_pos is not None:
        line2 += f"  |  hatch: {hatch_pos[0]}f{hatch_pos[1]}"

    cv2.putText(panel, line1, (8, 17), FONT, FONT_SCALE, COLOR_TEXT, FONT_THICKNESS, cv2.LINE_AA)
    annotation_color = COLOR_FOLD if fold_burst is not None else (COLOR_HATCH if hatch_pos is not None else COLOR_TEXT)
    cv2.putText(panel, line2, (8, 38), FONT, FONT_SCALE, annotation_color, FONT_THICKNESS, cv2.LINE_AA)
    return panel


def _make_frame_panel(array: np.ndarray, state: dict, masks: np.ndarray | None = None) -> np.ndarray:
    raw = np.asarray(array[state['roi_idx'], state['burst_idx'], state['frame_idx']])
    if masks is not None:
        raw = raw * masks[state['roi_idx']]
    gray = _normalize_frame(raw)
    upscaled = cv2.resize(gray, (DISPLAY_SIZE, DISPLAY_SIZE), interpolation=cv2.INTER_NEAREST)
    return cv2.cvtColor(upscaled, cv2.COLOR_GRAY2BGR)


def _make_timeline_panel(width: int, state: dict, num_bursts: int, fold_burst: int | None = None, hatch_pos: tuple[int, int] | None = None) -> np.ndarray:
    panel = np.full((TIMELINE_HEIGHT, width, 3), COLOR_TIMELINE_BG, dtype=np.uint8)

    # Draw tick marks for each burst
    for i in range(num_bursts):
        x = int(i / max(num_bursts - 1, 1) * (width - 1))
        cv2.line(panel, (x, TIMELINE_HEIGHT // 2), (x, TIMELINE_HEIGHT - 4), COLOR_TIMELINE_FG, 1)

    # Draw t_fold marker
    if fold_burst is not None:
        fx = int(fold_burst / max(num_bursts - 1, 1) * (width - 1))
        cv2.line(panel, (fx, 0), (fx, TIMELINE_HEIGHT), COLOR_FOLD, 2)

    # Draw hatch marker
    if hatch_pos is not None and hatch_pos[0] >= 0:
        hx = int(hatch_pos[0] / max(num_bursts - 1, 1) * (width - 1))
        cv2.line(panel, (hx, 0), (hx, TIMELINE_HEIGHT), COLOR_HATCH, 2)

    # Draw green triangle cursor at current burst
    cx = int(state['burst_idx'] / max(num_bursts - 1, 1) * (width - 1))
    tri_pts = np.array([
        [cx, 2],
        [cx - 5, TIMELINE_HEIGHT - 5],
        [cx + 5, TIMELINE_HEIGHT - 5],
    ], dtype=np.int32)
    cv2.fillPoly(panel, [tri_pts], COLOR_CURSOR)

    return panel


def _make_keymap_panel(width: int) -> np.ndarray:
    panel = np.full((KEYMAP_HEIGHT, width, 3), COLOR_KEYMAP_BG, dtype=np.uint8)
    cv2.putText(panel, KEYMAP_LABEL, (8, 20), FONT, FONT_SCALE, COLOR_TEXT, FONT_THICKNESS, cv2.LINE_AA)
    return panel


def render_window(array: np.ndarray, state: dict, masks: np.ndarray | None = None, fold_bursts: np.ndarray | None = None, hatch_indices: np.ndarray | None = None) -> np.ndarray:
    """Pure render function: state → canvas numpy array (BGR)."""
    shape = array.shape  # (num_rois, num_bursts, burst_size, H, W)
    num_rois, num_bursts, burst_size = shape[:3]
    width = DISPLAY_SIZE

    fold_burst = int(fold_bursts[state['roi_idx']]) if fold_bursts is not None else None
    hatch_pos  = divmod(int(hatch_indices[state['roi_idx']]), burst_size) if hatch_indices is not None else None

    info_panel     = _make_info_panel(width, state, shape, fold_burst, hatch_pos)
    frame_panel    = _make_frame_panel(array, state, masks)
    timeline_panel = _make_timeline_panel(width, state, num_bursts, fold_burst, hatch_pos)
    keymap_panel   = _make_keymap_panel(width)

    canvas = np.concatenate([info_panel, frame_panel, timeline_panel, keymap_panel], axis=0)
    return canvas

# ---------------------------------------------------------------------------
# State transitions
# ---------------------------------------------------------------------------

def update_state(state: dict, key: int, shape: tuple, roi_memory: dict, fold_burst: int | None = None, hatch_pos: tuple[int, int] | None = None) -> dict:
    num_rois, num_bursts, burst_size = shape[:3]
    r, b, f = state['roi_idx'], state['burst_idx'], state['frame_idx']

    if key == KEY_GOTO_FOLD and fold_burst is not None:
        b, f = fold_burst, 0
    elif key == KEY_GOTO_HATCH and hatch_pos is not None and hatch_pos[0] >= 0:
        b, f = hatch_pos
    elif key == KEY_NEXT_FRAME:
        f += 1
        if f >= burst_size:
            f = 0
            b = (b + 1) % num_bursts
    elif key == KEY_PREV_FRAME:
        f -= 1
        if f < 0:
            b = (b - 1) % num_bursts
            f = burst_size - 1
    elif key == KEY_NEXT_BURST:
        b = (b + 1) % num_bursts
        f = 0
    elif key == KEY_PREV_BURST:
        b = (b - 1) % num_bursts
        f = 0
    elif key in (KEY_NEXT_ROI, KEY_PREV_ROI):
        roi_memory[r] = (b, f)
        r = (r + 1) % num_rois if key == KEY_NEXT_ROI else (r - 1) % num_rois
        b, f = roi_memory.get(r, (0, 0))

    return {'roi_idx': r, 'burst_idx': b, 'frame_idx': f}

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Burst data viewer")
    parser.add_argument("--array", default=None, help="Path to .npy file with shape [num_rois, num_bursts, burst_size, H, W]")
    parser.add_argument("--masks", default=None, help="Path to .npy binary mask array with shape [num_rois, H, W]")
    parser.add_argument("-d", "--dir", default=None, dest="dir_data", help="Data directory root")
    parser.add_argument("--stage", action="store_true", help="Annotate timeline with t_fold_burst from fold_stage.csv (requires --dir)")
    parser.add_argument("--hatch", action="store_true", help="Annotate timeline with corr_hatch_index from hatch_index.csv (requires --dir)")
    parser.add_argument("--viewer-cfg", default=None, dest="viewer_cfg", help=f"Path to viewer config (default: {DEFAULT_VIEWER_CFG})")
    args = parser.parse_args()

    _init_keybindings(Path(args.viewer_cfg) if args.viewer_cfg else None)

    if args.array is not None:
        array_path = args.array
    else:
        tmp_path = path_tmp_burst_data()
        if tmp_path.exists():
            array_path = tmp_path
        else:
            print(f"Error: no array provided and burst data not loaded (expected at {tmp_path})", file=sys.stderr)
            sys.exit(1)

    try:
        array = np.load(array_path, mmap_mode='r')
    except FileNotFoundError:
        print(f"Error: file not found: {array_path}", file=sys.stderr)
        sys.exit(1)

    print(f"Loaded array: shape={array.shape}  dtype={array.dtype}")

    if array.ndim != 5:
        print(
            f"Error: expected 5D array [num_rois, num_bursts, burst_size, H, W], "
            f"got shape {array.shape}",
            file=sys.stderr,
        )
        sys.exit(1)

    masks = None
    if args.masks is not None:
        try:
            masks = np.load(args.masks, mmap_mode='r')
        except FileNotFoundError:
            print(f"Error: masks file not found: {args.masks}", file=sys.stderr)
            sys.exit(1)

        print(f"Loaded masks: shape={masks.shape}  dtype={masks.dtype}")

        if masks.ndim != 3:
            print(
                f"Error: expected 3D mask array [num_rois, H, W], got shape {masks.shape}",
                file=sys.stderr,
            )
            sys.exit(1)

        if masks.shape[0] != array.shape[0]:
            print(
                f"Error: masks num_rois ({masks.shape[0]}) does not match array num_rois ({array.shape[0]})",
                file=sys.stderr,
            )
            sys.exit(1)

    fold_bursts = None
    stage_df = None
    stage_path = None
    if args.stage:
        if args.dir_data is None:
            print("Error: --stage requires --dir", file=sys.stderr)
            sys.exit(1)
        stage_path = path_fold_stage(args.dir_data)
        try:
            stage_df = pd.read_csv(stage_path)
            col = 'corr_t_fold_burst' if 'corr_t_fold_burst' in stage_df.columns else 't_fold_burst'
            fold_bursts = stage_df[col].to_numpy(dtype=float)
            print(f"Using column: {col}")
        except FileNotFoundError:
            print(f"Error: stage file not found: {stage_path}", file=sys.stderr)
            sys.exit(1)
        print(f"Loaded fold_stage: {len(fold_bursts)} ROIs")

    hatch_indices = None
    hatch_df = None
    hatch_path = None
    if args.hatch:
        if args.dir_data is None:
            print("Error: --hatch requires --dir", file=sys.stderr)
            sys.exit(1)
        hatch_path = path_hatch_index(args.dir_data)
        try:
            hatch_df = pd.read_csv(hatch_path)
            col = 'corr_hatch_index' if 'corr_hatch_index' in hatch_df.columns else 'hatch_index'
            hatch_indices = hatch_df[col].to_numpy(dtype=float)
            print(f"Using column: {col}")
        except FileNotFoundError:
            print(f"Error: hatch file not found: {hatch_path}", file=sys.stderr)
            sys.exit(1)
        print(f"Loaded hatch_index: {len(hatch_indices)} ROIs")

    state = {'roi_idx': 0, 'burst_idx': 0, 'frame_idx': 0}
    roi_memory: dict[int, tuple[int, int]] = {}

    cv2.namedWindow("burst_viewer", cv2.WINDOW_AUTOSIZE)

    while True:
        canvas = render_window(array, state, masks, fold_bursts, hatch_indices)
        cv2.imshow("burst_viewer", canvas)

        key = cv2.waitKey(0) & 0xFF
        if key == KEY_QUIT or key == 27:  # q or ESC
            break

        burst_size = array.shape[2]
        fold_burst = int(fold_bursts[state['roi_idx']]) if fold_bursts is not None else None
        hatch_pos  = divmod(int(hatch_indices[state['roi_idx']]), burst_size) if hatch_indices is not None else None

        if key == KEY_SET_FOLD and fold_bursts is not None:
            roi = state['roi_idx']
            fold_bursts[roi] = state['burst_idx']
            stage_df['corr_t_fold_burst'] = fold_bursts.astype(int)
            stage_df.to_csv(stage_path, index=False)
            print(f"ROI {roi}: corr_t_fold_burst set to {state['burst_idx']}")
        elif key == KEY_SET_HATCH and hatch_indices is not None:
            roi = state['roi_idx']
            flat_idx = state['burst_idx'] * burst_size + state['frame_idx']
            hatch_indices[roi] = flat_idx
            hatch_df['corr_hatch_index'] = hatch_indices.astype(int)
            hatch_df['corr_hatch_burst_index'] = (hatch_df['corr_hatch_index'] // burst_size).astype(int)
            hatch_df.to_csv(hatch_path, index=False)
            print(f"ROI {roi}: corr_hatch_index set to {flat_idx} (burst {state['burst_idx']}, frame {state['frame_idx']})")
        else:
            state = update_state(state, key, array.shape, roi_memory, fold_burst, hatch_pos)

    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
