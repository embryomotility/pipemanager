#!/usr/bin/env python3
"""
@name: load_shared_data.py
@description: Loads and stages image burst data and ROI masks into shared memory
    (/dev/shm) so downstream pipeline steps can memory-map them without repeated
    disk I/O. Provides real-data loaders (struct_burst_roi, struct_burst_masks) and
    synthetic data generators for testing (struct_burst_roi_random,
    struct_burst_roi_linear, struct_burst_masks_square), plus corresponding
    rm_* functions to free the shared-memory files when a pipeline step is done.

    Usage (CLI):
        python load_shared_data.py -m <mode> -d <data_dir> [-c <config>] [-t <image_type>]

    Modes:
        detection_image           -- Load single frame from NDTiff and save to /dev/shm
        struct_burst_roi          -- Load real bursts from NDTiff files into /dev/shm
        struct_burst_masks        -- Copy real ROI masks into /dev/shm
        rm_struct_burst_roi       -- Delete /dev/shm burst data file
        rm_struct_burst_masks     -- Delete /dev/shm masks file
        struct_burst_roi_random   -- Generate random uint32 burst data (synthetic)
        struct_burst_roi_linear   -- Generate linearly increasing burst data (synthetic)
        struct_burst_masks_square -- Generate square-mask synthetic masks

@author: Christopher Brittin
@email: "cabrittin"+ <at>+ "gmail"+ "."+ "com"
@date:
"""

import os
import sys
from configparser import ConfigParser,ExtendedInterpolation
import argparse
from inspect import getmembers,isfunction
import numpy as np
import numpy.lib.format as npf
import concurrent.futures
from tqdm import tqdm

from pipemanager import aux,config_parser
from pipemanager.dstruct import DataPtr
from pipemanager.imgstruct import NDTiff, NDTiffGrid

def detection_image(
        config: str,
        image_type: str,
        data_dir: str,
        ipath: str,
        **kwargs) -> None:
    """Load a single frame from the first NDTiff burst and write it to shared memory.

    Reads the first frame of the first burst in `data_dir` and saves it as a
    numpy array for use by downstream detection steps.

    Args:
        config: Path to the .ini config file (unused; accepted for CLI uniformity).
        image_type: Imaging type key (unused; accepted for CLI uniformity).
        data_dir: Root data directory containing the NDTiff burst files.
        ipath: Output path for the saved image array. Defaults to
            `/dev/shm/burst_data.npy` if not provided.
    """
    D = DataPtr(data_dir)
    I = NDTiff(D(0))
    img = I(0)
    np.save(ipath, img)
    print(f'Loaded detection image to {ipath}')
   


def _load_burst_image(args):
    """Worker: load one full-frame burst (no ROI cropping). Module-level for pickling."""
    idx, ipath = args
    I = NDTiff(ipath)
    frames = np.array(I.A)  # (burst_size, H, W)
    return idx, frames


def struct_burst_image(
        config: str,
        image_type: str,
        data_dir: str,
        ipath: str = None,
        **kwargs) -> None:
    """Load all bursts as full-frame images and write them to shared memory.

    Reads every frame from every burst in `data_dir` (no ROI cropping) and
    writes the result as a memory-mapped numpy array with shape
    (n_bursts, burst_size, H, W).

    Args:
        config: Path to the .ini config file (unused; accepted for CLI uniformity).
        image_type: Imaging type key (unused; accepted for CLI uniformity).
        data_dir: Root data directory containing the NDTiff burst files.
        ipath: Output path for the saved array. Defaults to
            `/dev/shm/image_data.npy` if not provided.
    """
    D = DataPtr(data_dir)
    I = NDTiff(D(0))
    n_bursts = len(D)
    burst_size = I.stack_size
    first_frame = np.array(I(0))
    H, W = first_frame.shape[-2], first_frame.shape[-1]
    dtype = first_frame.dtype

    zpath = aux.path_tmp_image_data() if ipath is None else ipath
    Z = npf.open_memmap(zpath, mode='w+', dtype=dtype,
                        shape=(n_bursts, burst_size, H, W))

    n_workers = min(os.cpu_count(), n_bursts)
    work_items = [(idx, burst_ipath) for idx, burst_ipath in enumerate(D)]

    with concurrent.futures.ProcessPoolExecutor(max_workers=n_workers) as pool:
        for idx, burst_data in tqdm(
                pool.map(_load_burst_image, work_items),
                total=n_bursts, desc='# Bursts processed:'):
            Z[idx] = burst_data

    Z.flush()
    print(f'Saved to {zpath}')

    zbytes = Z.nbytes / (1024**3)
    print(f'Size of saved data: {zbytes:.2f} GB')


def _load_burst(args):
    """Worker: load one burst and extract all ROIs. Module-level for pickling."""
    idx, ipath, rois, roi_y, roi_x = args
    I = NDTiff(ipath)
    frames = np.array(I.A)          # single dask compute: (size_burst, H, W)
    n_rois = rois.shape[0]
    size_burst = frames.shape[0]
    result = np.empty((n_rois, size_burst, roi_y, roi_x), dtype=frames.dtype)
    for rdx, roi in enumerate(rois.astype(int)):
        result[rdx] = frames[:, roi[1]:roi[3], roi[0]:roi[2]]
    return idx, result


def struct_burst_roi(
        config: str,
        image_type: str,
        data_dir: str,
        **kwargs) -> None:
    """Load all bursts from NDTiff files and write them to shared memory.

    Reads ROIs and burst images from `data_dir`, extracts each ROI crop from
    every frame in every burst in parallel, and writes the result as a
    memory-mapped numpy array at `/dev/shm/burst_data.npy` with shape
    (n_rois, n_bursts, size_burst, roi_y, roi_x).

    Args:
        config: Path to the .ini config file.
        image_type: Imaging type key used by config_parser (e.g. 'standard').
        data_dir: Root data directory containing rois.npy, masks.npy, and
            the NDTiff burst files indexed by DataPtr.
    """
    cfg = config_parser.config(config,image_type)
    rois = np.load(aux.path_rois(data_dir))
    (roi_x,roi_y) = config_parser.roi_dims(cfg)
    masks = np.load(aux.path_masks(data_dir))

    D = DataPtr(data_dir)
    I = NDTiff(D(0))
    n_rois = rois.shape[0]
    n_bursts = len(D)
    size_burst = I.stack_size

    # Pre-create output directly on /dev/shm as a memmap — no final np.save needed
    zpath = aux.path_tmp_burst_data()
    Z = npf.open_memmap(zpath, mode='w+', dtype=np.uint32,
                        shape=(n_rois, n_bursts, size_burst, roi_y, roi_x))

    n_workers = min(os.cpu_count(), n_bursts)
    work_items = [(idx, ipath, rois, roi_y, roi_x) for idx, ipath in enumerate(D)]

    with concurrent.futures.ProcessPoolExecutor(max_workers=n_workers) as pool:
        for idx, burst_data in tqdm(
                pool.map(_load_burst, work_items),
                total=n_bursts, desc='# Bursts processed:'):
            Z[:, idx, :, :, :] = burst_data

    Z.flush()
    print(f'Saved to {zpath}')

    zbytes = Z.nbytes / (1024**3)
    print(f'Size of saved data: {zbytes:.2f} GB')


def struct_burst_roi_random(
        config: str,
        image_type: str,
        data_dir: str,
        num_roi: int = 10,
        num_burst: int = 181,
        burst_size: int = 21,
        H: int = 128,
        W: int = 128,
        **kwargs) -> None:
    """Write synthetic random uint32 burst data to shared memory.

    Fills a memory-mapped array at `/dev/shm/burst_data.npy` with uniform
    random integers in [0, 65535], shape (num_roi, num_burst, burst_size, H, W).
    Intended for testing pipeline steps that consume burst data without needing
    real images.

    Args:
        config: Path to the .ini config file (unused; accepted for CLI uniformity).
        image_type: Imaging type key (unused; accepted for CLI uniformity).
        data_dir: Data directory (unused; accepted for CLI uniformity).
        num_roi: Number of ROIs (default 10).
        num_burst: Number of bursts (default 181).
        burst_size: Frames per burst (default 21).
        H: ROI height in pixels (default 128).
        W: ROI width in pixels (default 128).
    """
    zpath = aux.path_tmp_burst_data()
    Z = npf.open_memmap(zpath, mode='w+', dtype=np.uint32,
                        shape=(num_roi, num_burst, burst_size, H, W))

    rng = np.random.default_rng()
    Z[:] = rng.integers(0, 65536, size=(num_roi, num_burst, burst_size, H, W), dtype=np.uint32)

    Z.flush()
    print(f'Saved to {zpath}')

    zbytes = Z.nbytes / (1024**3)
    print(f'Size of saved data: {zbytes:.2f} GB')


def struct_burst_roi_linear(
        config: str,
        image_type: str,
        data_dir: str,
        num_roi: int = 10,
        num_burst: int = 181,
        burst_size: int = 21,
        H: int = 128,
        W: int = 128,
        **kwargs) -> None:
    """Write synthetic linearly increasing burst data to shared memory.

    Fills a memory-mapped array at `/dev/shm/burst_data.npy` with values that
    increase linearly across frames: pixel value at frame i equals i * rate,
    where rate is 10 inside a centered 60x60 square and 1 elsewhere. Shape is
    (num_roi, num_burst, burst_size, H, W). Intended for testing motion or
    intensity-gradient detection in pipeline steps.

    Args:
        config: Path to the .ini config file (unused; accepted for CLI uniformity).
        image_type: Imaging type key (unused; accepted for CLI uniformity).
        data_dir: Data directory (unused; accepted for CLI uniformity).
        num_roi: Number of ROIs (default 10).
        num_burst: Number of bursts (default 181).
        burst_size: Frames per burst (default 21).
        H: ROI height in pixels (default 128).
        W: ROI width in pixels (default 128).
    """
    # Build per-pixel increment rate: 10 inside square mask, 1 outside
    rate = np.ones((H, W), dtype=np.uint32)
    cy, cx = H // 2, W // 2
    rate[cy-30:cy+30, cx-30:cx+30] = 10

    # (burst_size, H, W): value at index i = i * rate
    increments = np.arange(burst_size, dtype=np.uint32)[:, None, None] * rate[None, :, :]

    zpath = aux.path_tmp_burst_data()
    Z = npf.open_memmap(zpath, mode='w+', dtype=np.uint32,
                        shape=(num_roi, num_burst, burst_size, H, W))

    Z[:] = increments[None, None, :, :, :]

    Z.flush()
    print(f'Saved to {zpath}')

    zbytes = Z.nbytes / (1024**3)
    print(f'Size of saved data: {zbytes:.2f} GB')


def rm_struct_burst_roi(
        config: str,
        image_type: str,
        data_dir: str,
        **kwargs) -> None:
    """Delete the burst data file from shared memory (/dev/shm/burst_data.npy).

    Call this after downstream pipeline steps are done consuming the burst data
    to free shared memory.

    Args:
        config: Path to the .ini config file (unused; accepted for CLI uniformity).
        image_type: Imaging type key (unused; accepted for CLI uniformity).
        data_dir: Data directory (unused; accepted for CLI uniformity).
    """
    zpath = aux.path_tmp_burst_data()
    os.remove(zpath)
    print(f'Deleted {zpath}')


def struct_burst_masks(
        config: str,
        image_type: str,
        data_dir: str,
        **kwargs) -> None:
    """Copy real ROI masks from `data_dir` into shared memory.

    Loads masks.npy from `data_dir` and saves it to `/dev/shm/masks.npy` so
    downstream steps can memory-map it without hitting the data filesystaux.

    Args:
        config: Path to the .ini config file (unused; accepted for CLI uniformity).
        image_type: Imaging type key (unused; accepted for CLI uniformity).
        data_dir: Root data directory containing masks.npy.
    """
    masks = np.load(aux.path_masks(data_dir))
    mpath = aux.path_tmp_masks()
    
    np.save(mpath,masks)
    print(f'Saved to {mpath}')
    mbytes = masks.nbytes / (1024)
    print(f'Size of saved data: {mbytes:.2f} KB')

def struct_burst_masks_square(
        config: str,
        image_type: str,
        data_dir: str,
        num_rois: int = 10,
        H: int = 128,
        W: int = 128,
        **kwargs) -> None:
    """Write synthetic square ROI masks to shared memory (/dev/shm/masks.npy).

    Creates boolean masks of shape (num_rois, H, W) with a centered 60x60
    square set to True and all other pixels False. Intended for use with
    synthetic burst data generators.

    Args:
        config: Path to the .ini config file (unused; accepted for CLI uniformity).
        image_type: Imaging type key (unused; accepted for CLI uniformity).
        data_dir: Data directory (unused; accepted for CLI uniformity).
        num_rois: Number of ROIs / masks to generate (default 10).
        H: Mask height in pixels (default 128).
        W: Mask width in pixels (default 128).
    """
    masks = np.zeros((num_rois, H, W), dtype=bool)
    cy, cx = H // 2, W // 2
    masks[:, cy-30:cy+30, cx-30:cx+30] = True

    mpath = aux.path_tmp_masks()
    np.save(mpath, masks)
    print(f'Saved to {mpath}')
    mbytes = masks.nbytes / 1024
    print(f'Size of saved data: {mbytes:.2f} KB')


def l1_background(
        config: str,
        image_type: str,
        data_dir: str,
        ipath: str = None,
        num_bg_frames: int = 100,
        **kwargs) -> None:
    """Compute a background image from the first frames of the L1 NDTiffGrid and save to RAM.

    Reads the NDTiff grid pointed to by ``<data_dir>/bf_pointer``, averages
    the first ``num_bg_frames`` raw frames, and writes the result to *ipath*
    (default: ``/dev/shm/l1_background.npy``).  The saved array has the same
    dtype as the raw frames and shape ``(H, W)`` of the full stitched grid.

    Args:
        config: Path to the .ini config file (unused; accepted for CLI uniformity).
        image_type: Imaging type key (unused; accepted for CLI uniformity).
        data_dir: Root data directory; must contain a ``bf_pointer`` file or
            symlink pointing to the NDTiff grid directory.
        ipath: Output path for the background array.  Defaults to
            ``/dev/shm/l1_background.npy`` if not provided.
        num_bg_frames: Number of frames to average for background estimation
            (default 100).
    """
    image_path = aux.path_bf_pointer(data_dir)
    grid = NDTiffGrid(image_path)
    n = min(num_bg_frames, grid.sequence_size())
    frames = np.stack([grid._get_raw(i) for i in range(n)], axis=0)
    bg = frames.mean(axis=0)
    out = aux.path_tmp_l1_background() if ipath is None else ipath
    np.save(out, bg)
    print(f'Saved L1 background ({n} frames) to {out}')


def rm_struct_burst_masks(
        config: str,
        image_type: str,
        data_dir: str,
        **kwargs) -> None:
    """Delete the masks file from shared memory (/dev/shm/masks.npy).

    Call this after downstream pipeline steps are done consuming the masks
    to free shared memory.

    Args:
        config: Path to the .ini config file (unused; accepted for CLI uniformity).
        image_type: Imaging type key (unused; accepted for CLI uniformity).
        data_dir: Data directory (unused; accepted for CLI uniformity).
    """
    mpath = aux.path_tmp_masks()
    os.remove(mpath)
    print(f'Deleted {mpath}')




if __name__=="__main__":
    MODES = {name: obj for name, obj in getmembers(sys.modules[__name__]) if isfunction(obj)}

    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)

    parser.add_argument('-m','--mode',
                        action = 'store',
                        choices = list(MODES.keys()),
                        required = True,
                        help = 'Function call')

    parser.add_argument('-c','--config',
                dest = 'config',
                action = 'store',
                default = aux.EMOTILITY_CFG,
                required = False,
                help = 'Path to .ini config file')

    parser.add_argument('-t','--image_type',
                dest = 'image_type',
                action = 'store',
                default = 'standard',
                required = False,
                help = 'Imaging type')

    parser.add_argument('-d','--dir',
                dest = 'data_dir',
                action = 'store',
                default = None,
                required = False,
                help = 'Data directory')

    parser.add_argument('-o','--ipath',
                dest = 'ipath',
                action = 'store',
                default = None,
                required = False,
                help = 'Output path for saved image array (detection_image mode)')

    args = parser.parse_args()
    MODES[args.mode](**vars(args))


