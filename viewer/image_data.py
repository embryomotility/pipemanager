#!/usr/bin/env python3
"""
Keyboard-driven OpenCV viewer for inspecting whole-image data.

Two data sources are supported:
  -d <data_dir>   Lazy: reads one NDTiff burst at a time on demand (recommended).
                  Shape: (n_bursts, burst_size, H, W) — virtually no startup time.
  --image <path>  Eager: loads a pre-saved .npy file (2D [H,W] or
                  4D [n_bursts, burst_size, H, W]).

Supports optional ROI overlay (bounding boxes + segmentation masks) toggled
on/off with a key.

Usage:
    python viewer/image_data.py -d <data_dir>
    python viewer/image_data.py -d <data_dir> --rois path/to/rois.npy --masks path/to/masks.npy
    python viewer/image_data.py --image path/to/image_data.npy -d <data_dir>
"""

import argparse
import configparser
import concurrent.futures
import sys
import threading
from collections import OrderedDict
from pathlib import Path

import cv2
import numpy as np

from pipemanager.aux import path_rois, path_masks, path_tmp_image_data
from pipemanager.dstruct import DataPtr
from pipemanager.imgstruct import NDTiff

DEFAULT_VIEWER_CFG = Path(__file__).parent.parent / "configs" / "viewer.ini"

# ---------------------------------------------------------------------------
# Layout constants
# ---------------------------------------------------------------------------
DISPLAY_MAX       = 900
INFO_PANEL_HEIGHT = 50
KEYMAP_HEIGHT     = 30

FONT           = cv2.FONT_HERSHEY_SIMPLEX
FONT_SCALE     = 0.5
FONT_THICKNESS = 1

COLOR_BG        = (30, 30, 30)
COLOR_TEXT      = (220, 220, 220)
COLOR_KEYMAP_BG = (20, 20, 20)
ROI_COLORS      = [(0,255,0),(0,0,255),(255,0,0),(0,255,255),(255,0,255),(255,255,0)]

# ---------------------------------------------------------------------------
# Keybindings — loaded from configs/viewer.ini at startup
# ---------------------------------------------------------------------------
KEY_QUIT        = None
KEY_TOGGLE_ROIS = None
KEY_PREV_BURST  = None
KEY_NEXT_BURST  = None
KEY_PREV_FRAME  = None
KEY_NEXT_FRAME  = None

KEYMAP_LABEL = ""


def _load_keybindings(cfg_path: Path) -> dict:
    cfg = configparser.ConfigParser()
    cfg.read(cfg_path)
    section = cfg["keybindings"]
    return {key: ord(section[key].strip()) for key in section}


def _init_keybindings(cfg_path: Path | None, has_bursts: bool) -> None:
    global KEY_QUIT, KEY_TOGGLE_ROIS
    global KEY_PREV_BURST, KEY_NEXT_BURST, KEY_PREV_FRAME, KEY_NEXT_FRAME
    global KEYMAP_LABEL

    kb = _load_keybindings(cfg_path or DEFAULT_VIEWER_CFG)
    KEY_QUIT        = kb["quit"]
    KEY_TOGGLE_ROIS = kb["toggle_rois"]
    KEY_PREV_BURST  = kb["prev_burst"]
    KEY_NEXT_BURST  = kb["next_burst"]
    KEY_PREV_FRAME  = kb["prev_frame"]
    KEY_NEXT_FRAME  = kb["next_frame"]

    nav = ""
    if has_bursts:
        nav = (
            f"{chr(KEY_PREV_BURST)}/{chr(KEY_NEXT_BURST)}: burst  "
            f"{chr(KEY_PREV_FRAME)}/{chr(KEY_NEXT_FRAME)}: frame  "
        )
    KEYMAP_LABEL = (
        f"{nav}"
        f"{chr(KEY_TOGGLE_ROIS)}: toggle ROIs  "
        f"{chr(KEY_QUIT)}: quit"
    )

# ---------------------------------------------------------------------------
# Lazy burst reader
# ---------------------------------------------------------------------------

class BurstImageReader:
    """Reads full-frame NDTiff bursts with an LRU cache and direction-aware prefetch.

    The current burst is served synchronously from cache when available.
    After each access, navigation direction is inferred from the previous
    burst index and bursts are prefetched asymmetrically: PREFETCH_AHEAD
    bursts in the direction of travel and PREFETCH_BEHIND in the opposite
    direction, all loaded in parallel by a thread pool.

    Memory footprint: cache_size × burst_size × H × W
    (default 5 bursts ≈ 5 × 176 MB ≈ 880 MB for 21-frame 2048² uint16 data).
    """

    PREFETCH_AHEAD  = 3   # bursts to prefetch in direction of travel
    PREFETCH_BEHIND = 1   # bursts to prefetch opposite direction

    def __init__(self, data_dir: str, cache_size: int = 5) -> None:
        D = DataPtr(data_dir)
        I = NDTiff(D(0))
        self._D          = D
        self.n_bursts    = len(D)
        self.burst_size  = I.stack_size
        self.img_shape   = np.array(I.A[0]).shape  # (H, W)

        self._cache_size = cache_size
        self._cache  : OrderedDict[int, np.ndarray] = OrderedDict()
        self._pending: set[int] = set()
        self._lock   = threading.Lock()
        self._pool   = concurrent.futures.ThreadPoolExecutor(max_workers=4)
        self._last_idx   = 0
        self._direction  = 1   # +1 forward, -1 backward

        # Load burst 0 synchronously, then prefetch the first few ahead.
        self._cache[0] = self._load(0)
        for i in range(1, min(self.PREFETCH_AHEAD + 1, self.n_bursts)):
            self._schedule(i)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _load(self, burst_idx: int) -> np.ndarray:
        I = NDTiff(self._D(burst_idx))
        return np.array(I.A)

    def _bg_load(self, burst_idx: int) -> None:
        data = self._load(burst_idx)
        with self._lock:
            self._pending.discard(burst_idx)
            if burst_idx not in self._cache:
                self._cache[burst_idx] = data
                self._evict()

    def _schedule(self, burst_idx: int) -> None:
        """Queue a background load if not already cached or pending."""
        if not (0 <= burst_idx < self.n_bursts):
            return
        with self._lock:
            if burst_idx not in self._cache and burst_idx not in self._pending:
                self._pending.add(burst_idx)
                self._pool.submit(self._bg_load, burst_idx)

    def _evict(self) -> None:
        """Drop LRU entries beyond cache_size. Must be called with lock held."""
        while len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)

    def _prefetch_around(self, burst_idx: int, direction: int) -> None:
        """Schedule prefetch for bursts ahead and behind the current position."""
        for offset in range(1, self.PREFETCH_AHEAD + 1):
            self._schedule(burst_idx + direction * offset)
        for offset in range(1, self.PREFETCH_BEHIND + 1):
            self._schedule(burst_idx - direction * offset)

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def get_frame(self, burst_idx: int, frame_idx: int) -> np.ndarray:
        # Infer travel direction from the previous access.
        if burst_idx != self._last_idx:
            self._direction = 1 if burst_idx > self._last_idx else -1
            self._last_idx  = burst_idx

        with self._lock:
            if burst_idx in self._cache:
                self._cache.move_to_end(burst_idx)
                burst = self._cache[burst_idx]
            else:
                burst = None

        if burst is None:
            # Cache miss — load synchronously, then prefetch around new position.
            burst = self._load(burst_idx)
            with self._lock:
                self._pending.discard(burst_idx)
                self._cache[burst_idx] = burst
                self._cache.move_to_end(burst_idx)
                self._evict()

        self._prefetch_around(burst_idx, self._direction)

        return burst[frame_idx]

    def close(self) -> None:
        self._pool.shutdown(wait=False)

# ---------------------------------------------------------------------------
# Image helpers
# ---------------------------------------------------------------------------

def _normalize_frame(frame: np.ndarray) -> np.ndarray:
    """Percentile-stretch (1, 99) to uint8."""
    arr = np.asarray(frame, dtype=np.float32)
    lo, hi = np.percentile(arr, (1, 99))
    if hi == lo:
        return np.zeros(arr.shape, dtype=np.uint8)
    return np.clip((arr - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8)


def _scale_to_fit(img: np.ndarray, max_dim: int) -> tuple[np.ndarray, float]:
    """Scale img so its largest dimension is at most max_dim."""
    h, w = img.shape[:2]
    scale = min(max_dim / h, max_dim / w, 1.0)
    if scale < 1.0:
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    else:
        scale = 1.0
    return img, scale


def _draw_roi_overlay(
    bgr: np.ndarray,
    boxes: np.ndarray,
    masks: np.ndarray,
    scale: float,
) -> np.ndarray:
    """Semi-transparent mask fills + labeled bounding boxes."""
    overlay = bgr.copy()
    for i, (box, mask) in enumerate(zip(boxes, masks)):
        x1, y1, x2, y2 = (box * scale).astype(int)
        color = ROI_COLORS[i % len(ROI_COLORS)]
        roi_view = overlay[y1:y2, x1:x2]
        scaled_mask = cv2.resize(
            mask.astype(np.uint8),
            (roi_view.shape[1], roi_view.shape[0]),
            interpolation=cv2.INTER_NEAREST,
        )
        roi_view[scaled_mask == 1] = color
    result = cv2.addWeighted(bgr, 0.6, overlay, 0.4, 0)
    for i, box in enumerate(boxes):
        x1, y1, x2, y2 = (box * scale).astype(int)
        color = ROI_COLORS[i % len(ROI_COLORS)]
        cv2.rectangle(result, (x1, y1), (x2, y2), color, 2)
        cv2.putText(result, str(i), (x1, max(y1 - 5, 10)),
                    FONT, FONT_SCALE, color, FONT_THICKNESS, cv2.LINE_AA)
    return result

# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def _make_info_panel(
    width: int,
    img_shape: tuple,
    show_rois: bool,
    n_rois: int | None,
    state: dict | None,
    n_bursts: int | None,
    burst_size: int | None,
) -> np.ndarray:
    panel = np.full((INFO_PANEL_HEIGHT, width, 3), COLOR_BG, dtype=np.uint8)
    h, w = img_shape[:2]
    line1 = f"Image: {w}x{h}"
    if state is not None:
        line1 += f"  |  Burst: {state['burst_idx']}/{n_bursts - 1}  Frame: {state['frame_idx']}/{burst_size - 1}"
    line2 = f"ROIs: {'ON' if show_rois else 'OFF'}"
    if n_rois is not None:
        line2 += f"  ({n_rois} detected)"
    cv2.putText(panel, line1, (8, 17), FONT, FONT_SCALE, COLOR_TEXT, FONT_THICKNESS, cv2.LINE_AA)
    cv2.putText(panel, line2, (8, 38), FONT, FONT_SCALE,
                (0, 220, 0) if show_rois else COLOR_TEXT, FONT_THICKNESS, cv2.LINE_AA)
    return panel


def _make_keymap_panel(width: int) -> np.ndarray:
    panel = np.full((KEYMAP_HEIGHT, width, 3), COLOR_KEYMAP_BG, dtype=np.uint8)
    cv2.putText(panel, KEYMAP_LABEL, (8, 20), FONT, FONT_SCALE, COLOR_TEXT, FONT_THICKNESS, cv2.LINE_AA)
    return panel


def render_window(
    frame: np.ndarray,
    scale: float,
    img_shape: tuple,
    show_rois: bool,
    boxes: np.ndarray | None,
    masks: np.ndarray | None,
    state: dict | None,
    n_bursts: int | None,
    burst_size: int | None,
) -> np.ndarray:
    """Pure render function: current frame → canvas numpy array (BGR)."""
    gray = _normalize_frame(frame)
    bgr_full = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    bgr_scaled, _ = _scale_to_fit(bgr_full, DISPLAY_MAX)

    if show_rois and boxes is not None and masks is not None:
        frame_panel = _draw_roi_overlay(bgr_scaled, boxes, masks, scale)
    else:
        frame_panel = bgr_scaled

    width  = frame_panel.shape[1]
    n_rois = len(boxes) if boxes is not None else None

    info_panel   = _make_info_panel(width, img_shape, show_rois, n_rois, state, n_bursts, burst_size)
    keymap_panel = _make_keymap_panel(width)

    return np.concatenate([info_panel, frame_panel, keymap_panel], axis=0)

# ---------------------------------------------------------------------------
# State transitions
# ---------------------------------------------------------------------------

def update_state(state: dict, key: int, n_bursts: int, burst_size: int) -> dict:
    b, f = state['burst_idx'], state['frame_idx']
    if key == KEY_NEXT_FRAME:
        f += 1
        if f >= burst_size:
            f = 0
            b = (b + 1) % n_bursts
    elif key == KEY_PREV_FRAME:
        f -= 1
        if f < 0:
            b = (b - 1) % n_bursts
            f = burst_size - 1
    elif key == KEY_NEXT_BURST:
        b = (b + 1) % n_bursts
        f = 0
    elif key == KEY_PREV_BURST:
        b = (b - 1) % n_bursts
        f = 0
    return {'burst_idx': b, 'frame_idx': f}

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Whole-image viewer with optional ROI overlay")
    parser.add_argument("--image", default=None,
                        help="Path to .npy image array (2D [H,W] or 4D [n_bursts,burst_size,H,W]). "
                             "If omitted and -d is given, reads NDTiff files lazily.")
    parser.add_argument("--rois",  default=None, help="Path to rois.npy bounding boxes [N, 4]")
    parser.add_argument("--masks", default=None, help="Path to masks.npy segmentation masks [N, H, W]")
    parser.add_argument("-d", "--dir", default=None, dest="dir_data",
                        help="Data directory: source for lazy NDTiff loading and/or rois/masks resolution")
    parser.add_argument("--viewer-cfg", default=None, dest="viewer_cfg",
                        help=f"Path to viewer config (default: {DEFAULT_VIEWER_CFG})")
    args = parser.parse_args()

    cfg_path = Path(args.viewer_cfg) if args.viewer_cfg else None

    # ------------------------------------------------------------------
    # Resolve data source
    # ------------------------------------------------------------------
    reader = None   # BurstImageReader  (lazy path)
    array  = None   # np.ndarray        (eager path)

    if args.image is None and args.dir_data is not None:
        # Lazy: read NDTiff bursts on demand
        print(f"Lazy mode: reading NDTiff bursts from {args.dir_data}")
        try:
            reader = BurstImageReader(args.dir_data)
        except Exception as e:
            print(f"Error initialising BurstImageReader: {e}", file=sys.stderr)
            sys.exit(1)
        print(f"  n_bursts={reader.n_bursts}  burst_size={reader.burst_size}  shape={reader.img_shape}")
        has_bursts = True
        img_shape  = reader.img_shape
        n_bursts   = reader.n_bursts
        burst_size = reader.burst_size

    else:
        # Eager: load .npy file
        if args.image is not None:
            image_path = args.image
        else:
            tmp_path = path_tmp_image_data()
            if tmp_path.exists():
                image_path = tmp_path
            else:
                print(
                    f"Error: no image provided and no data dir given. "
                    f"Pass -d <data_dir> for lazy loading or --image <path> for a .npy file.",
                    file=sys.stderr,
                )
                sys.exit(1)

        try:
            array = np.load(image_path, mmap_mode='r')
        except FileNotFoundError:
            print(f"Error: image file not found: {image_path}", file=sys.stderr)
            sys.exit(1)

        print(f"Loaded image: shape={array.shape}  dtype={array.dtype}")

        if array.ndim not in (2, 4):
            print(f"Error: expected 2D [H,W] or 4D [n_bursts,burst_size,H,W], got shape {array.shape}",
                  file=sys.stderr)
            sys.exit(1)

        has_bursts = array.ndim == 4
        img_shape  = array.shape[-2:] if has_bursts else array.shape
        n_bursts   = array.shape[0] if has_bursts else None
        burst_size = array.shape[1] if has_bursts else None

    _init_keybindings(cfg_path, has_bursts)

    # Pre-compute display scale from the first frame (stable window size)
    if reader is not None:
        first_frame = reader.get_frame(0, 0)
    elif has_bursts:
        first_frame = np.asarray(array[0, 0])
    else:
        first_frame = np.asarray(array)
    _, scale = _scale_to_fit(_normalize_frame(first_frame), DISPLAY_MAX)

    # ------------------------------------------------------------------
    # Resolve ROI / mask paths
    # ------------------------------------------------------------------
    rois_path  = args.rois  or (str(path_rois(args.dir_data))  if args.dir_data else None)
    masks_path = args.masks or (str(path_masks(args.dir_data)) if args.dir_data else None)

    boxes = None
    masks = None
    if rois_path is not None:
        try:
            boxes = np.load(rois_path)
            print(f"Loaded rois: shape={boxes.shape}")
        except FileNotFoundError:
            print(f"Warning: rois file not found: {rois_path}", file=sys.stderr)
    if masks_path is not None:
        try:
            masks = np.load(masks_path)
            print(f"Loaded masks: shape={masks.shape}")
        except FileNotFoundError:
            print(f"Warning: masks file not found: {masks_path}", file=sys.stderr)

    show_rois = boxes is not None and masks is not None
    state     = {'burst_idx': 0, 'frame_idx': 0} if has_bursts else None

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------
    cv2.namedWindow("image_viewer", cv2.WINDOW_AUTOSIZE)

    while True:
        # Get current frame from whichever source is active
        if reader is not None:
            frame = reader.get_frame(state['burst_idx'], state['frame_idx'])
        elif has_bursts:
            frame = np.asarray(array[state['burst_idx'], state['frame_idx']])
        else:
            frame = np.asarray(array)

        canvas = render_window(frame, scale, img_shape, show_rois, boxes, masks,
                               state, n_bursts, burst_size)
        cv2.imshow("image_viewer", canvas)

        key = cv2.waitKey(0) & 0xFF
        if key == KEY_QUIT or key == 27:
            break
        elif key == KEY_TOGGLE_ROIS and boxes is not None and masks is not None:
            show_rois = not show_rois
        elif has_bursts:
            state = update_state(state, key, n_bursts, burst_size)

    if reader is not None:
        reader.close()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
