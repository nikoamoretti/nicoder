#!/bin/bash
# Usage: rotate.sh FOLDER KEEP
# Keeps the KEEP newest *.bak files in FOLDER and deletes the older ones. Other files are left alone.
set -u
dir="$1"
keep="$2"
count=0
while IFS= read -r name; do
  count=$((count + 1))
  if [ "$count" -gt "$keep" ]; then
    rm -- "$dir/$name"
  fi
done < <(cd "$dir" && ls -t -- *.bak 2>/dev/null)
exit 0
