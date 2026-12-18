#!/bin/bash
# Usage: rotate.sh FOLDER KEEP
# Keeps the KEEP newest *.bak files in FOLDER and deletes the older ones. Other files are left alone.
dir="$1"
keep="$2"
ls -t $dir/*.bak | tail -n +$keep | xargs rm
