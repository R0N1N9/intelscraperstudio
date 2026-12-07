#!/usr/bin/env bash
# Double-click this on a Mac to start intelscraperstudio from this folder.
cd "$(dirname "$0")" || exit 1
./run.sh || { echo; echo "The app stopped with a problem. See the messages above."; read -r -p "Press Return to close this window. "; }
