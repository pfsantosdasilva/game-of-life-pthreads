#!/usr/bin/env bash
# run_bench.sh - One-command benchmark for the many-core machine.
#
# Checks that gcc, python3 and make are available, rebuilds and tests the
# programs (make clean all test), runs tools/bench.py (all arguments are passed
# through, for example --smt, --perf or --quick) and then tools/plot.py on the
# resulting CSV. A plotting failure (for example matplotlib missing) only warns:
# the CSV and machine.txt are kept. At the end it prints the results directory
# to send back.

set -u
cd "$(dirname "$0")/.." || exit 1

for tool in gcc python3 make; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "error: $tool is required but not installed" >&2
        exit 1
    fi
done

make clean all test || { echo "error: build or tests failed" >&2; exit 1; }

host="$(hostname | cut -d. -f1)"
out="results/$host"
prev=""
for a in "$@"; do
    [ "$prev" = "--out" ] && out="$a"
    prev="$a"
done

python3 tools/bench.py "$@" || { echo "error: bench.py failed" >&2; exit 1; }

python3 tools/plot.py "$out/bench.csv" ||
    echo "warning: plotting failed; install matplotlib (pip install --user matplotlib) and run: python3 tools/plot.py $out/bench.csv" >&2

echo
echo "Results are in: $out"
echo "Send back the folder $out/"
