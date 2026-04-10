#!/bin/bash

###################################################################
#Script Name	: mkdir_embryo_bf.sh
#Description	: Sets up the data directory structure for an embryo motility
#               analysis pipeline. Creates subdirectories for processing,
#               results, and validation; copies the pipeline status file;
#               symlinks the acquisition directory; and creates a bf_pointer
#               symlink to the bright field directory for the specified position.
#Args           : -a <acquisition>  Acquisition name (relative to $EMOTILITY_ACQ)
#                 -p <position>     Position directory for bright field pointer (default: pos_0)
#                 -i <instrument>   Instrument name
#                 -s <strain>       Strain name
#                 -d <date>         Acquisition date (YYYYMMDD)
#                 --clean-up        Delete the date subdirectory ($EMOTILITY_DATA/<instrument>/<strain>/<date>)
#                                   leaving the instrument and strain directories in place
#Env Vars       : EMOTILITY_ACQ   Root acquisition directory
#                 EMOTILITY_DATA  Root data directory
#                 EMOTILITY_MAT   Directory containing pipe_status.csv
#Author       	: Christopher Brittin
#Date           : 2026-03-25
#Email         	: "cabritin" <at> "gmail." "com"

#Example
# mkdir_embryo_bf.sh -a my_acq -i scope1 -s N2 -d 20191205

###################################################################


# Default variable values
cwd=$(pwd)
verbose_mode=false
output_dir=""
pos="pos_0"
clean_up=false
root_acq=$EMOTILITY_ACQ
root_data=$EMOTILITY_DATA
pipe_status=$EMOTILITY_MAT/pipe_status.csv
pipe_tag="embryo_bf"

# Function to display script usage
usage() {
 echo "Usage: $0 [OPTIONS]"
 echo "Options:"
 echo " -h, --help        Display this help message"
 #echo " -v, --verbose   Enable verbose mode"
 echo " -a, --acquistion  Specify the acquisition directory"
 echo " -p, --position    Specify the position directory linking bright field pointer. Default is pos_0."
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
        pos=$2; shift 2 ;;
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

cd $data_dir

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

num_bfs=$(find acquisition/$pos -mindepth 1 -type d | wc -l)

if [ $num_bfs -eq 1 ]
then
	bfptr=$(find acquisition/$pos -mindepth 1 -type d)
	[ -L bf_pointer ] || ln -s $bfptr bf_pointer
else
	[ -L bf_pointer ] || ln -s acquisition/$pos bf_pointer
fi


cd $cwd
