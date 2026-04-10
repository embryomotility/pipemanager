"""
Migrate staging data from old summary.csv format to new fold_stage.csv, hatch_index.csv,
and summary.csv.

For each dataset in the backlog CSV:
  - Reads fold/hatch/discard/flag from root/acquisition_dir/summary.csv
  - Matches old embryo indices to new embryo indices via ROI centroid alignment
    (old: root/old_data_dir/processing/rois.npy,
     new: root/scope/strain/data_dir/processing/rois.npy)
  - Updates corr_t_fold_burst in root/scope/strain/data_dir/processing/fold_stage.csv
    (fold // 21 converts frame index to burst index)
  - Updates corr_hatch_index in root/scope/strain/data_dir/processing/hatch_index.csv
  - Updates process_discard and analysis_flag in root/scope/strain/data_dir/summary.csv
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from tqdm import tqdm

from embryo_motility.logging import setup_logger

ROOT = Path("/home/brittinc/bigd1/emotility/data")
BURST_SIZE = 21

# Maximum centroid distance (pixels) to accept a match
MAX_MATCH_DIST = 64.0


def _centroids(rois: np.ndarray) -> np.ndarray:
    """Return (N, 2) array of (cy, cx) for bounding boxes shaped (N, 4) = [y1, x1, y2, x2]."""
    return np.stack([
        (rois[:, 0] + rois[:, 2]) / 2.0,
        (rois[:, 1] + rois[:, 3]) / 2.0,
    ], axis=1)


def match_rois(old_rois: np.ndarray, new_rois: np.ndarray,
               max_dist: float = MAX_MATCH_DIST) -> dict[int, int]:
    """
    Match old embryo indices to new embryo indices by nearest centroid.

    Returns a dict {old_idx: new_idx} for pairs within max_dist pixels.
    Unmatched old embryos are omitted.  Each new embryo is assigned at most once
    (greedy, sorted by distance).
    """
    old_c = _centroids(old_rois)  # (N_old, 2)
    new_c = _centroids(new_rois)  # (N_new, 2)

    # Pairwise distances
    diff = old_c[:, None, :] - new_c[None, :, :]   # (N_old, N_new, 2)
    dist = np.sqrt((diff ** 2).sum(axis=2))          # (N_old, N_new)

    old_to_new: dict[int, int] = {}
    assigned_new: set[int] = set()

    # Collect all candidate pairs sorted by distance
    pairs = sorted(
        ((dist[i, j], i, j) for i in range(len(old_rois)) for j in range(len(new_rois))),
        key=lambda t: t[0],
    )
    for d, i, j in pairs:
        if d > max_dist:
            break
        if i in old_to_new or j in assigned_new:
            continue
        old_to_new[i] = j
        assigned_new.add(j)

    return old_to_new


def migrate_row(row: pd.Series, root: Path) -> dict:
    old_data_dir = row["old_data_dir"]
    scope = row["scope"]
    strain = row["strain"]
    data_dir = row["data_dir"]

    summary_path = root / "archive" / old_data_dir / "summary.csv"
    dataset_dir = root / scope / strain / data_dir
    processing_dir = dataset_dir / "processing"
    fold_index_path = processing_dir / "fold_stage.csv"
    hatch_index_path = processing_dir / "hatch_index.csv"

    result = {"dataset": str(dataset_dir), "fold": None, "hatch": None, "flags": None}

    log_dir = dataset_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = setup_logger(dataset_dir, "migrate_old_staging")

    if not summary_path.exists():
        logger.warning(f"SKIP (no summary.csv): {summary_path}")
        return result

    summary = pd.read_csv(summary_path)

    # --- ROI alignment ---
    old_rois_path = root / "archive" / old_data_dir / "processing" / "rois.npy"
    new_rois_path = processing_dir / "rois.npy"

    old_to_new: dict[int, int] | None = None

    if not old_rois_path.exists():
        logger.warning(f"No old rois.npy, falling back to positional index: {old_rois_path}")
    elif not new_rois_path.exists():
        logger.warning(f"No new rois.npy, falling back to positional index: {new_rois_path}")
    else:
        old_rois = np.load(old_rois_path)
        new_rois = np.load(new_rois_path)
        old_to_new = match_rois(old_rois, new_rois)
        n_matched = len(old_to_new)
        n_old = len(old_rois)
        n_new = len(new_rois)
        logger.info(
            f"ROI match: {n_matched}/{n_old} old embryos matched to new "
            f"(old={n_old}, new={n_new})"
        )
        if n_matched == 0:
            logger.warning("No ROIs matched — skipping dataset")
            return result

    def _old_val(series: pd.Series | None, old_idx: int):
        """Look up value in old summary by old embryo index, or 0 if unavailable."""
        if series is None or old_idx >= len(series):
            return 0
        return series.iloc[old_idx]

    # --- fold_stage.csv ---
    if "fold" not in summary.columns:
        logger.warning(f"SKIP fold (no 'fold' column): {summary_path}")
    elif not fold_index_path.exists():
        logger.warning(f"SKIP fold (no fold_stage.csv): {fold_index_path}")
    else:
        fold_index = pd.read_csv(fold_index_path)
        if old_to_new is not None:
            for old_idx, new_idx in old_to_new.items():
                if new_idx < len(fold_index) and old_idx < len(summary):
                    fold_index.loc[new_idx, "corr_t_fold_burst"] = (
                        int(summary["fold"].iloc[old_idx]) // BURST_SIZE
                    )
        else:
            # Positional fallback
            n = min(len(summary), len(fold_index))
            fold_index.loc[:n - 1, "corr_t_fold_burst"] = (
                summary["fold"].iloc[:n].values // BURST_SIZE
            )
        fold_index.to_csv(fold_index_path, index=False)
        result["fold"] = "ok"
        logger.info(f"Updated fold_stage.csv from {summary_path}")

    # --- hatch_index.csv ---
    if "hatch" not in summary.columns:
        logger.warning(f"SKIP hatch (no 'hatch' column): {summary_path}")
    elif not hatch_index_path.exists():
        logger.warning(f"SKIP hatch (no hatch_index.csv): {hatch_index_path}")
    else:
        hatch_index = pd.read_csv(hatch_index_path)
        if old_to_new is not None:
            for old_idx, new_idx in old_to_new.items():
                if new_idx < len(hatch_index) and old_idx < len(summary):
                    val = int(summary["hatch"].iloc[old_idx])
                    hatch_index.loc[new_idx, "corr_hatch_index"] = val
                    hatch_index.loc[new_idx, "corr_hatch_burst_index"] = val // BURST_SIZE
        else:
            n = min(len(summary), len(hatch_index))
            hatch_index.loc[:n - 1, "corr_hatch_index"] = summary["hatch"].iloc[:n].values
            hatch_index.loc[:n - 1, "corr_hatch_burst_index"] = (
                summary["hatch"].iloc[:n].values // BURST_SIZE
            )
        hatch_index.to_csv(hatch_index_path, index=False)
        result["hatch"] = "ok"
        logger.info(f"Updated hatch_index.csv from {summary_path}")

    # --- summary.csv (discard / flag) ---
    has_discard = "discard" in summary.columns
    has_flag = "flag" in summary.columns
    summary_new_path = dataset_dir / "summary.csv"

    if not has_discard and not has_flag:
        logger.warning(f"SKIP flags (no 'discard' or 'flag' columns): {summary_path}")
    elif not summary_new_path.exists():
        logger.warning(f"SKIP flags (no summary.csv): {summary_new_path}")
    else:
        new_summary = pd.read_csv(summary_new_path)
        old_discard = summary["discard"].reset_index(drop=True) if has_discard else None
        old_flag = summary["flag"].reset_index(drop=True) if has_flag else None

        if old_to_new is not None:
            # Build reverse map: new_embryo_id → old_idx
            new_id_to_old: dict[int, int] = {}
            for old_idx, new_idx in old_to_new.items():
                new_id_to_old[new_idx] = old_idx

            def _lookup_aligned(new_embryo_id: int, series):
                old_idx = new_id_to_old.get(new_embryo_id)
                if old_idx is None or series is None:
                    return 0
                return _old_val(series, old_idx)

            new_discard_vals = new_summary["embryo"].apply(
                lambda eid: _lookup_aligned(eid, old_discard)
            )
            new_flag_vals = new_summary["embryo"].apply(
                lambda eid: _lookup_aligned(eid, old_flag)
            )
        else:
            # Positional fallback
            new_discard_vals = new_summary["embryo"].apply(
                lambda idx: _old_val(old_discard, idx)
            )
            new_flag_vals = new_summary["embryo"].apply(
                lambda idx: _old_val(old_flag, idx)
            )

        # Apply new values, but preserve existing 1s (already flagged/discarded)
        for col, vals in [("process_discard", new_discard_vals), ("analysis_flag", new_flag_vals)]:
            mask = new_summary[col] != 1 if col in new_summary.columns else pd.Series(True, index=new_summary.index)
            new_summary.loc[mask, col] = vals[mask]

        new_summary.to_csv(summary_new_path, index=False)
        result["flags"] = "ok"
        logger.info(f"Updated summary.csv flags ({len(new_summary)} rows) from {summary_path}")

    return result


def main():
    parser = argparse.ArgumentParser(description="Migrate old staging data to new index CSVs.")
    parser.add_argument("backlog_csv", help="Path to backlog_datasets.csv")
    parser.add_argument("--max-match-dist", type=float, default=MAX_MATCH_DIST,
                        help=f"Max centroid distance (px) for ROI matching (default: {MAX_MATCH_DIST})")
    args = parser.parse_args()

    backlog = pd.read_csv(args.backlog_csv)
    print(f"Processing {len(backlog)} datasets from {args.backlog_csv}")

    skipped_fold = skipped_hatch = skipped_flags = 0
    updated_fold = updated_hatch = updated_flags = 0

    for _, row in tqdm(backlog.iterrows(), total=len(backlog), desc="Migrating"):
        res = migrate_row(row, ROOT)
        if res["fold"] == "ok":
            updated_fold += 1
        else:
            skipped_fold += 1
        if res["hatch"] == "ok":
            updated_hatch += 1
        else:
            skipped_hatch += 1
        if res["flags"] == "ok":
            updated_flags += 1
        else:
            skipped_flags += 1

    print(f"\nDone.")
    print(f"  fold_stage.csv  — updated: {updated_fold}, skipped: {skipped_fold}")
    print(f"  hatch_index.csv — updated: {updated_hatch}, skipped: {skipped_hatch}")
    print(f"  summary.csv     — updated: {updated_flags}, skipped: {skipped_flags}")


if __name__ == "__main__":
    main()
