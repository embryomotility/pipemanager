#!/bin/bash

###################################################################
# Script Name  : setup_data_dir.sh
# Description  : Dispatch script for setting up embryo data directories.
#                Routes to the appropriate mkdir script based on the
#                subcommand.
#
# Subcommands  : embryo_bf   Run mkdir_embryo_bf (bright field pipeline)
#                embryo_fl   Run mkdir_embryo_fl (fluorescence pipeline)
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
###################################################################

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$SCRIPT_DIR/../bin"

usage() {
    echo "Usage: $0 <embryo_bf|embryo_fl> [options...]"
    echo ""
    echo "Subcommands:"
    echo "  embryo_bf   Set up bright field data directory (mkdir_embryo_bf)"
    echo "  embryo_fl   Set up fluorescence data directory (mkdir_embryo_fl)"
    echo ""
    echo "Run '$0 embryo_bf --help' or '$0 embryo_fl --help' for subcommand options."
    exit 1
}

if [[ $# -lt 1 ]]; then
    echo "Error: subcommand required"
    usage
fi

subcmd="$1"
shift

case "$subcmd" in
    embryo_bf)
        bash "$BIN_DIR/mkdir_embryo_bf" "$@"
        ;;
    embryo_fl)
        bash "$BIN_DIR/mkdir_embryo_fl" "$@"
        ;;
    -h|--help)
        usage
        ;;
    *)
        echo "Error: unknown subcommand '$subcmd' (expected: embryo_bf|embryo_fl)"
        usage
        ;;
esac
