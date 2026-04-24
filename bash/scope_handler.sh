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


#!/bin/bash
CLIENT_IP=$1
CLIENT_PORT=$2
MESSAGE=$(cat)  # reads stdin

exec 200>/tmp/acq-trigger.lock
flock -x 200

source $HOME/.acq-trigger.env
source $HOME/.venv/embryomotility/bin/activate

ROOT_ACQ=$EMOTILITY_ACQ

STATUS=$(echo "$MESSAGE" | jq -r '.status')
ACQ_DIR=$(echo "$MESSAGE" | jq -r '.acquisition_dir')
TAG=$(echo "$MESSAGE"     | jq -r '.tag')
SCOPE=$(echo "$MESSAGE"   | jq -r '.scope')
STRAIN=$(echo "$MESSAGE"  | jq -r '.strain')
DATE=$(echo "$MESSAGE"    | jq -r '.date')
NOTES=$(echo "$MESSAGE"   | jq -r '.notes')


echo "Acquisition complete: $ACQ_DIR on $SCOPE"

dir_tag=$ROOT_ACQ/$ACQ_DIR/tags.json

if [[ ! -f "$dir_tag" ]]; then
  echo "ERROR: tag file not found: $dir_tag" >&2
  exit 1
fi

TAG_FILE_CONTENT=$(cat "$dir_tag")

mismatch=0
check_field() {
  local field="$1"
  local msg_val="$2"
  local file_val
  file_val=$(echo "$TAG_FILE_CONTENT" | jq -r ".$field")
  if [[ "$msg_val" != "$file_val" ]]; then
    echo "MISMATCH [$field]: message='$msg_val' tag_file='$file_val'" >&2
    mismatch=1
  fi
}

check_field "acquisition_dir" "$ACQ_DIR"
check_field "tag"              "$TAG"
check_field "scope"            "$SCOPE"
check_field "strain"           "$STRAIN"
check_field "date"             "$DATE"

if [[ $mismatch -ne 0 ]]; then
  echo "ERROR: tag file validation failed for $dir_tag" >&2
  exit 1
fi

echo "tag file validated: $dir_tag"

IFS=',' read -ra STRAINS <<< "$STRAIN"
for i in "${!STRAINS[@]}"; do
  setup_data_dir "$TAG" -a "$ACQ_DIR" -i "$SCOPE" -s "${STRAINS[$i]}" -d "$DATE" -p "pos_$i"
  emotility_queue -d "$EMOTILITY_DATA/$SCOPE/${STRAINS[$i]}/$DATE" -t "$TAG" --full
done
