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
pipe_tag="embryo_fl"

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
  parsed=$(getopt -o a:i:s:d:h --long acquisition:,position:,instrument:,strain:,date:,clean-up,help -- "$@")
  if [ $? -ne 0 ]; then
    usage
    exit 1
  fi
  eval set -- "$parsed"

  while true; do
    case "$1" in
      -a|--acquisition)
        acq=$2; shift 2 ;;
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
  matches=("${data_dir}"_*)
  if [ -e "${matches[0]}" ]; then
    for d in "${matches[@]}"; do
      echo "Removing data directory: $d"
      rm -rf "$d"
    done
  else
    echo "No directories found matching: ${data_dir}_*"
  fi
  exit 0
fi

echo "Linking to acquisition: $acq"
echo "Linking bright field pointer to: $pos"


i=0
for dir in $acq_dir/pos_*; do
	[ -d "$dir" ] || continue
	pos_dir="${data_dir}_${i}"
	
	echo "Setting up data directory: $pos_dir"
	
	mkdir -p $pos_dir
	
	fl_files=($dir/*Fluorescence*)
	if [ -e "${fl_files[0]}" ]; then
		fl_files_not_found=0
	else
		fl_files_not_found=1
	fi

	cd $pos_dir
	cp $pipe_status .

	cat > .pipetags <<EOF
tag = "${pipe_tag}"
instrument = "${instrument}"
strain = "${strain}"
date = "${date}"
control = ${fl_files_not_found}
EOF

	mkdir -p processing
	mkdir -p processing/pixel_change
	mkdir -p processing/pixel_norm

	mkdir -p results
	mkdir -p results/motility_fit
	mkdir -p results/pixel_change

	mkdir -p validation
	mkdir -p logs

	ln -s $acq_dir acquisition
	
	mkdir -p bf_pointer
	cd bf_pointer
	for imgfile in $dir/*BFMotility*; do
		ln -s $imgfile		
	done
	cd ..

	# Only create fl_pointer if Fluorescence files exist
	if [ "${fl_files_not_found}" -eq 0 ]; then
		mkdir -p fl_pointer
		cd fl_pointer
		for imgfile in "${fl_files[@]}"; do
			ln -s $imgfile
		done
		cd ..
	fi
	
	((i++))	

done

cd $cwd
