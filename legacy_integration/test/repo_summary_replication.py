#!/usr/bin/env python3
"""
Summary replication test: compare summary CSV files across two repos.

Matches embryos by ROI spatial alignment: looks for
<summary_dir>/processing/rois.npy next to each summary CSV and falls back to
shared embryo ID matching if either file is absent.

Columns whose values differ by more than `--scale-ratio` (default 5×) are treated
as "incomparable scale" (WARN, not FAIL) — e.g. burst-indexed vs frame-indexed
fold/hatch columns that carry different units across repos.

Usage:
    python test/repo_summary_replication.py <file_a> <file_b>
    python test/repo_summary_replication.py <file_a> <file_b> --rtol 0.02 --atol 0.5

Exit codes:
    0  all comparable columns pass tolerance
    1  one or more failures
"""

import argparse
import csv
import sys
from pathlib import Path

import numpy as np


PASS  = '\033[32mPASS\033[0m'
FAIL  = '\033[31mFAIL\033[0m'
WARN  = '\033[33mWARN\033[0m'
INFO  = '\033[36mINFO\033[0m'

MAX_MATCH_DIST = 64.0


# ── ROI matching ──────────────────────────────────────────────────────────────

def _centroids(rois: np.ndarray) -> np.ndarray:
    """Return (N, 2) array of (cy, cx) for boxes shaped (N, 4) = [y1, x1, y2, x2]."""
    return np.stack([
        (rois[:, 0] + rois[:, 2]) / 2.0,
        (rois[:, 1] + rois[:, 3]) / 2.0,
    ], axis=1)


def match_rois(rois_a: np.ndarray, rois_b: np.ndarray,
               max_dist: float = MAX_MATCH_DIST) -> dict[int, int]:
    """
    Greedy nearest-centroid matching of ROI arrays.

    Returns {idx_a: idx_b} for pairs within max_dist pixels.
    Each index appears at most once on each side.
    """
    c_a = _centroids(rois_a)
    c_b = _centroids(rois_b)

    diff = c_a[:, None, :] - c_b[None, :, :]     # (N_a, N_b, 2)
    dist = np.sqrt((diff ** 2).sum(axis=2))        # (N_a, N_b)

    a_to_b: dict[int, int] = {}
    assigned_b: set[int] = set()

    pairs = sorted(
        ((dist[i, j], i, j) for i in range(len(rois_a)) for j in range(len(rois_b))),
        key=lambda t: t[0],
    )
    for d, i, j in pairs:
        if d > max_dist:
            break
        if i in a_to_b or j in assigned_b:
            continue
        a_to_b[i] = j
        assigned_b.add(j)

    return a_to_b


# ── CSV loading ───────────────────────────────────────────────────────────────

def read_summary(path: Path) -> tuple[list[str], dict[int, dict]]:
    """Return (fieldnames, {embryo_id: row_dict}) from a summary CSV."""
    with open(path, newline='') as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        cols = list(reader.fieldnames or [])

    if 'embryo' not in cols:
        raise ValueError(f"{path}: missing 'embryo' column")

    by_id: dict[int, dict] = {}
    for row in rows:
        eid = int(row['embryo'])
        if eid in by_id:
            raise ValueError(f"{path}: duplicate embryo id {eid}")
        by_id[eid] = row

    return cols, by_id


# ── embryo matching ───────────────────────────────────────────────────────────

def build_matched_pairs(
    rows_a: dict[int, dict],
    rows_b: dict[int, dict],
    rois_a: np.ndarray | None,
    rois_b: np.ndarray | None,
    max_dist: float,
) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """
    Return (matched_pairs, unmatched_a_ids, unmatched_b_ids).

    matched_pairs: list of (embryo_id_a, embryo_id_b)

    If ROI arrays are provided, uses spatial centroid matching (embryo IDs are
    treated as ROI indices into the respective arrays).
    Otherwise falls back to intersection of embryo IDs.
    """
    ids_a = set(rows_a)
    ids_b = set(rows_b)

    if rois_a is not None and rois_b is not None:
        roi_map = match_rois(rois_a, rois_b, max_dist=max_dist)
        # roi_map: {roi_idx_a: roi_idx_b}
        # embryo IDs in summary == ROI indices
        matched_pairs = [
            (idx_a, idx_b)
            for idx_a, idx_b in roi_map.items()
            if idx_a in ids_a and idx_b in ids_b
        ]
        matched_a = {p[0] for p in matched_pairs}
        matched_b = {p[1] for p in matched_pairs}
        unmatched_a = sorted(ids_a - matched_a)
        unmatched_b = sorted(ids_b - matched_b)
    else:
        common = ids_a & ids_b
        matched_pairs = [(e, e) for e in sorted(common)]
        unmatched_a = sorted(ids_a - ids_b)
        unmatched_b = sorted(ids_b - ids_a)

    return matched_pairs, unmatched_a, unmatched_b


# ── row filtering ────────────────────────────────────────────────────────────

def _filter_active(rows: dict[int, dict]) -> tuple[dict[int, dict], int]:
    """
    Remove rows where process_discard != 0 or analysis_flag != 0.
    Returns (filtered_rows, n_discarded). Missing columns are treated as 0.
    """
    active: dict[int, dict] = {}
    n_disc = 0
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


# ── column comparison ─────────────────────────────────────────────────────────

def _to_float(value: str) -> float | None:
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def compare_columns(
    matched_pairs: list[tuple[int, int]],
    rows_a: dict[int, dict],
    rows_b: dict[int, dict],
    cols: list[str],
    rtol: float,
    atol: float,
    scale_ratio: float,
    col_atol_overrides: dict | None = None,
) -> dict:
    """
    For each column, compare values across matched embryo pairs.

    matched_pairs: list of (embryo_id_a, embryo_id_b)

    Returns dict keyed by column name:
        status: 'PASS' | 'FAIL' | 'SCALE_WARN' | 'STRING_MISMATCH'
        details: {...}
    """
    col_atol_overrides = col_atol_overrides or {}
    results = {}

    for col in cols:
        vals_a = [rows_a[ea][col] for ea, _ in matched_pairs]
        vals_b = [rows_b[eb][col] for _, eb in matched_pairs]

        fa = [_to_float(v) for v in vals_a]
        fb = [_to_float(v) for v in vals_b]

        if None in fa or None in fb:
            mismatches = [
                (ea, eb)
                for (ea, eb), a, b in zip(matched_pairs, vals_a, vals_b)
                if a != b
            ]
            results[col] = {
                'status': 'STRING_MISMATCH' if mismatches else 'PASS',
                'mismatched_pairs': mismatches,
            }
            continue

        fa_arr = np.array(fa, dtype=float)
        fb_arr = np.array(fb, dtype=float)

        mean_a = np.nanmean(np.abs(fa_arr))
        mean_b = np.nanmean(np.abs(fb_arr))
        denom = min(mean_a, mean_b)
        if denom > 0 and max(mean_a, mean_b) / denom > scale_ratio:
            results[col] = {
                'status': 'SCALE_WARN',
                'mean_a': float(mean_a),
                'mean_b': float(mean_b),
                'ratio': float(max(mean_a, mean_b) / denom),
            }
            continue

        col_atol = col_atol_overrides.get(col, atol)
        close = np.isclose(fa_arr, fb_arr, rtol=rtol, atol=col_atol, equal_nan=True)
        diff = np.abs(fa_arr - fb_arr)
        failing_pairs = [p for p, ok in zip(matched_pairs, close) if not ok]

        results[col] = {
            'status': 'PASS' if not failing_pairs else 'FAIL',
            'max_diff': float(diff.max()),
            'mean_diff': float(diff.mean()),
            'n_fail': len(failing_pairs),
            'failing_pairs': failing_pairs,
        }

    return results


# ── reporting ─────────────────────────────────────────────────────────────────

def print_report(
    path_a: Path,
    path_b: Path,
    cols_a: list[str],
    cols_b: list[str],
    matched_pairs: list[tuple[int, int]],
    unmatched_a: list[int],
    unmatched_b: list[int],
    col_results: dict,
    rtol: float,
    atol: float,
    col_atol_overrides: dict,
    roi_matched: bool,
    n_disc_a: int = 0,
    n_disc_b: int = 0,
) -> int:
    """Print comparison report. Returns 0 if all pass, 1 if any fail."""
    only_a_cols = [c for c in cols_a if c not in cols_b and c != 'embryo']
    only_b_cols = [c for c in cols_b if c not in cols_a and c != 'embryo']

    match_method = "ROI centroid" if roi_matched else "embryo ID"
    print(f"\nFile A: {path_a}")
    print(f"File B: {path_b}")
    print(f"Embryo matching: {match_method}")
    disc_note = f"  discarded A: {n_disc_a}  discarded B: {n_disc_b}" if (n_disc_a or n_disc_b) else ""
    print(f"Embryos — matched: {len(matched_pairs)}  "
          f"unmatched A: {len(unmatched_a)}  unmatched B: {len(unmatched_b)}"
          + disc_note)
    print(f"Columns — compared: {len(col_results)}  "
          f"only A: {len(only_a_cols)}  only B: {len(only_b_cols)}")
    tol_note = ', '.join(f"{c}: atol={v}" for c, v in col_atol_overrides.items())
    print(f"Tolerances — rtol={rtol}  atol={atol}"
          + (f"  [{tol_note}]" if tol_note else '') + '\n')

    passes      = [c for c, r in col_results.items() if r['status'] == 'PASS']
    failures    = [c for c, r in col_results.items() if r['status'] == 'FAIL']
    scale_warns = [c for c, r in col_results.items() if r['status'] == 'SCALE_WARN']
    str_fails   = [c for c, r in col_results.items() if r['status'] == 'STRING_MISMATCH']

    # ── column summary table ──
    print(f"{'Column':<20}  {'Status':<8}  {'Detail'}")
    print("─" * 70)
    for col, res in col_results.items():
        st = res['status']
        if st == 'PASS':
            tag = PASS
            detail = f"max_diff={res['max_diff']:.4g}"
        elif st == 'FAIL':
            tag = FAIL
            detail = (f"max_diff={res['max_diff']:.4g}  "
                      f"{res['n_fail']}/{len(matched_pairs)} embryos fail")
        elif st == 'SCALE_WARN':
            tag = WARN
            detail = (f"incomparable scale  "
                      f"mean_a={res['mean_a']:.3g}  mean_b={res['mean_b']:.3g}  "
                      f"ratio={res['ratio']:.1f}×")
        elif st == 'STRING_MISMATCH':
            tag = FAIL
            detail = f"string mismatch in {len(res['mismatched_pairs'])} embryos"
        else:
            tag = WARN
            detail = ''
        print(f"  {col:<20}  [{tag}]  {detail}")

    # ── per-embryo failure detail ──
    bad_cols = failures + str_fails
    if bad_cols:
        print(f"\n── Failing embryos by column ────────────────────────────────────────")
        for col in bad_cols:
            res = col_results[col]
            pairs = res.get('failing_pairs') or res.get('mismatched_pairs', [])
            if roi_matched:
                print(f"  {col}: pairs (A→B) {pairs}")
            else:
                print(f"  {col}: embryos {[p[0] for p in pairs]}")

    # ── columns only in one file ──
    if only_a_cols or only_b_cols:
        print(f"\n── Columns unique to one file ───────────────────────────────────────")
        if only_a_cols:
            print(f"  [only A] {only_a_cols}")
        if only_b_cols:
            print(f"  [only B] {only_b_cols}")

    if unmatched_a or unmatched_b:
        print(f"\n── Unmatched embryos ────────────────────────────────────────────────")
        if unmatched_a:
            print(f"  [only A] embryos {sorted(unmatched_a)}")
        if unmatched_b:
            print(f"  [only B] embryos {sorted(unmatched_b)}")

    # ── verdict ──
    n_fail = len(failures) + len(str_fails)
    print(f"\n{'─' * 70}")
    if n_fail == 0:
        print(f"[{PASS}] Files are equivalent within tolerance  "
              f"({len(passes)} cols pass, {len(scale_warns)} scale-incomparable cols skipped)")
    else:
        print(f"[{FAIL}] Files differ beyond tolerance  "
              f"({n_fail} cols fail, {len(passes)} pass, {len(scale_warns)} skipped)")
    print()

    return 1 if n_fail > 0 else 0


# ── main ──────────────────────────────────────────────────────────────────────

def run(
    path_a: Path,
    path_b: Path,
    rois_a: np.ndarray | None,
    rois_b: np.ndarray | None,
    rtol: float,
    atol: float,
    scale_ratio: float,
    max_dist: float,
) -> int:
    cols_a, rows_a = read_summary(path_a)
    cols_b, rows_b = read_summary(path_b)

    rows_a, n_disc_a = _filter_active(rows_a)
    rows_b, n_disc_b = _filter_active(rows_b)

    matched_pairs, unmatched_a, unmatched_b = build_matched_pairs(
        rows_a, rows_b, rois_a, rois_b, max_dist=max_dist,
    )

    if not matched_pairs:
        print("Error: no embryos could be matched between the two files.", file=sys.stderr)
        return 1

    common_cols = [c for c in cols_a if c in cols_b and c != 'embryo']

    TIME_COLS = {'T1', 'T2', 'hatch_time'}
    col_atol_overrides = {c: 5.0 for c in TIME_COLS if c in common_cols}

    col_results = compare_columns(
        matched_pairs, rows_a, rows_b, common_cols, rtol, atol, scale_ratio,
        col_atol_overrides,
    )

    return print_report(
        path_a, path_b,
        cols_a, cols_b,
        matched_pairs, unmatched_a, unmatched_b,
        col_results,
        rtol, atol, col_atol_overrides,
        roi_matched=(rois_a is not None and rois_b is not None),
        n_disc_a=n_disc_a,
        n_disc_b=n_disc_b,
    )


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('file_a', type=Path, help='First summary CSV')
    parser.add_argument('file_b', type=Path, help='Second summary CSV')
    parser.add_argument('--max-match-dist', type=float, default=MAX_MATCH_DIST,
                        help=f'Max centroid distance (px) for ROI matching (default: {MAX_MATCH_DIST})')
    parser.add_argument('--rtol', type=float, default=0.02,
                        help='Relative tolerance (default: 0.02 = 2%%)')
    parser.add_argument('--atol', type=float, default=0.5,
                        help='Absolute tolerance (default: 0.5)')
    parser.add_argument('--scale-ratio', type=float, default=5.0,
                        help='Column mean ratio above which columns are treated as '
                             'incomparable scale and skipped (default: 5.0)')
    args = parser.parse_args()

    for f in (args.file_a, args.file_b):
        if not f.is_file():
            print(f"Error: not a file: {f}", file=sys.stderr)
            sys.exit(2)

    def _load_rois(summary_path: Path) -> np.ndarray | None:
        p = summary_path.parent / 'processing' / 'rois.npy'
        if p.is_file():
            return np.load(p)
        print(f"[WARN] rois.npy not found, falling back to embryo ID matching: {p}",
              file=sys.stderr)
        return None

    rois_a = _load_rois(args.file_a)
    rois_b = _load_rois(args.file_b)
    if (rois_a is None) != (rois_b is None):
        rois_a = rois_b = None  # both must be present to use spatial matching

    sys.exit(run(args.file_a, args.file_b, rois_a, rois_b,
                 args.rtol, args.atol, args.scale_ratio, args.max_match_dist))


if __name__ == '__main__':
    main()
