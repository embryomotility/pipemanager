#!/bin/bash

###################################################################
#Script Name	: mkdir_l1_bf.sh
#Description	: Sets up the data directory structure for a combined embryo + L1
#               motility analysis pipeline. Creates two subdirectories:
#                 <data_dir>/embryo  — identical structure to mkdir_embryo_bf.sh
#                 <data_dir>/l1      — processing, results, validation layout
#               for the given acquisition, instrument, strain, and date.
#Args           : -a <acquisition>  Acquisition name (relative to $EMOTILITY_ACQ)
#                 -i <instrument>   Instrument name
#                 -s <strain>       Strain name
#                 -d <date>         Acquisition date (YYYYMMDD)
#                 --clean-up        Delete the date subdirectory ($EMOTILITY_DATA/<instrument>/<strain>/<date>)
#                                   leaving the instrument and strain directories in place
#Env Vars       : EMOTILITY_ACQ   Root acquisition directory
#                 EMOTILITY_DATA  Root data directory
#                 EMOTILITY_MAT   Directory containing pipe_status.csv
#Author       	: Christopher Brittin
#Date           : 2026-04-13
#Email         	: "cabritin" <at> "gmail." "com"

#Example
# mkdir_l1_bf.sh -a my_acq -i scope1 -s N2 -d 20191205

###################################################################


# Default variable values
cwd=$(pwd)
verbose_mode=false
output_dir=""
pos="pos_0"  # fixed; bf_pointer always targets pos_0
clean_up=false
root_acq=$EMOTILITY_ACQ
root_data=$EMOTILITY_DATA
pipe_tag="embryo_bf"

# Function to display script usage
usage() {
 echo "Usage: $0 [OPTIONS]"
 echo "Options:"
 echo " -h, --help        Display this help message"
 #echo " -v, --verbose   Enable verbose mode"
 echo " -a, --acquistion  Specify the acquisition directory"
 echo " -i, --instrument  Specify instrument"
 echo " -s, --strain      Specify the strain name."
 echo " -d, --date        Specify date of acquisition. Should be in the form YYYYMMDD"
 echo " --clean-up        Delete the date subdirectory, leaving instrument and strain directories in place"
}

# Function to handle options and arguments
handle_options() {
  local parsed
  parsed=$(getopt -o a:p:i:s:d:h --long acquisition:,position:,instrument:,strain:,date:,clean-up,help -- "$@")
  if [ $? -ne 0 ]; then
    usage
    exit 1
  fi
  eval set -- "$parsed"

  while true; do
    case "$1" in
      -a|--acquisition)
        acq=$2; shift 2 ;;
      -p|--position)
        shift 2 ;;  # accepted for interface consistency; position is always pos_0
      -i|--instrument)
        instrument=$2; shift 2 ;;
      -s|--strain)
        strain=$2; shift 2 ;;
      -d|--date)
        date=$2; shift 2 ;;
      --clean-up)
        clean_up=true; shift ;;
      -h|--help)
        usage; exit 0 ;;
      --)
        shift; break ;;
      *)
        echo "Invalid option: $1" >&2; exit 1 ;;
    esac
  done
}

# Main script execution
handle_options "$@"

acq_dir=$root_acq/$acq
data_dir=$root_data/$instrument/$strain/$date

if [ "$clean_up" = true ]; then
  if [ -d "$data_dir" ]; then
    echo "Removing data directory: $data_dir"
    rm -rf "$data_dir"
  else
    echo "Directory does not exist, nothing to remove: $data_dir"
  fi
  exit 0
fi

echo "Linking to acquisition: $acq"
echo "Linking bright field pointer to: $pos"
echo "Setting up data directory: $data_dir"

mkdir -p $data_dir

# ── embryo subdirectory (identical to mkdir_embryo_bf.sh output) ──────────────

embryo_dir=$data_dir/embryo
mkdir -p $embryo_dir
cd $embryo_dir

cat > .pipetags <<EOF
tag = "${pipe_tag}"
instrument = "${instrument}"
strain = "${strain}"
date = "${date}"
control = 0
EOF

mkdir -p processing
mkdir -p processing/pixel_change
mkdir -p processing/pixel_norm

mkdir -p results
mkdir -p results/motility_fit
mkdir -p results/pixel_change

mkdir -p validation
mkdir -p logs

[ -L acquisition ] || ln -s $acq_dir acquisition

[ -L bf_pointer ] || ln -s acquisition/embryo/$pos bf_pointer

for bfscan_dir in acquisition/embryo/$pos/*BFScan*/; do
    if [ -d "$bfscan_dir" ]; then
        echo "Removing BFScan directory: $bfscan_dir"
        rm -rf "$bfscan_dir"
    fi
done

# ── l1 subdirectory ────────────────────────────────────────────────────────────

l1_dir=$data_dir/l1
mkdir -p $l1_dir
cd $l1_dir

mkdir -p processing
mkdir -p processing/rois
mkdir -p processing/masks
mkdir -p processing/labels

mkdir -p results

mkdir -p validation
mkdir -p validation/masks

[ -L acquisition ] || ln -s $acq_dir acquisition

l1_sub_dir=$(ls -d acquisition/l1/$pos/*/ 2>/dev/null | head -1)
[ -L bf_pointer ] || ln -s "$l1_sub_dir" bf_pointer

cd $cwd
