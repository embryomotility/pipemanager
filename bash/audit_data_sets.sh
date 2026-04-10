#!/usr/bin/env bash

###################################################################
#Script Name    : audit_data_sets.sh
#Description    : Audit an instrument data directory by counting
#                 date directories per strain and total.
#Args           : <instrument_dir>
#Author         : Christopher Brittin
###################################################################

set -euo pipefail

if [[ $# -ne 1 ]]; then
    echo "Usage: $0 <instrument_dir>" >&2
    echo "  e.g. $0 /home/brittinc/bigd1/emotility/data/scope_0" >&2
    exit 1
fi

instrument_dir="${1%/}"

if [[ ! -d "$instrument_dir" ]]; then
    echo "Error: directory not found: $instrument_dir" >&2
    exit 1
fi

printf "%-20s  %s\n" "STRAIN" "DATE_DIRS"
printf "%-20s  %s\n" "------" "---------"

total=0

for strain_dir in "$instrument_dir"/*/; do
    [[ -d "$strain_dir" ]] || continue
    strain=$(basename "$strain_dir")
    count=$(find "$strain_dir" -mindepth 1 -maxdepth 1 -type d | wc -l)
    printf "%-20s  %d\n" "$strain" "$count"
    total=$(( total + count ))
done

printf "%-20s  %s\n" "--------------------" "---------"
printf "%-20s  %d\n" "TOTAL" "$total"
