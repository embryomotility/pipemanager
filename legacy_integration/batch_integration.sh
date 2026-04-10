#!/bin/bash

###################################################################
#Script Name    : process_backlog.sh
#Description    : Batch-processes a list of datasets through the
#                 embryo motility pipeline in three phases:
#                 1. Pre-migration pass: runs emotility_pipeline.sh
#                    --overwrite on each dataset to process raw data.
#                 2. Migration: runs migrate_old_staging.py on the
#                    whole CSV to migrate old staging data.
#                 3. Post-migration pass: runs --post-migration then
#                    --validation-only on each dataset to finish
#                    processing and verify results.
#Args           : <csv_file> — CSV with columns:
#                 acquisition_dir,position,scope,strain,date,data_dir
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
pipeline_script="$script_dir/../bash/emotility_pipeline.sh"

if [ "$level" -ge 4 ]; then
    # Skip header line; columns: acquisition_dir,position,scope,strain,date,data_dir
    tail -n +2 "$csv_file" | while IFS=',' read -r acquisition_dir position scope strain date data_dir _rest; do
        echo "Processing: instrument=$scope strain=$strain date=$data_dir"
        "$pipeline_script" -i "$scope" -s "$strain" -d "$data_dir" --overwrite
        if [ $? -ne 0 ]; then
            echo "Pipeline failed for instrument=$scope strain=$strain date=$data_dir. Continuing..."
        fi
    done
fi

if [ "$level" -ge 3 ]; then
    python "$script_dir/../legacy_integration/staging_and_discards.py" "$csv_file"
fi

if [ "$level" -ge 2 ]; then
    # Skip header line; columns: acquisition_dir,position,scope,strain,date,data_dir
    tail -n +2 "$csv_file" | while IFS=',' read -r acquisition_dir position scope strain date data_dir _rest; do
        echo "Processing: instrument=$scope strain=$strain date=$data_dir"
        "$pipeline_script" -i "$scope" -s "$strain" -d "$data_dir" --overwrite --post-migration
        if [ $? -ne 0 ]; then
            echo "Pipeline failed (post-migration) for instrument=$scope strain=$strain date=$data_dir. Continuing..."
        fi
    	python "$script_dir/../legacy_integration/staging_and_discards.py" "$csv_file"
    done
fi

if [ "$level" -ge 1 ]; then
    python "$script_dir/../legacy_integration/test/batch_summary_replication.py" "$csv_file"
fi

if [ "$level" -ge 0 ]; then
    # Skip header line; columns: acquisition_dir,position,scope,strain,date,data_dir
    tail -n +2 "$csv_file" | while IFS=',' read -r acquisition_dir position scope strain date data_dir _rest; do
        echo "Processing: instrument=$scope strain=$strain date=$data_dir"
        "$pipeline_script" -i "$scope" -s "$strain" -d "$data_dir" --overwrite --validation-only
        if [ $? -ne 0 ]; then
            echo "Pipeline failed (validation) for instrument=$scope strain=$strain date=$data_dir. Continuing..."
        fi
    done
fi


