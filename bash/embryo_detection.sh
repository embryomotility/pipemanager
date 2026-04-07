#!/bin/bash

###################################################################
# Script Name  : embryo_detection.sh
# Description  : Runs the embryo detection pipeline for a given dataset.
#                Loads a detection image from the data directory into shared
#                memory, then runs the embryo detection model using ROI and
#                model parameters drawn from the EMOTILITY config file.
#
#                The pipeline tag identifies the config section to use. If
#                not supplied via -t, the tag is read from $data_dir/.pipetags
#                (a TOML file containing: tag = "<value>").
#
# Args          : -d <data_dir>   Path to the dataset directory (required)
#                 -t <tag>        Pipeline/config tag (optional)
#
# Environment  : EMOTILITY_CFG   Path to the EMOTILITY config file (required)
#
# Author        : Christopher Brittin
# Date          : 2026-04-07
# Email         : "cabritin" <at> "gmail." "com"
#
# Example       : embryo_detection.sh -d /data/experiment_01
#               : embryo_detection.sh -d /data/experiment_01 -t embryo_bf
###################################################################

cfg=$EMOTILITY_CFG
tag=""
data_dir=""

usage() {
    echo "Usage: $0 -d <data_dir> [-t <tag>]"
    exit 1
}

while getopts ":t:d:" opt; do
    case $opt in
        t) tag="$OPTARG" ;;
        d) data_dir="$OPTARG" ;;
        :) echo "Error: -$OPTARG requires an argument"; usage ;;
        \?) echo "Error: unknown option -$OPTARG"; usage ;;
    esac
done

if [[ -z "$data_dir" ]]; then
    echo "Error: -d <data_dir> is required"
    usage
fi

if [[ -z "$tag" ]]; then
    pipetags="$data_dir/.pipetags"
    if [[ -f "$pipetags" ]]; then
        tag=$(grep -E '^\s*tag\s*=' "$pipetags" | head -1 | sed 's/.*=\s*"\(.*\)".*/\1/')
    fi
    if [[ -z "$tag" ]]; then
        echo "Error: tag not provided and could not be read from $data_dir/.pipetags"
        echo "Please provide a tag with -t <tag> or ensure $data_dir/.pipetags contains: tag = \"<value>\""
        exit 1
    fi
fi

tmp_path=/dev/shm/detection_image.npy
model_path=$(python3 -c "import configparser; c=configparser.ConfigParser(interpolation=configparser.ExtendedInterpolation()); c.read('$cfg'); print(c['$tag']['model_path_detection'])")
roi_x=$(python3 -c "import configparser; c=configparser.ConfigParser(interpolation=configparser.ExtendedInterpolation()); c.read('$cfg'); print(c['$tag']['roi_x'])")
roi_y=$(python3 -c "import configparser; c=configparser.ConfigParser(interpolation=configparser.ExtendedInterpolation()); c.read('$cfg'); print(c['$tag']['roi_y'])")


load_image_data -t $tag -d $data_dir -m detection_image -o $tmp_path
run_embryo_detection --image $tmp_path -d $data_dir --model_path $model_path --roi_x $roi_x --roi_y $roi_y -m detection
