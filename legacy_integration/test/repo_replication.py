#!/usr/bin/env python3
"""
Repo replication test: compare output files across two data directories.

Handles naming differences like zero-padded vs non-zero-padded indices
(e.g., pixel_change_0.npy vs pixel_change_000.npy).

Usage:
    python test/test_repo_replication.py <dir_a> <dir_b> [--rtol 1e-5] [--atol 1e-8]

Exit codes:
    0  all matched files pass
    1  one or more failures
"""

import argparse
import re
import sys
from pathlib import Path

import csv

import numpy as np


# ── canonical key helpers ─────────────────────────────────────────────────────

def _normalize_numbers(s: str) -> str:
    """Strip leading zeros from every run of digits in a string."""
    return re.sub(r'\d+', lambda m: str(int(m.group())), s)


def canonical_key(root: Path, path: Path) -> str:
    """Relative path from root with numbers normalized (no leading zeros)."""
    rel = path.relative_to(root).as_posix()
    return _normalize_numbers(rel)


# ── file collectors ───────────────────────────────────────────────────────────

SUPPORTED = {'.npy', '.csv'}


def collect_files(root: Path) -> dict[str, Path]:
    """Return {canonical_key: absolute_path} for all supported files under root."""
    result = {}
    for path in root.rglob('*'):
        if path.is_file() and path.suffix in SUPPORTED:
            key = canonical_key(root, path)
            result[key] = path
    return result


# ── comparison functions ──────────────────────────────────────────────────────

def compare_npy(path_a: Path, path_b: Path, rtol: float, atol: float) -> dict:
    a = np.load(path_a)
    b = np.load(path_b)
    result = {
        'shape_a': a.shape, 'shape_b': b.shape,
        'dtype_a': str(a.dtype), 'dtype_b': str(b.dtype),
    }
    # If shapes differ, try to reconcile by flattening dimensions.
    # First try flatten-to-2D: (181, 20, 16384) vs (3620, 16384).
    # Then try flatten-to-1D: (181, 21) vs (3801,).
    if a.shape != b.shape:
        a2 = a.reshape(-1, a.shape[-1]) if a.ndim > 1 else a
        b2 = b.reshape(-1, b.shape[-1]) if b.ndim > 1 else b
        a1, b1 = a.ravel(), b.ravel()
        if a2.shape == b2.shape:
            result['reshaped'] = 'to 2D'
            a, b = a2, b2
        elif a1.shape == b1.shape:
            result['reshaped'] = 'to 1D'
            a, b = a1, b1
        else:
            result['status'] = 'SHAPE_MISMATCH'
            return result

    fa, fb = a.astype(float), b.astype(float)
    equal = bool(np.array_equal(a, b))
    close = bool(np.allclose(fa, fb, rtol=rtol, atol=atol, equal_nan=True))
    result['equal'] = equal
    result['allclose'] = close

    if not equal:
        diff = np.abs(fa - fb)
        n_diff = int(np.sum(~np.isclose(fa, fb, rtol=rtol, atol=atol, equal_nan=True)))
        result['max_diff'] = float(diff.max())
        result['mean_diff'] = float(diff.mean())
        result['n_diff'] = n_diff
        result['pct_diff'] = 100.0 * n_diff / a.size

    result['status'] = 'PASS' if close else 'FAIL'
    return result


def _read_csv(path: Path) -> tuple[list[str], list[dict]]:
    with open(path, newline='') as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        cols = reader.fieldnames or []
    return list(cols), rows


def compare_csv(path_a: Path, path_b: Path, rtol: float, atol: float) -> dict:
    cols_a, rows_a = _read_csv(path_a)
    cols_b, rows_b = _read_csv(path_b)
    result = {
        'shape_a': (len(rows_a), len(cols_a)),
        'shape_b': (len(rows_b), len(cols_b)),
        'cols_a': cols_a,
        'cols_b': cols_b,
    }

    common_cols = [c for c in cols_a if c in cols_b]
    only_a = [c for c in cols_a if c not in cols_b]
    only_b = [c for c in cols_b if c not in cols_a]
    if only_a:
        result['cols_only_a'] = only_a
    if only_b:
        result['cols_only_b'] = only_b

    if len(rows_a) != len(rows_b):
        result['status'] = 'ROW_COUNT_MISMATCH'
        return result

    failures = []
    for col in common_cols:
        vals_a = [r[col] for r in rows_a]
        vals_b = [r[col] for r in rows_b]
        try:
            fa = np.array([float(v) for v in vals_a])
            fb = np.array([float(v) for v in vals_b])
            if not np.allclose(fa, fb, rtol=rtol, atol=atol, equal_nan=True):
                max_diff = float(np.abs(fa - fb).max())
                failures.append(f'{col} (max_diff={max_diff:.4g})')
        except ValueError:
            if vals_a != vals_b:
                failures.append(f'{col} (string mismatch)')

    result['status'] = 'FAIL' if failures else 'PASS'
    if failures:
        result['failing_cols'] = failures
    return result


# ── reporting ─────────────────────────────────────────────────────────────────

PASS = '\033[32mPASS\033[0m'
FAIL = '\033[31mFAIL\033[0m'
SKIP = '\033[33mSKIP\033[0m'
WARN = '\033[33mWARN\033[0m'


def fmt_status(status: str) -> str:
    return {
        'PASS': PASS,
        'FAIL': FAIL,
        'SHAPE_MISMATCH': FAIL,
        'ROW_COUNT_MISMATCH': FAIL,
    }.get(status, WARN)


def print_npy_result(key: str, res: dict) -> None:
    tag = fmt_status(res['status'])
    shape_info = f"{res['shape_a']} {res['dtype_a']} | {res['shape_b']} {res['dtype_b']}"
    reshape_note = f'  [reshaped {res["reshaped"]}]' if res.get('reshaped') else ''
    print(f"  [{tag}] {key}  ({shape_info}){reshape_note}")
    if res['status'] == 'SHAPE_MISMATCH':
        print(f"         shapes differ: {res['shape_a']} vs {res['shape_b']}")
    elif not res.get('equal', True):
        print(f"         max_diff={res['max_diff']:.4g}  mean_diff={res['mean_diff']:.4g}"
              f"  {res['n_diff']}/{np.prod(res['shape_a'])} elements differ"
              f" ({res['pct_diff']:.2f}%)")


def print_csv_result(key: str, res: dict) -> None:
    tag = fmt_status(res['status'])
    print(f"  [{tag}] {key}  (rows: {res['shape_a'][0]} | {res['shape_b'][0]})")
    if 'cols_only_a' in res:
        print(f"         cols only in A: {res['cols_only_a']}")
    if 'cols_only_b' in res:
        print(f"         cols only in B: {res['cols_only_b']}")
    if res['status'] == 'ROW_COUNT_MISMATCH':
        print(f"         row counts differ: {res['shape_a'][0]} vs {res['shape_b'][0]}")
    if 'failing_cols' in res:
        print(f"         failing cols: {res['failing_cols']}")


# ── main ──────────────────────────────────────────────────────────────────────

def run(dir_a: Path, dir_b: Path, rtol: float, atol: float) -> int:
    files_a = collect_files(dir_a)
    files_b = collect_files(dir_b)

    matched = sorted(set(files_a) & set(files_b))
    only_a = sorted(set(files_a) - set(files_b))
    only_b = sorted(set(files_b) - set(files_a))

    print(f"\nDir A: {dir_a}")
    print(f"Dir B: {dir_b}")
    print(f"Matched: {len(matched)}  |  Only in A: {len(only_a)}  |  Only in B: {len(only_b)}\n")

    n_pass = n_fail = 0

    # ── .npy comparisons ──
    npy_keys = [k for k in matched if k.endswith('.npy')]
    if npy_keys:
        print(f"── .npy files ({len(npy_keys)}) ──────────────────────────────────────")
        for key in npy_keys:
            res = compare_npy(files_a[key], files_b[key], rtol, atol)
            print_npy_result(key, res)
            if res['status'] == 'PASS':
                n_pass += 1
            else:
                n_fail += 1

    # ── .csv comparisons ──
    csv_keys = [k for k in matched if k.endswith('.csv')]
    if csv_keys:
        print(f"\n── .csv files ({len(csv_keys)}) ──────────────────────────────────────")
        for key in csv_keys:
            res = compare_csv(files_a[key], files_b[key], rtol, atol)
            print_csv_result(key, res)
            if res['status'] == 'PASS':
                n_pass += 1
            else:
                n_fail += 1

    # ── unmatched ──
    if only_a or only_b:
        print(f"\n── Unmatched files ──────────────────────────────────────────────")
        for k in only_a:
            print(f"  [only A] {k}")
        for k in only_b:
            print(f"  [only B] {k}")

    print(f"\nResult: {n_pass} passed, {n_fail} failed, "
          f"{len(only_a) + len(only_b)} unmatched\n")

    return 1 if n_fail > 0 else 0


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('dir_a', type=Path, help='First data directory (e.g. old_repo)')
    parser.add_argument('dir_b', type=Path, help='Second data directory (e.g. new_repo)')
    parser.add_argument('--rtol', type=float, default=1e-5,
                        help='Relative tolerance for allclose (default: 1e-5)')
    parser.add_argument('--atol', type=float, default=1e-8,
                        help='Absolute tolerance for allclose (default: 1e-8)')
    args = parser.parse_args()

    for d in (args.dir_a, args.dir_b):
        if not d.is_dir():
            print(f"Error: not a directory: {d}", file=sys.stderr)
            sys.exit(2)

    sys.exit(run(args.dir_a, args.dir_b, args.rtol, args.atol))


if __name__ == '__main__':
    main()
