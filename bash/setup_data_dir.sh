#!/bin/bash

###################################################################
# Script Name  : setup_data_dir.sh
# Description  : Dispatch script for setting up embryo data directories.
#                Routes to the appropriate mkdir script based on the
#                subcommand.
#
# Subcommands  : embryo_bf   Run mkdir_embryo_bf (bright field pipeline)
#                embryo_fl   Run mkdir_embryo_fl (fluorescence pipeline)
#                l1_bf       Run mkdir_l1_bf (L1 bright field pipeline)
#
# Args          : <subcommand> [options...]
#                 All options after the subcommand are forwarded to the
#                 target script unchanged.
#
# Author        : Christopher Brittin
# Date          : 2026-04-10
# Email         : "cabritin" <at> "gmail." "com"
#
# Example       : setup_data_dir.sh embryo_bf -a my_acq -i scope1 -s N2 -d 20191205
#               : setup_data_dir.sh embryo_fl -a my_acq -i scope1 -s N2 -d 20191205
#               : setup_data_dir.sh l1_bf -a my_acq -i scope1 -s N2 -d 20191205
###################################################################


usage() {
    echo "Usage: $0 <embryo_bf|embryo_fl> [options...]"
    echo ""
    echo "Subcommands:"
    echo "  embryo_bf   Set up bright field data directory (mkdir_embryo_bf)"
    echo "  embryo_fl   Set up fluorescence data directory (mkdir_embryo_fl)"
    echo "  l1_bf       Set up L1 bright field data directory (mkdir_l1_bf)"
    echo ""
    echo "Run '$0 embryo_bf --help', '$0 embryo_fl --help', or '$0 l1_bf --help' for subcommand options."
    exit 1
}

# Extract -a/-p/-i/-s/-d values from forwarded args without consuming them.
parse_dataset_args() {
    local args=("$@")
    local i=0
    _acq="" _pos="pos_0" _instrument="" _strain="" _date=""
    while [[ $i -lt ${#args[@]} ]]; do
        case "${args[$i]}" in
            -a|--acquisition) _acq="${args[$((i+1))]}";        ((i+=2)) ;;
            -p|--position)    _pos="${args[$((i+1))]}";        ((i+=2)) ;;
            -i|--instrument)  _instrument="${args[$((i+1))]}"; ((i+=2)) ;;
            -s|--strain)      _strain="${args[$((i+1))]}";     ((i+=2)) ;;
            -d|--date)        _date="${args[$((i+1))]}";       ((i+=2)) ;;
            *) ((i++)) ;;
        esac
    done
}

# Return true if --clean-up appears in the forwarded args.
has_cleanup() {
    for arg in "$@"; do
        [[ "$arg" == "--clean-up" ]] && return 0
    done
    return 1
}

# Append each newly-created data directory to $EMOTILITY_PROJECT_DATASETS in
# the format: acquisition_dir,position,scope,strain,date,data_dir,pipe_tag,control,processed,qc
# embryo_bf / l1_bf create  $date       (exact match, position from -p, default pos_0)
# embryo_fl  creates        $date_0 …   (position inferred from numeric suffix)
log_datasets() {
    local subcmd="$1" acq="$2" pos="$3" instrument="$4" strain="$5" date="$6"

    if [[ -z "$EMOTILITY_PROJECT_DATASETS" ]]; then
        echo "Warning: EMOTILITY_PROJECT_DATASETS not set, skipping dataset log" >&2
        return
    fi

    local base_dir="$EMOTILITY_DATA/$instrument/$strain"

    for d in "$base_dir/$date" "$base_dir/${date}_"*/; do
        d="${d%/}"
        [[ -d "$d" ]] || continue

        local data_dir_name entry_pos control pipetags_file
        data_dir_name=$(basename "$d")

        # For embryo_fl dirs (date_N), infer position from the suffix
        if [[ "$data_dir_name" =~ ^${date}_([0-9]+)$ ]]; then
            entry_pos="pos_${BASH_REMATCH[1]}"
        else
            entry_pos="$pos"
        fi

        # l1_bf stores .pipetags under the embryo subdirectory
        if [[ "$subcmd" == "l1_bf" ]]; then
            pipetags_file="$d/embryo/.pipetags"
        else
            pipetags_file="$d/.pipetags"
        fi

        control=0
        if [[ -f "$pipetags_file" ]]; then
            control=$(grep -m1 'control' "$pipetags_file" | sed 's/.*= *//')
        fi

        echo "${acq},${entry_pos},${instrument},${strain},${date},${data_dir_name},${subcmd},${control},0,0" \
            >> "$EMOTILITY_PROJECT_DATASETS"
        echo "Logged dataset: $d"
    done
}

if [[ $# -lt 1 ]]; then
    echo "Error: subcommand required"
    usage
fi

subcmd="$1"
shift

case "$subcmd" in
    embryo_bf)
        mkdir_embryo_bf "$@"
        ;;
    embryo_fl)
        mkdir_embryo_fl "$@"
        ;;
    l1_bf)
        mkdir_l1_bf "$@"
        ;;
    -h|--help)
        usage
        ;;
    *)
        echo "Error: unknown subcommand '$subcmd' (expected: embryo_bf|embryo_fl|l1_bf)"
        usage
        ;;
esac

if ! has_cleanup "$@"; then
    parse_dataset_args "$@"
    log_datasets "$subcmd" "$_acq" "$_pos" "$_instrument" "$_strain" "$_date"
fi
