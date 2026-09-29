#!/usr/bin/env python
"""Save the first frame of a dataset with only red ROI boxes (no segmentation).

Usage:
    python first_frame_boxes.py <data_dir> [-o OUTPUT] [--labels]

Default output: <data_dir>/validation/embryo_detection_boxes.png
Refuses to overwrite an existing file.
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

from pipemanager.dstruct import DataPtr
from pipemanager.imgstruct import NDTiff

RED_BGR = (0, 0, 255)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("data_dir")
    parser.add_argument("-o", "--output", default=None)
    parser.add_argument("--labels", action="store_true", help="draw ROI index numbers")
    args = parser.parse_args()

    data_dir = Path(args.data_dir)
    out_path = (
        Path(args.output)
        if args.output
        else data_dir / "validation" / "embryo_detection_boxes.png"
    )
    if out_path.exists():
        sys.exit(f"Refusing to overwrite existing file: {out_path}")

    img = NDTiff(DataPtr(str(data_dir))(0))(0)  # 8-bit first frame, (H, W)
    rois = np.load(data_dir / "processing" / "rois.npy")  # (N,4) x1,y1,x2,y2

    out = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    for i, (x1, y1, x2, y2) in enumerate(rois.astype(int)):
        cv2.rectangle(out, (x1, y1), (x2, y2), RED_BGR, 2)
        if args.labels:
            cv2.putText(out, str(i), (x1, max(y1 - 5, 10)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, RED_BGR, 2)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), out)
    print(f"Wrote {out_path} ({len(rois)} boxes)")


if __name__ == "__main__":
    main()
