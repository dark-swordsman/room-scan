#!/bin/bash
# Play one simulated live run straight into live.py. Usage: run.sh <folder from make.py> <seconds>
here=$(cd "$(dirname "$0")/.." && pwd); export SIM=$1 SIM_OUT=$1/sent.txt PATH=$here/sim:$PATH; rm -f "$SIM_OUT"
adb -s x logcat | "$here/.venv/bin/python" "$here/live.py" "$1" 777 "$2" x & sleep "$(($2 + 14))"; kill %1 2>/dev/null; pkill -f "[s]im/adb -s x" ; true
