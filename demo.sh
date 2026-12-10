#!/usr/bin/env bash
# demo.sh - CIS 5370 live demo. Four commands, one per pipeline stage.
#
# BEFORE CLASS
#   1. incidents.csv must already be on the laptop. Do not download in class.
#   2. Terminal font to 18-24pt. Window maximised. Light background for projectors.
#   3. Run this whole script once on the presenting laptop and time it.
#   4. Keep a screen recording of a good run as a fallback.
#
# Press Enter between stages so you can talk over each result.

set -u
CSV="${1:-data/incidents.csv}"
OUT="demo_run"

pause() { echo; read -rp "   [Enter]"; echo; }
banner() { clear; echo "=============================================================="
           echo "  $1"; echo "=============================================================="; echo; }

if [ ! -f "$CSV" ]; then
  echo "incidents.csv not found at: $CSV"
  echo "Pass the path:  ./demo.sh /path/to/incidents.csv"
  exit 1
fi

mkdir -p "$OUT"

# --- the reproducibility claim: same input, same 24, every time -------------
banner "STAGE 1  Incident Selection - deterministic, reproducible"
echo "Dataset fingerprint (proves we all ran the same file):"
(md5sum "$CSV" 2>/dev/null || md5 -q "$CSV")
echo
echo "$ python3 src/select_incidents.py rank --input $CSV --output $OUT/candidates.csv"
pause
python3 src/select_incidents.py rank --input "$CSV" \
        --output "$OUT/candidates.csv" --manifest "$OUT/manifest.json"
pause

banner "STAGE 1  Run it again - byte-identical output"
echo "$ python3 src/select_incidents.py rank ... --output $OUT/candidates_2.csv"
python3 src/select_incidents.py rank --input "$CSV" \
        --output "$OUT/candidates_2.csv" --manifest "$OUT/manifest_2.json" >/dev/null 2>&1
if diff -q "$OUT/candidates.csv" "$OUT/candidates_2.csv" >/dev/null; then
  echo "  identical. The selection is not a judgment call - it is a hash ordering."
else
  echo "  FILES DIFFER - stop and investigate before presenting."
fi
pause

# --- stage 2/3: the sheet is checked by machine, not by eye ----------------
banner "STAGE 2  Evidence Verification - every claim carries a source URL"
echo "$ python3 src/validate_coding.py --coding select_24.csv"
pause
python3 src/validate_coding.py --coding "${SHEET:-select_24.csv}" || true
pause

banner "STAGE 3  Structured Coding - independent double-coding"
echo "$ python3 src/agreement.py compare --sheet run/stage3_input.csv"
pause
python3 src/agreement.py compare --sheet "${STAGE3:-run/stage3_input.csv}" || true
pause

# --- stage 4: the tables that are in the report ---------------------------
banner "STAGE 4  Comparative Analysis - the tables in the paper"
echo "$ python3 src/analyze.py --coding select_24.csv --outdir $OUT/stage4"
pause
python3 src/analyze.py --coding "${SHEET:-select_24.csv}" --outdir "$OUT/stage4" | tail -45
echo
echo "Wrote $OUT/stage4/analysis.md + 5 CSVs"
pause

banner "DONE"
echo "Repo: <insert GitHub URL>"
