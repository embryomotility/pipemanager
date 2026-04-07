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
from typing import Generator, Any
    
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



