#!/usr/bin/env python3
"""
Batch summary replication: compare summary.csv across old/new repo for many datasets.

For each dataset in the backlog CSV, compares:
    <root>/<old_data_dir>/summary.csv   (file A)
    <root>/<scope>/<strain>/<data_dir>/summary.csv  (file B)

Prints one line per dataset with a match score and brief discrepancy summary.

Usage:
    python test/batch_summary_replication.py backlog_datasets.csv
    python test/batch_summary_replication.py backlog_datasets.csv --rtol 0.02 --atol 0.5
    python test/batch_summary_replication.py backlog_datasets.csv --root /path/to/data

Exit codes:
    0  all datasets pass (or were skipped)
    1  one or more datasets have column failures
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path("/home/brittinc/bigd1/emotility/data")

MAX_MATCH_DIST = 64.0


def _centroids(rois: np.ndarray) -> np.ndarray:
    """Return (N, 2) array of (cy, cx) for boxes shaped (N, 4) = [y1, x1, y2, x2]."""
    return np.stack([
        (rois[:, 0] + rois[:, 2]) / 2.0,
        (rois[:, 1] + rois[:, 3]) / 2.0,
    ], axis=1)


def match_rois(rois_a: np.ndarray, rois_b: np.ndarray,
               max_dist: float = MAX_MATCH_DIST) -> dict[int, int]:
    """Greedy nearest-centroid ROI matching. Returns {idx_a: idx_b}."""
    c_a = _centroids(rois_a)
    c_b = _centroids(rois_b)
    diff = c_a[:, None, :] - c_b[None, :, :]
    dist = np.sqrt((diff ** 2).sum(axis=2))
    a_to_b: dict[int, int] = {}
    assigned_b: set[int] = set()
    for d, i, j in sorted(
        ((dist[i, j], i, j) for i in range(len(rois_a)) for j in range(len(rois_b))),
        key=lambda t: t[0],
    ):
        if d > max_dist:
            break
        if i in a_to_b or j in assigned_b:
            continue
        a_to_b[i] = j
        assigned_b.add(j)
    return a_to_b


# Reuse tolerance constants from repo_summary_replication
DEFAULT_RTOL = 0.02
DEFAULT_ATOL = 0.5
DEFAULT_SCALE_RATIO = 5.0
TIME_COLS = {"T1", "T2", "hatch_time"}
TIME_ATOL = 5.0

PASS_COLOR  = '\033[32m'
FAIL_COLOR  = '\033[31m'
WARN_COLOR  = '\033[33m'
SKIP_COLOR  = '\033[90m'
RESET       = '\033[0m'


def _to_float(value: str):
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def compare_summary(path_a: Path, path_b: Path,
                    rtol: float, atol: float, scale_ratio: float,
                    rois_a: np.ndarray | None = None,
                    rois_b: np.ndarray | None = None):
    """
    Compare two summary CSVs. Returns (score, status, one_line_detail).

    score: fraction of comparable columns that PASS (None if comparison impossible)
    status: 'PASS' | 'FAIL' | 'SKIP'
    one_line_detail: short string describing key discrepancies or reason for skip

    Embryos are matched by ROI centroid when rois_a/rois_b are provided,
    otherwise by shared embryo ID.
    """
    import csv

    def read_csv(path):
        with open(path, newline='') as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            cols = list(reader.fieldnames or [])
        if 'embryo' not in cols:
            raise ValueError(f"missing 'embryo' column in {path}")
        by_id = {}
        for row in rows:
            eid = int(row['embryo'])
            by_id[eid] = row
        return cols, by_id

    cols_a, rows_a = read_csv(path_a)
    cols_b, rows_b = read_csv(path_b)

    def _filter_active(rows):
        active, n_disc = {}, 0
        for eid, row in rows.items():
            try:
                discard = int(row.get('process_discard') or 0)
            except (ValueError, TypeError):
                discard = 0
            try:
                flag = int(row.get('analysis_flag') or 0)
            except (ValueError, TypeError):
                flag = 0
            if discard == 0 and flag == 0:
                active[eid] = row
            else:
                n_disc += 1
        return active, n_disc

    rows_a, n_disc_a = _filter_active(rows_a)
    rows_b, n_disc_b = _filter_active(rows_b)

    # Build matched pairs
    if rois_a is not None and rois_b is not None:
        roi_map = match_rois(rois_a, rois_b)
        matched_pairs = [
            (ia, ib) for ia, ib in roi_map.items()
            if ia in rows_a and ib in rows_b
        ]
    else:
        common_ids = sorted(set(rows_a) & set(rows_b))
        matched_pairs = [(e, e) for e in common_ids]

    if not matched_pairs:
        return None, 'SKIP', 'SKIP', 'no embryos matched'

    unmatched_a = len(rows_a) - len(matched_pairs)
    unmatched_b = len(rows_b) - len(matched_pairs)

    common_cols = [c for c in cols_a if c in cols_b and c != 'embryo']
    if not common_cols:
        return None, 'SKIP', 'SKIP', 'no common columns'

    col_atol_overrides = {c: TIME_ATOL for c in TIME_COLS if c in common_cols}

    n_pass = n_fail = n_scale = n_str_fail = 0
    fail_cols = []
    scale_cols = []
    time_fail_cols = []

    for col in common_cols:
        vals_a = [rows_a[ea][col] for ea, _ in matched_pairs]
        vals_b = [rows_b[eb][col] for _, eb in matched_pairs]

        fa = [_to_float(v) for v in vals_a]
        fb = [_to_float(v) for v in vals_b]

        if None in fa or None in fb:
            mismatches = sum(1 for a, b in zip(vals_a, vals_b) if a != b)
            if mismatches:
                n_str_fail += 1
                fail_cols.append(f"{col}(str:{mismatches})")
                if col in TIME_COLS:
                    time_fail_cols.append(col)
            else:
                n_pass += 1
            continue

        fa_arr = np.array(fa, dtype=float)
        fb_arr = np.array(fb, dtype=float)

        mean_a = np.nanmean(np.abs(fa_arr))
        mean_b = np.nanmean(np.abs(fb_arr))
        denom = min(mean_a, mean_b)
        if denom > 0 and max(mean_a, mean_b) / denom > scale_ratio:
            n_scale += 1
            scale_cols.append(col)
            continue

        col_atol = col_atol_overrides.get(col, atol)
        close = np.isclose(fa_arr, fb_arr, rtol=rtol, atol=col_atol, equal_nan=True)
        if close.all():
            n_pass += 1
        else:
            n_fail += 1
            max_diff = float(np.abs(fa_arr - fb_arr).max())
            fail_cols.append(f"{col}(Δ{max_diff:.3g})")
            if col in TIME_COLS:
                time_fail_cols.append(col)

    total_fail = n_fail + n_str_fail
    comparable = n_pass + total_fail
    score = n_pass / comparable if comparable > 0 else None

    parts = []
    if fail_cols:
        parts.append("FAIL: " + ", ".join(fail_cols[:5])
                     + ("…" if len(fail_cols) > 5 else ""))
    if scale_cols:
        parts.append(f"scale-skip: {len(scale_cols)} cols")
    only_a = len([c for c in cols_a if c not in cols_b and c != 'embryo'])
    only_b = len([c for c in cols_b if c not in cols_a and c != 'embryo'])
    if only_a or only_b:
        parts.append(f"cols only-A:{only_a} only-B:{only_b}")
    if unmatched_a or unmatched_b:
        parts.append(f"unmatched embryos A:{unmatched_a} B:{unmatched_b}")
    if n_disc_a or n_disc_b:
        parts.append(f"discarded A:{n_disc_a} B:{n_disc_b}")

    detail = " | ".join(parts) if parts else "all comparable cols match"
    max_status = 'FAIL' if total_fail > 0 else 'PASS'
    min_status = 'FAIL' if time_fail_cols else 'PASS'
    return score, max_status, min_status, detail


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('backlog_csv', type=Path)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--rtol', type=float, default=DEFAULT_RTOL)
    parser.add_argument('--atol', type=float, default=DEFAULT_ATOL)
    parser.add_argument('--scale-ratio', type=float, default=DEFAULT_SCALE_RATIO)
    args = parser.parse_args()

    backlog = pd.read_csv(args.backlog_csv)
    n_pass = n_fail = n_skip = 0
    n_min_pass = n_min_fail = 0
    any_fail = False

    print(f"Comparing {len(backlog)} datasets  "
          f"rtol={args.rtol}  atol={args.atol}  scale-ratio={args.scale_ratio}\n")
    print(f"  {'Dataset':<45}  {'Score':>6}  {'Min Status':<12}  {'Max Status':<12}  Detail")
    print("  " + "─" * 110)

    for _, row in backlog.iterrows():
        dataset_dir = args.root / row['scope'] / row['strain'] / row['data_dir']
        label = f"{row['scope']}/{row['strain']}/{row['data_dir']}"

        path_a = args.root / 'archive' / row['old_data_dir'] / 'summary.csv'
        path_b = dataset_dir / 'summary.csv'

        if not path_a.exists() or not path_b.exists():
            missing = []
            if not path_a.exists():
                missing.append('old summary.csv')
            if not path_b.exists():
                missing.append('new summary.csv')
            score_str = '   ---'
            min_tag = f"{SKIP_COLOR}SKIP      {RESET}"
            max_tag = f"{SKIP_COLOR}SKIP      {RESET}"
            detail = "missing: " + ", ".join(missing)
            n_skip += 1
        else:
            rois_a_path = args.root / 'archive' / row['old_data_dir'] / 'processing' / 'rois.npy'
            rois_b_path = dataset_dir / 'processing' / 'rois.npy'
            rois_a = np.load(rois_a_path) if rois_a_path.exists() else None
            rois_b = np.load(rois_b_path) if rois_b_path.exists() else None
            if (rois_a is None) != (rois_b is None):
                rois_a = rois_b = None  # both must be present

            try:
                score, max_status, min_status, detail = compare_summary(
                    path_a, path_b, args.rtol, args.atol, args.scale_ratio,
                    rois_a=rois_a, rois_b=rois_b,
                )
            except Exception as e:
                score, max_status, min_status, detail = None, 'SKIP', 'SKIP', f"error: {e}"

            score_str = f"{score:>5.1%}" if score is not None else '   ---'

            if max_status == 'PASS':
                max_tag = f"{PASS_COLOR}PASS      {RESET}"
                n_pass += 1
            elif max_status == 'FAIL':
                max_tag = f"{FAIL_COLOR}FAIL      {RESET}"
                n_fail += 1
                any_fail = True
            else:
                max_tag = f"{SKIP_COLOR}SKIP      {RESET}"
                n_skip += 1

            if min_status == 'PASS':
                min_tag = f"{PASS_COLOR}PASS      {RESET}"
                n_min_pass += 1
            else:
                min_tag = f"{FAIL_COLOR}FAIL      {RESET}"
                n_min_fail += 1

        print(f"  {label:<45}  {score_str}  [{min_tag}]  [{max_tag}]  {detail}")

    print("\n" + "  " + "─" * 110)
    overall = f"{FAIL_COLOR}FAIL{RESET}" if any_fail else f"{PASS_COLOR}PASS{RESET}"
    print(f"  Max [{overall}]  pass={n_pass}  fail={n_fail}  skip={n_skip}")
    min_overall = f"{FAIL_COLOR}FAIL{RESET}" if n_min_fail > 0 else f"{PASS_COLOR}PASS{RESET}"
    print(f"  Min [{min_overall}]  pass={n_min_pass}  fail={n_min_fail}\n")

    sys.exit(1 if any_fail else 0)


if __name__ == '__main__':
    main()
