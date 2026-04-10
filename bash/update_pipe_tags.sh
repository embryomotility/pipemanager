#!/usr/bin/env bash

set -euo pipefail

if [[ $# -ne 1 ]]; then
    echo "Usage: $0 <dataset_list.csv>" >&2
    exit 1
fi

input="$1"
root_data=$EMOTILITY_DATA

# Skip header row
tail -n +2 "$input" | while IFS=, read -r acquisition_dir position scope strain date data_dir pipe_tag control _rest; do
    full_data_dir="$root_data/$scope/$strain/$data_dir"
    if [[ ! -d "$full_data_dir" ]]; then
        echo "Directory not found, skipping: $data_dir" >&2
        continue
    fi

    control="${control:-0}"

    cat > "$full_data_dir/.pipetags" <<EOF
tag = "${pipe_tag}"
instrument = "${scope}"
strain = "${strain}"
date = "${date}"
control = ${control}
EOF

    echo "Updated .pipetags: $full_data_dir"
done
