#!/bin/bash
# RAM-only trial of the optical -> Pi tap on the running DSP (no EEPROM write; a power cycle or
# 'revert' undoes it). Same 5 registers as make_tap_profile.py. Uses sigmatcpserver's REST API
# (GET/POST /register, port 13141), so it also works where dsptoolkit's TCP port 8086 is off. Run on the Pi.
#   ./tap_trial.sh show     read the 5 registers + ASRC2/ASRC7 ratio and lock
#   ./tap_trial.sh apply    write the tap values
#   ./tap_trial.sh revert   write the v15/DP192 values back
set -euo pipefail
API=http://127.0.0.1:13141
rd() { curl -fsS "$API/register/$1" | python3 -c 'import json,sys; print(json.load(sys.stdin)["values"][0])'; }
wr() {
    echo -n "write $1 = $2 : "
    curl -fsS -X POST -H 'Content-Type: application/json' -d "{\"address\":\"$1\",\"value\":\"$2\"}" "$API/register"; echo
    local got; got=$(rd "$1")
    [ $((got)) -eq $(($2)) ] || { echo "READBACK MISMATCH $1: $got"; exit 1; }
}
show() {
    for r in 0xF102 0xF142 0xF194 0xF195 0xF21C; do printf '%s=%s  ' "$r" "$(rd $r)"; done; echo
    printf 'SPDIF_LOCK_DET=%s  ASRC_LOCK(0xF580)=%s  ASRC2 ratio(0xF584)=%s  ASRC7 ratio(0xF589)=%s\n' \
        "$(rd 0xF600)" "$(rd 0xF580)" "$(rd 0xF584)" "$(rd 0xF589)"
    echo "(ratio/4096 = fs_in/fs_out; ASRC2 out = Pi I2S rate, ASRC7 out = DSP core rate)"
}
case "${1:-show}" in
apply)  wr 0xF102 0x0003; wr 0xF142 0x0004; wr 0xF21C 0x6C40; wr 0xF195 0x0000; wr 0xF194 0x0013; show ;;
revert) wr 0xF194 0x003B; wr 0xF195 0x003B; wr 0xF21C 0x0040; wr 0xF142 0x0000; wr 0xF102 0x0000; show ;;
show)   show ;;
*)      sed -n '2,7p' "$0"; exit 1 ;;
esac
