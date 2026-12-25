#!/bin/bash
# Play one simulated run straight into live.py. Usage: run.sh <folder from make.py> <seconds> find|scan
here=$(cd "$(dirname "$0")/.." && pwd); export SIM=$1 SIM_OUT=$1/sent.txt PATH=$here/sim:$PATH; rm -f "$SIM_OUT"
if [ "$3" = scan ]; then a=(10 8); "$here/.venv/bin/python" "$here/sim/app.py" "$(($2 + 20))" & else a=(777); fi
adb -s x logcat | timeout "$(($2 + 60))" "$here/.venv/bin/python" "$here/live.py" "$3" "$1" x "${a[@]}" & wait %1 2>/dev/null; p=$!; wait $p
pkill -f "[s]im/adb -s x"; true
