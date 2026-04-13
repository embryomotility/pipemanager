#!/bin/bash

###################################################################
#Script Name    : batch_integration.sh
#Description    : Batch-processes a list of legacy datasets through the
#                 embryo motility pipeline in three phases:
#                 1. Pre-migration pass (level>=4): runs the full pipeline
#                    queue (detect through motility_fit) on each dataset.
#                 2. Migration (level>=3): runs staging_and_discards.py on
#                    the whole CSV to migrate old staging data.
#                 3. Post-migration pass (level>=2): re-runs burst loading,
#                    staging, and motility fit per dataset, then re-runs
#                    the migration script.
#                 4. Batch summary replication test (level>=1).
#                 5. Validation-only pass (level>=0): runs update_validation
#                    on each dataset.
#
#Args           : <csv_file> — CSV with columns:
#                 acquisition_dir,position,scope,strain,date,data_dir
#                 (data_dir must be the full path to the dataset directory)
#Author         : Christopher Brittin
###################################################################

level=4
csv_file=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --level)
            level="$2"
            shift 2
            ;;
        *)
            csv_file="$1"
            shift
            ;;
    esac
done

if [ -z "$csv_file" ]; then
    echo "Usage: $0 [--level <int>] <csv_file>"
    exit 1
fi

if [ ! -f "$csv_file" ]; then
    echo "Error: file not found: $csv_file"
    exit 1
fi

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="/home/brittinc/bigd1/emotility/data"

if [ "$level" -ge 4 ]; then
    # Full pipeline: detect, load burst+masks, stage, motility fit, cleanup
    # Skip header line; columns: acquisition_dir,position,scope,strain,date,data_dir
    tail -n +2 "$csv_file" | while IFS=',' read -r acquisition_dir position scope strain date data_dir _rest; do
        dataset_dir="$ROOT/$scope/$strain/$data_dir"
        echo "==> Full pipeline: $dataset_dir"
        emotility_queue -d "$dataset_dir" --full
        if [ $? -ne 0 ]; then
            echo "Pipeline failed for $dataset_dir. Continuing..."
        fi
    done
fi

if [ "$level" -ge 3 ]; then
    python "$script_dir/staging_and_discards.py" "$csv_file"
fi

if [ "$level" -ge 2 ]; then
    # Post-migration: re-run burst loading, staging, motility fit, and cleanup
    # Skip header line; columns: acquisition_dir,position,scope,strain,date,data_dir
    tail -n +2 "$csv_file" | while IFS=',' read -r acquisition_dir position scope strain date data_dir _rest; do
        dataset_dir="$ROOT/$scope/$strain/$data_dir"
        echo "==> Post-migration pipeline: $dataset_dir"
        emotility_queue -d "$dataset_dir" motility_fit summarize
        if [ $? -ne 0 ]; then
            echo "Pipeline failed (post-migration) for $dataset_dir. Continuing..."
        fi
    done
    python "$script_dir/staging_and_discards.py" "$csv_file"
fi

if [ "$level" -ge 1 ]; then
    python "$script_dir/test/batch_summary_replication.py" "$csv_file"
fi

if [ "$level" -ge 0 ]; then
    # Validation only: update fold and hatch validation outputs
    # Skip header line; columns: acquisition_dir,position,scope,strain,date,data_dir
    tail -n +2 "$csv_file" | while IFS=',' read -r acquisition_dir position scope strain date data_dir _rest; do
        dataset_dir="$ROOT/$scope/$strain/$data_dir"
        echo "==> Validation: $dataset_dir"
        pipeline -s load_burst -d "$dataset_dir"
        if [ $? -ne 0 ]; then
            echo "Pipeline failed (load_burst) for $dataset_dir. Continuing..."
        fi
        pipeline -s update_validation -d "$dataset_dir"
        if [ $? -ne 0 ]; then
            echo "Pipeline failed (update_validation) for $dataset_dir. Continuing..."
        fi
    done
fi


