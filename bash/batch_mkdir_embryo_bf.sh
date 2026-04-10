#!/usr/bin/env bash

set -euo pipefail

if [[ $# -ne 1 ]]; then
    echo "Usage: $0 <dataset_list.csv>" >&2
    exit 1
fi

input="$1"
script="mkdir_embryo_bf"

# Skip header row
tail -n +2 "$input" | while IFS=, read -r acquisition_dir position scope strain date data_dir _rest; do
    "$script" -a "$acquisition_dir" -p "$position" -i "$scope" -s "$strain" -d "$data_dir"
done
