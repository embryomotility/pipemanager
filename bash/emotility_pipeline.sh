#!/bin/bash

###################################################################
#Script Name	:                                                                                           
#Description	: 
#Args           	:                                                                                           
#Author       	:Christopher Brittin
#Date           :2019-12-05                                                
#Email         	:"cabritin" <at> "gmail." "com"                                          

#Example

###################################################################


# Default variable values
cwd=$(pwd)
verbose_mode=false
output_dir=""
clean_up=false
overwrite=false
post_migration=false
validation_only=false
root_data=$EMOTILITY_DATA
pipe_status_file=pipe_status.csv

# Function to display script usage
usage() {
 echo "Usage: $0 [OPTIONS]"
 echo "Options:"
 echo " -h, --help        Display this help message"
 #echo " -v, --verbose   Enable verbose mode"
 echo " -i, --instrument  Specify instrument"
 echo " -s, --strain      Specify the strain name."
 echo " -d, --date        Specify date of acquisition. Should be in the form YYYYMMDD"
 echo " --post-migration   Only run post-migration steps (pixel-change, fit, summarize, RAM load/unload)"
 echo " --validation-only  Only run validate functions of detection, stage, and hatch"
}

# Function to handle options and arguments
handle_options() {
  local parsed
  parsed=$(getopt -o i:s:d:h --long instrument:,strain:,date:,clean-up,overwrite,post-migration,validation-only,help -- "$@")
  if [ $? -ne 0 ]; then
    usage
    exit 1
  fi
  eval set -- "$parsed"

  while true; do
    case "$1" in
      -i|--instrument)
        instrument=$2; shift 2 ;;
      -s|--strain)
        strain=$2; shift 2 ;;
      -d|--date)
        date=$2; shift 2 ;;
      --clean-up)
        clean_up=true; shift ;;
      --overwrite)
        overwrite=true; shift ;;
      --post-migration)
        post_migration=true; shift ;;
      --validation-only)
        validation_only=true; shift ;;
      -h|--help)
        usage; exit 0 ;;
      --)
        shift; break ;;
      *)
        echo "Invalid option: $1" >&2; exit 1 ;;
    esac
  done
}

is_complete() {
    local pipe_status=$1
    local result
    result=$(awk -F',' 'NR>0 {print $3}' "$pipe_status" | grep -c '^1$')
    [ "$result" -gt 0 ]
}

run_script() {
    local pipe_status=$1
    local name=$2
    local script=$3
    
    awk -F',' -v name="$name" 'BEGIN{OFS=","} $1==name {$2=1} {print}' $pipe_status > tmp && mv tmp $pipe_status
    
    "$script" --pipe_status $pipe_status --pipe_tag $name "${@:4}"
    
    if [ $? -ne 0 ]; then
        echo "Script $name failed. Halting pipeline."
        exit 1
    fi
}


# Main script execution
handle_options "$@"

data_dir=$root_data/$instrument/$strain/$date
cd $data_dir
pipe_status_path=$data_dir/$pipe_status_file

echo "Passing directory through pipe: $data_dir"

if $validation_only; then
    echo "Running validation only..."
    echo "Deleting burst data from RAM..."
    load_embryo_data_to_ram -d $data_dir -m rm_struct_burst_roi
    echo "Deleting mask data from RAM..."
    load_embryo_data_to_ram -d $data_dir -m rm_struct_burst_masks
    echo "Loading burst data to RAM..."
    load_embryo_data_to_ram -d $data_dir -t embryo_bf -m struct_burst_roi
    echo "Loading mask data to RAM..."
    load_embryo_data_to_ram -d $data_dir -t embryo_bf -m struct_burst_masks
    embryo_detection -t embryo_bf -d $data_dir -m validate
    embryo_stage -t embryo_bf -d $data_dir -m validate
    embryo_hatch -t embryo_bf -d $data_dir -m validate
    echo "Deleting burst data from RAM..."
    load_embryo_data_to_ram -d $data_dir -m rm_struct_burst_roi
    echo "Deleting mask data from RAM..."
    load_embryo_data_to_ram -d $data_dir -m rm_struct_burst_masks
    cd $cwd
    exit 0
fi

if $post_migration; then
    echo "Running post-migration only..."
    echo "Running embryo-motility-fit"
    run_script $pipe_status_path embryo-motility-fit embryo_motility_fit -t embryo_bf -d $data_dir -m pipe
    echo "Running embryo-summarize"
    run_script $pipe_status_path embryo-summarize embryo_summarize -t embryo_bf -d $data_dir -m pipe
    cd $cwd
    exit 0
fi


echo "Running embryo-detection..."
if ! $overwrite && is_complete "$pipe_status_path"; then
    echo "embryo-detection already completed; skipping...."
else
    run_script $pipe_status_path embryo-detection embryo_detection -t embryo_bf -d $data_dir -m pipe
fi

echo "Loading burst data to RAM..."
load_embryo_data_to_ram -d $data_dir -t embryo_bf -m struct_burst_roi

echo "Loading mask data to RAM..."
load_embryo_data_to_ram -d $data_dir -t embryo_bf -m struct_burst_masks

echo "Running embryo-stage"
if ! $overwrite && is_complete "$pipe_status_path"; then
    echo "embryo-stage already completed; skipping...."
else
    run_script $pipe_status_path embryo-stage embryo_stage -t embryo_bf -d $data_dir -m pipe
fi

echo "Running embryo-pixel-change"
if ! $overwrite && is_complete "$pipe_status_path"; then
    echo "embryo-pixel-change already completed; skipping...."
else
    run_script $pipe_status_path embryo-pixel-change embryo_pixel_change -t embryo_bf -d $data_dir -m pipe
fi

echo "Running embryo-hatch"
if ! $overwrite && is_complete "$pipe_status_path"; then
    echo "embryo-hatch already completed; skipping...."
else
    run_script $pipe_status_path embryo-hatch embryo_hatch -t embryo_bf -d $data_dir -m pipe
fi

echo "Running embryo-motility-fit"
if ! $overwrite && is_complete "$pipe_status_path"; then
    echo "embryo-motility-fit already completed; skipping...."
else
    run_script $pipe_status_path embryo-motility-fit embryo_motility_fit -t embryo_bf -d $data_dir -m pipe
fi


echo "Running embryo-summarize"
if ! $overwrite && is_complete "$pipe_status_path"; then
    echo "embryo-summarize already completed; skipping...."
else
    run_script $pipe_status_path embryo-summarize embryo_summarize -t embryo_bf -d $data_dir -m pipe
fi


echo "Deleting burst data from RAM..."
load_embryo_data_to_ram -d $data_dir -m rm_struct_burst_roi


echo "Deleting mask data from RAM..."
load_embryo_data_to_ram -d $data_dir -m rm_struct_burst_masks


cd $cwd
