#!/bin/bash

###################################################################
# Script Name  : pipeline.sh
# Description  : Dispatch script for embryo analysis pipelines.
#                Loads pipeline parameters from the EMOTILITY config
#                file and runs the specified subcommand.
#
#                The pipeline tag identifies the config section to use.
#                If not supplied via -t, the tag is read from
#                $data_dir/.pipetags (TOML: tag = "<value>").
#
# Subcommands  : detect   Run embryo detection pipeline
#                stage    Run embryo staging pipeline
#
# Args          : -s <subcommand>  Subcommand to run: detect|stage (required)
#                 -d <data_dir>    Path to the dataset directory (required)
#                 -t <tag>         Pipeline/config tag (optional)
#
# Environment  : EMOTILITY_CFG   Path to the EMOTILITY config file (required)
#
# Author        : Christopher Brittin
# Date          : 2026-04-08
# Email         : "cabritin" <at> "gmail." "com"
#
# Example       : pipeline.sh -s detect -d /data/experiment_01
#               : pipeline.sh -s stage  -d /data/experiment_01 -t embryo_bf
###################################################################

cfg=$EMOTILITY_CFG
tag=""
data_dir=""
subcmd=""
use_ram=false
tmp_detection_path=/dev/shm/detection_image.npy
tmp_burst_path=/dev/shm/burst_data.npy
tmp_mask_path=/dev/shm/masks.npy
tmp_image_path=/dev/shm/image_data.npy
tmp_l1_bg_path=/dev/shm/l1_background.npy
 

usage() {
    echo "Usage: $0 -s <detect|detect_l1|stage_fold|stage_hatch|pixel_change|motility_fit|track_l1|load_burst|rm_burst|load_image|rm_image|view_burst|view_image|update_validation> -d <data_dir> [-t <tag>] [-r]"
    exit 1
}

while getopts ":s:t:d:r" opt; do
    case $opt in
        s) subcmd="$OPTARG" ;;
        t) tag="$OPTARG" ;;
        d) data_dir="$OPTARG" ;;
        r) use_ram=true ;;
        :) echo "Error: -$OPTARG requires an argument"; usage ;;
        \?) echo "Error: unknown option -$OPTARG"; usage ;;
    esac
done

if [[ -z "$subcmd" ]]; then
    echo "Error: -s <subcommand> is required (detect|stage_fold|stage_hatch|pixel_change|motility_fit|summarize|load_burst|rm_burst|view_burst|update_validation)"
    usage
fi

if [[ "$subcmd" != "detect" && "$subcmd" != "detect_l1" && "$subcmd" != "stage_fold" && "$subcmd" != "stage_hatch" && "$subcmd" != "pixel_change" && "$subcmd" != "motility_fit" && "$subcmd" != "summarize" && "$subcmd" != "track_l1" && "$subcmd" != "load_burst" && "$subcmd" != "rm_burst" && "$subcmd" != "load_image" && "$subcmd" != "rm_image" && "$subcmd" != "view_burst" && "$subcmd" != "view_image" && "$subcmd" != "update_validation" ]]; then
    echo "Error: unknown subcommand '$subcmd' (expected: detect|detect_l1|stage_fold|stage_hatch|pixel_change|motility_fit|summarize|track_l1|load_burst|rm_burst|load_image|rm_image|view_burst|view_image|update_validation)"
    usage
fi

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

cfg_get() {
    python3 -c "import configparser; c=configparser.ConfigParser(interpolation=configparser.ExtendedInterpolation()); c.read('$cfg'); print(c['$tag']['$1'])"
}

case "$subcmd" in
    detect)
        model_path=$(cfg_get model_path_detection)
        roi_x=$(cfg_get roi_x)
        roi_y=$(cfg_get roi_y)

        load_image_data -t $tag -d $data_dir -m detection_image -o $tmp_detection_path
        run_embryo_detection --image $tmp_detection_path -d $data_dir --model_path $model_path --roi_x $roi_x --roi_y $roi_y -m detection
        ;;
    stage_fold)
        resnet_checkpoint=$(cfg_get model_path_stage_resnet_checkpoint)
        resnet1d_checkpoint=$(cfg_get model_path_stage_resnet1d_checkpoint)
	magnification=$(cfg_get magnification)
	roi=$(cfg_get roi_x)

        run_embryo_fold_predict --burst_data $tmp_burst_path --masks $tmp_mask_path -d $data_dir --resnet_checkpoint $resnet_checkpoint --resnet1d_checkpoint $resnet1d_checkpoint --magnification $magnification --roi_size $roi -m run
        ;;

    pixel_change)
        run_embryo_pixel_change --burst_data $tmp_burst_path --masks $tmp_mask_path -d $data_dir  -m pixel_change
        run_embryo_pixel_change --burst_data $tmp_burst_path --masks $tmp_mask_path -d $data_dir  -m proportion_pixel_change
        ;;
    
    stage_hatch)
        model_path=$(cfg_get model_path_hatch)
        
	run_embryo_hatch --burst_data $tmp_burst_path -d $data_dir --model_path $model_path -m run
	run_embryo_hatch --burst_data $tmp_burst_path -d $data_dir --model_path $model_path -m validate
        ;;
    
    motility_fit)

	run_embryo_motility_fit -d $data_dir --config $cfg -m run
        ;;

    detect_l1)
        l1_model_path=$(cfg_get l1_model_path)
        l1_roi_x=$(cfg_get l1_roi_x)
        l1_roi_y=$(cfg_get l1_roi_y)
        l1_threshold=$(cfg_get l1_detection_threshold)
        l1_script="$(dirname "$(dirname "$(dirname "$0")")")/l1-tracking/scripts/l1_detection.py"

        load_image_data -t $tag -d $data_dir -m l1_background -o $tmp_l1_bg_path
        python3 "$l1_script" -m detect -d $data_dir \
            --model_path $l1_model_path \
            --roi_x $l1_roi_x \
            --roi_y $l1_roi_y \
            --threshold $l1_threshold \
            --background $tmp_l1_bg_path
        ;;

    track_l1)
        l1_max_dist=$(cfg_get l1_max_dist)
        l1_max_missed=$(cfg_get l1_max_missed)
        l1_area_ratio=$(cfg_get l1_area_ratio)
        l1_dt=$(cfg_get l1_dt)
        l1_px_um=$(cfg_get l1_px_um)
        l1_larva_label=$(cfg_get l1_larva_label)
        l1_script="$(dirname "$(dirname "$(dirname "$0")")")/l1-tracking/scripts/run_l1_tracking.py"

        python3 "$l1_script" -m run -d $data_dir \
            --max_dist $l1_max_dist \
            --max_missed $l1_max_missed \
            --area_ratio $l1_area_ratio \
            --dt $l1_dt \
            --px_um $l1_px_um \
            --larva_label $l1_larva_label
        ;;

    summarize)
        script_dir="$(dirname "$(dirname "$0")")/scripts"
        python3 "$script_dir/summarize.py" -m run -d $data_dir -c $cfg -t $tag
        ;;



    load_burst)
	load_image_data -t $tag -d $data_dir -m struct_burst_roi -o $tmp_burst_path
        load_image_data -t $tag -d $data_dir -m struct_burst_masks -o $tmp_mask_path
        ;;
    
    rm_burst)
	rm $tmp_burst_path
        rm $tmp_mask_path
        ;;

    load_image)
        load_image_data -t $tag -d $data_dir -m struct_burst_image -o $tmp_image_path
        ;;

    rm_image)
        rm $tmp_image_path
        ;;

    view_burst)
        view_burst_data --array $tmp_burst_path --masks $tmp_mask_path -d $data_dir --stage --hatch
        ;;

    view_image)
        if [[ "$use_ram" == true ]]; then
            view_image_data --image $tmp_image_path -d $data_dir
        else
            view_image_data -d $data_dir
        fi
        ;;

    update_validation)
        resnet_checkpoint=$(cfg_get model_path_stage_resnet_checkpoint)
        resnet1d_checkpoint=$(cfg_get model_path_stage_resnet1d_checkpoint)
	magnification=$(cfg_get magnification)
	roi=$(cfg_get roi_x)
        model_path=$(cfg_get model_path_hatch)

        run_embryo_fold_predict --burst_data $tmp_burst_path --masks $tmp_mask_path -d $data_dir --resnet_checkpoint $resnet_checkpoint --resnet1d_checkpoint $resnet1d_checkpoint --magnification $magnification --roi_size $roi -m validate
        run_embryo_hatch --burst_data $tmp_burst_path -d $data_dir --model_path $model_path -m validate
        ;;

esac
