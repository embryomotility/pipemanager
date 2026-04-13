"""
@name: embryo_motility.imgstruct.py
@description:                  
Classes for handling image structures

@author: Christopher Brittin   
@email: "cabrittin"+ <at>+ "gmail"+ "."+ "com"
@date: 
"""
import io
import contextlib
import numpy as np
import numpy.typing as npt
from typing import Generator, Any, Optional
from pathlib import Path

from ndstorage import Dataset

def array_16bit_to_8bit(a,display_min=None,display_max=None):
    # If already 8bit, return array
    if a.dtype == 'uint8': return a
    a = np.array(a,copy=True)
    if display_min is None: display_min = np.amin(a)
    if display_max is None: display_max = np.amax(a)
    a.clip(display_min, display_max, out=a)
    a -= display_min
    np.floor_divide(a, (display_max - display_min + 1) / 256,
                    out=a, casting='unsafe')
    return a.astype('uint8') 



class NDTiff():
    def __init__(self,image_path,**kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            self.A = Dataset(str(image_path)).as_array()
            if len(self.A.shape) == 4 and self.A.shape[0] == 1:
                self.A = np.squeeze(self.A,axis=0)
            elif len(self.A.shape) == 6:
                self.A = np.squeeze(self.A,axis=(0,2,3))
        
            self.stack_size = self.A.shape[0]
            self.shape = (self.A.shape[1],self.A.shape[2])

    def __getitem__(self,idx):
        return np.array(self.A[idx,:,:])
    
    def __call__(self,idx):
        return array_16bit_to_8bit(self[idx])
    

class NDTiffGrid:
    """4-camera tiled NDTiff grid loader.

    Loads a grid NDTiff acquisition and reconstructs each full frame by
    concatenating 4 camera tiles into a 2×2 mosaic with configurable overlap
    trimming. Camera order alternates between even and odd frames to account
    for bidirectional scanning.

    Args:
        image_path: Path to the NDTiff grid directory (or a ``bf_pointer``
            symlink that resolves to it).
        overlap: Pixels to trim on each shared edge when stitching tiles
            (default 40).
        background: Optional ``(H, W)`` array to subtract from each raw frame
            *before* 8-bit conversion.  When ``None`` no subtraction is done.
    """

    def __init__(
        self,
        image_path: str | Path,
        overlap: int = 40,
        background: Optional[np.ndarray] = None,
    ) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            raw = Dataset(str(image_path)).as_array()
        # Expected shape: (4, N, tile_H, tile_W); squeeze out any singleton dims
        # that ndstorage may add (e.g. channel axis).
        while raw.ndim > 4 and raw.shape[0] == 1:
            raw = np.squeeze(raw, axis=0)
        self._A = raw  # shape (4, N, tile_H, tile_W)
        self.overlap = overlap
        self._background = background

    def _get_raw(self, idx: int) -> np.ndarray:
        """Return the raw (pre-8bit) stitched frame at *idx*.

        Camera tile order alternates between even and odd frames to match
        bidirectional scanning.
        """
        iorder = [0, 1, 2, 3] if idx % 2 == 0 else [3, 2, 1, 0]
        ov = self.overlap
        top = np.concatenate(
            (
                np.array(self._A[iorder[0], idx, :, :]),
                np.array(self._A[iorder[3], idx, :, ov:]),
            ),
            axis=1,
        )
        bot = np.concatenate(
            (
                np.array(self._A[iorder[1], idx, ov:, :]),
                np.array(self._A[iorder[2], idx, ov:, ov:]),
            ),
            axis=1,
        )
        img = np.concatenate((top, bot), axis=0)
        if self._background is not None:
            img = img.astype(np.float32) - self._background
            img = np.clip(img, 0, None)
        return img

    def __getitem__(self, idx: int) -> np.ndarray:
        """Return the stitched 8-bit frame at *idx*."""
        return array_16bit_to_8bit(self._get_raw(idx))

    def __len__(self) -> int:
        return self.sequence_size()

    def sequence_size(self) -> int:
        """Total number of time-point frames."""
        return int(self._A.shape[1])

    def array_shape(self) -> tuple[int, int]:
        """``(H, W)`` of the full stitched frame."""
        tile_H = self._A.shape[2]
        tile_W = self._A.shape[3]
        return (2 * tile_H - self.overlap, 2 * tile_W - self.overlap)


def iter_rois(
        I : NDTiff, 
        rois: np.ndarray) -> Generator[tuple[int, int, npt.NDArray[Any]], None, None]:
    for idx in range(I.stack_size):
        for rdx,roi in enumerate(rois):
            #print(roi)
            col_slice = slice(roi[0],roi[2])
            row_slice = slice(roi[1],roi[3]) 
            #print(row_slice,col_slice,I.shape)
            yield idx,rdx,np.array(I.A[idx,row_slice,col_slice])
            


if __name__=="__main__":
    import argparse
    from embryo_motility.dstruct import DataPtr 

    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)

    parser.add_argument('data_dir',
                        action = 'store',
                        help = 'Function call')
    
    args = parser.parse_args()

    
    D = DataPtr(args.data_dir)
    I = NDTiff(D(0))

    print(f'Image shape {I.shape()}')

    print('Smoke test passed!')



