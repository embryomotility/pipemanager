#!/bin/bash

###################################################################
# Script Name  : emotility_queue.sh
# Description  : Thin wrapper around pipeline.sh that runs a
#                sequence of pipeline subcommands in order.
#
# Usage         : emotility_queue.sh -d <data_dir> [-t <tag>] [-r]
#                     <subcmd1> [subcmd2 ...]
#
# Args          : -d <data_dir>    Path to the dataset directory (required)
#                 -t <tag>         Pipeline/config tag (optional)
#                 -r               Use RAM for image data (optional)
#                 --full           Run the complete pipeline queue:
#                                  detect load_burst stage_fold pixel_change
#                                  stage_hatch motility_fit rm_burst
#                 <subcommands>    One or more pipeline subcommands to run
#                                  in sequence (positional, after flags)
#
# Environment  : EMOTILITY_CFG   Path to the EMOTILITY config file (required)
#
# Author        : Christopher Brittin
# Date          : 2026-04-10
# Email         : "cabritin" <at> "gmail." "com"
#
# Example       : emotility_queue.sh -d /data/experiment_01 --full
#               : emotility_queue.sh -d /data/experiment_01 detect load_burst stage_fold
#               : emotility_queue.sh -d /data/experiment_01 -t embryo_bf load_burst stage_fold stage_hatch
###################################################################

FULL_QUEUE=(detect load_burst stage_fold pixel_change stage_hatch motility_fit summarize rm_burst)

data_dir=""
tag=""
use_ram=false
full=false
pipeline_args=()

usage() {
    echo "Usage: $0 -d <data_dir> [-t <tag>] [-r] [--full | <subcmd1> [subcmd2 ...]]"
    exit 1
}

while [[ $# -gt 0 ]]; do
    case $1 in
        --full) full=true; shift ;;
        -d) data_dir="$2"; shift 2 ;;
        -t) tag="$2"; shift 2 ;;
        -r) use_ram=true; shift ;;
        --) shift; break ;;
        -*) echo "Error: unknown option $1"; usage ;;
        *) break ;;
    esac
done

subcmds=("$@")

if [[ -z "$data_dir" ]]; then
    echo "Error: -d <data_dir> is required"
    usage
fi

if [[ "$full" == true ]]; then
    subcmds=("${FULL_QUEUE[@]}")
elif [[ ${#subcmds[@]} -eq 0 ]]; then
    echo "Error: at least one subcommand is required, or use --full"
    usage
fi

pipeline_args+=(-d "$data_dir")
[[ -n "$tag" ]] && pipeline_args+=(-t "$tag")
[[ "$use_ram" == true ]] && pipeline_args+=(-r)

for subcmd in "${subcmds[@]}"; do
    echo "==> Running: pipeline -s $subcmd ${pipeline_args[*]}"
    pipeline -s "$subcmd" "${pipeline_args[@]}"
    status=$?
    if [[ $status -ne 0 ]]; then
        echo "Error: subcommand '$subcmd' failed with exit code $status. Stopping queue."
        exit $status
    fi
done
