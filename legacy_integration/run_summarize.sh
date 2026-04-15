#!/bin/bash

###################################################################
# Script Name  : run_summarize.sh
# Description  : One-off script to run the summarize subcommand on
#                every dataset in a batch CSV. Use this to backfill
#                summary.csv after a pipeline run that predates the
#                summarize step.
#
# Args          : <csv_file> — CSV with columns:
#                 acquisition_dir,position,scope,strain,date,data_dir
#                 (data_dir must be the full path to the dataset directory)
#
# Example       : ./run_summarize.sh datasets.csv
###################################################################

csv_file="$1"
ROOT="/home/brittinc/bigd1/emotility/data"

if [[ -z "$csv_file" ]]; then
    echo "Usage: $0 <csv_file>"
    exit 1
fi

if [[ ! -f "$csv_file" ]]; then
    echo "Error: file not found: $csv_file"
    exit 1
fi

tail -n +2 "$csv_file" | while IFS=',' read -r acquisition_dir position scope strain date data_dir _rest; do
    dataset_dir="$ROOT/$scope/$strain/$data_dir"
    echo "==> Summarize: $dataset_dir"
    pipeline -s summarize -d "$dataset_dir"
    if [[ $? -ne 0 ]]; then
        echo "Summarize failed for $dataset_dir. Continuing..."
    fi
done
