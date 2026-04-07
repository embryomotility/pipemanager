"""
@name: embryo_motilit.dstruct.py
@description:                  
Classes for navigating data directory structures

@author: Christopher Brittin   
@email: "cabrittin"+ <at>+ "gmail"+ "."+ "com"
@date: 
"""


from path import Path
from natsort import natsorted
from typing import Generator

from .aux import path_bf_pointer


class DataPtr:
    def __init__(self,data_path:str) -> None:
        self.root = Path(data_path)
        self.bf_path = path_bf_pointer(self.root)
        self.bf_ptr = natsorted(
                [item for item in self.bf_path.iterdir() if item.is_dir()],
                key=lambda x: x.name
                )

    def __call__(self, idx: int) -> str:
        return self.bf_ptr[idx]
    
    def __len__(self) -> int:
        return len(self.bf_ptr)

    def __iter__(self) ->  Generator[str, None, None]:
        for fpath in self.bf_ptr:
            yield fpath


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)

    parser.add_argument('data_dir',
                        action = 'store',
                        help = 'Function call')
    
    args = parser.parse_args()

    
    D = DataPtr(args.data_dir)

    
    N = len(D.bf_ptr)

    print(f'# of bright field sub directories: {N}')
    print(f'First bright field path: {D(0)}')
    print('Smoke test passed!')
