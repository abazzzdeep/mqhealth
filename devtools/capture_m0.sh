#!/bin/bash
# TEST-ONLY. Read-only DISPLAY captures from the disposable MQ container (default name: mqtest).
# Usage: devtools/capture_m0.sh [container] > m0_capture.txt
CONTAINER="${1:-mqtest}"
cap() { qm="$1"; shift; echo "=== runmqsc $qm :: $* ==="; printf '%s\n' "$@" | docker exec -i "$CONTAINER" runmqsc "$qm" 2>&1; echo "rc=${PIPESTATUS[1]}"; }
cap QM1 "DISPLAY QMSTATUS"
cap QM1 "DISPLAY QMSTATUS" "DISPLAY QMGR QMNAME DEFCLXQ"
cap QM1 "DISPLAY QLOCAL(*) CURDEPTH MAXDEPTH USAGE"
cap QM1 "DISPLAY QLOCAL(NO.SUCH.QUEUE)"
cap QM1 "DISPLAY CHSTATUS(*)"
cap QM1 "DISPLAY CHANNEL(*) CHLTYPE"
cap QM1 "DISPLAY LSSTATUS(*)"
cap QM1 "DISPLAY LSSTATUS(NO.SUCH.LISTENER)"
cap QM1 "DISPLAY LISTENER(*)"
cap QM1 "DISPLAY NOSUCHOBJECT"
cap QM1 "DISPLAY QMSTATUS" "DISPLAY QLOCAL(NO.SUCH.QUEUE)" "DISPLAY QMGR QMNAME"
cap QM2 "DISPLAY QMSTATUS"
