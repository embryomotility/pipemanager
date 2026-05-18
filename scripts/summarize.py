#!/usr/bin/env python3

"""
@name: summarize.py
@description: Aggregates per-embryo results from intermediary pipeline files
into a single summary CSV.

The summary collects fold and hatch indices from their respective processing
files, model fit parameters, and sets default flags for downstream analysis.

Output columns
--------------
embryo, fold, hatch, A, alpha, beta, B, gamma, T1, T2, hatch_time,
cv0, cv1, cv2, process_discard, analysis_flag

Modes
-----
run  : Build summary and save to disk.
pipe : Pipeline mode with status logging (writes to pipe_status.csv).

Usage
-----
    python summarize.py -m run  -d <data_dir> [-c <config.ini>] [-t <image_type>]
    python summarize.py -m pipe -d <data_dir> [-c <config.ini>] [-t <image_type>]

Environment
-----------
EMOTILITY_CFG : Path to the default .ini config file (overridden by -c).

@author: Christopher Brittin
@email: "cabrittin"+ <at>+ "gmail"+ "."+ "com"
@date:
"""

import sys
import argparse
from inspect import getmembers, isfunction
from typing import Optional
import logging

import pandas as pd

import embryo_motility as em
from embryo_motility.logging import update_pipe, setup_logger


def run(
        config: str,
        image_type: str,
        data_dir: str,
        logger: Optional[logging.Logger] = None,
        **kwargs) -> None:
    """Aggregate intermediary results into a summary CSV.

    Reads fold stage, hatch index, and model fit files, then joins them by
    embryo index into a single summary row per embryo.  Only embryos present
    in model_fit.csv (i.e. not flagged for QC) appear in the output.

    Output file
    -----------
    * ``<data_dir>/summary.csv`` — one row per embryo with columns:
      ``embryo``, ``fold``, ``hatch``, ``A``, ``alpha``, ``beta``, ``B``,
      ``gamma``, ``T1``, ``T2``, ``hatch_time``, ``cv0``, ``cv1``, ``cv2``,
      ``process_discard``, ``analysis_flag``.

    Parameters
    ----------
    config : str
        Path to the ``.ini`` config file.
    image_type : str
        Section key within the config (e.g. ``'embryo_bf'``).
    data_dir : str
        Root data directory.
    logger : logging.Logger, optional
        Logger instance; created if not provided.
    **kwargs
        Ignored; absorbs extra arguments from ``argparse.Namespace``.
    """
    if logger is None:
        logger = setup_logger(data_dir, 'summarize')

    fold_path = em.path_fold_stage(data_dir)
    logger.info(f'Loading fold stage: {fold_path}')
    fold_df = pd.read_csv(fold_path)
    fold_col = 'corr_t_fold_burst' if 'corr_t_fold_burst' in fold_df.columns else 't_fold_burst'

    hatch_path = em.path_hatch_index(data_dir)
    logger.info(f'Loading hatch index: {hatch_path}')
    hatch_df = pd.read_csv(hatch_path)
    hatch_col = 'corr_hatch_burst_index' if 'corr_hatch_burst_index' in hatch_df.columns else 'hatch_burst_index'

    fit_path = em.path_model_fit(data_dir)
    logger.info(f'Loading model fit: {fit_path}')
    fit_df = pd.read_csv(fit_path)

    rows = []
    for _, fit_row in fit_df.iterrows():
        idx = int(fit_row['embryo_idx'])

        fold_row = fold_df[fold_df['embryo_idx'] == idx]
        hatch_row = hatch_df[hatch_df['embryo_idx'] == idx]

        fold_val = int(fold_row[fold_col].iloc[0]) if not fold_row.empty else None
        hatch_val = int(hatch_row[hatch_col].iloc[0]) if not hatch_row.empty else None
        discard_val = int(hatch_row['process_discard'].iloc[0]) \
            if not hatch_row.empty and 'process_discard' in hatch_row.columns else 0

        rows.append({
            'embryo': idx,
            'fold': fold_val,
            'hatch': hatch_val,
            'A': fit_row['A'],
            'alpha': fit_row['alpha'],
            'beta': fit_row['beta'],
            'B': fit_row['B'],
            'gamma': fit_row['gamma'],
            'T1': fit_row['T1'],
            'T2': fit_row['T2'],
            'hatch_time': fit_row['hatch_time'],
            'cv0': fit_row['cv0'],
            'cv1': fit_row['cv1'],
            'cv2': fit_row['cv2'],
            'process_discard': discard_val,
            'analysis_flag': int(fit_row['fit_flag']) if 'fit_flag' in fit_row.index else 0,
        })

    summary = pd.DataFrame(rows, columns=[
        'embryo', 'fold', 'hatch', 'A', 'alpha', 'beta', 'B', 'gamma',
        'T1', 'T2', 'hatch_time', 'cv0', 'cv1', 'cv2',
        'process_discard', 'analysis_flag',
    ])

    out_path = em.path_summary(data_dir)
    summary.to_csv(out_path, index=False)
    logger.info(f'Saved summary ({len(summary)} embryos) to: {out_path}')


def pipe(
        config: str,
        image_type: str,
        data_dir: str,
        pipe_status: str,
        pipe_tag: str,
        **kwargs) -> None:

    assert pipe_status is not None, "Path to pipe status is not specified, use --pipe_status"
    assert pipe_tag is not None, "Pipe tag is not specified, use --pipe_tag"

    logger = setup_logger(data_dir, 'embryo-summarize')
    logger.info("Initiating...")
    run(config, image_type, data_dir, logger=logger)
    update_pipe(pipe_status, pipe_tag, 'completed', 1)
    logger.info("Completed.")


if __name__ == "__main__":
    MODES = {name: obj for name, obj in getmembers(sys.modules[__name__]) if isfunction(obj)}

    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)

    parser.add_argument('-m', '--mode',
                        action='store',
                        choices=list(MODES.keys()),
                        required=True,
                        help='Function call')

    parser.add_argument('-c', '--config',
                        dest='config',
                        action='store',
                        default=em.EMOTILITY_CFG,
                        required=False,
                        help='Path to .ini config file')

    parser.add_argument('-t', '--image_type',
                        dest='image_type',
                        action='store',
                        default='standard',
                        required=False,
                        help='Imaging type')

    parser.add_argument('-d', '--dir',
                        dest='data_dir',
                        action='store',
                        default=None,
                        required=True,
                        help='Data directory')

    parser.add_argument('--pipe_status',
                        dest='pipe_status',
                        action='store',
                        default=None,
                        required=False,
                        help='Path to pipe status file.')

    parser.add_argument('--pipe_tag',
                        dest='pipe_tag',
                        action='store',
                        default=None,
                        required=False,
                        help='Pipe tag')

    args = parser.parse_args()
    MODES[args.mode](**vars(args))
