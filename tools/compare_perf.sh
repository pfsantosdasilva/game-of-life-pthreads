#!/usr/bin/env bash
# compare_perf.sh - Runs perf stat (5 repetitions) on life_par (row bands) and
# life_par_cols (column bands) with the same 2000x2000 input and saves the
# counters as text and CSV. THREADS (default 4) and OUT_DIR (default
# results/perf_comparison) can be overridden from the environment; use the
# number of physical cores, for example: THREADS=2 OUT_DIR=results/<host>/perf_comparison

set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v perf >/dev/null 2>&1; then
    echo "erro: 'perf' não encontrado. Instale com: sudo apt install linux-tools-common linux-tools-$(uname -r)" >&2
    exit 1
fi

make life_par life_par_cols

L=2000
C=2000
DENSITY=0.3
N_GEN=200
SEED=42
THREADS=${THREADS:-4}

INPUT_FILE="build/perf_input_${L}x${C}.txt"
OUT_DIR="${OUT_DIR:-results/perf_comparison}"
mkdir -p build "$OUT_DIR"

echo "Gerando entrada ${L}x${C} (${N_GEN} gerações)..."
python3 tools/gen_input.py "$L" "$C" "$DENSITY" "$N_GEN" "$SEED" -o "$INPUT_FILE"

EVENTS="cycles,instructions,cache-references,cache-misses,L1-dcache-loads,L1-dcache-load-misses,LLC-loads,LLC-load-misses"

run_perf() {
    local bin="$1"
    local label="$2"
    local out_txt="$OUT_DIR/${label}_T${THREADS}.txt"
    local out_csv="$OUT_DIR/${label}_T${THREADS}.csv"

    echo "Rodando perf (5 repetições) para $bin ($label) com $THREADS threads..."

    perf stat -r 5 -e "$EVENTS" -o "$out_txt" -- "$bin" "$INPUT_FILE" "$THREADS" > /dev/null
    perf stat -r 5 -x ';' -e "$EVENTS" -o "$out_csv" -- "$bin" "$INPUT_FILE" "$THREADS" > /dev/null
}

run_perf "./life_par" "linhas"
run_perf "./life_par_cols" "colunas"

echo ""
echo "=========================================================="
echo "Concluído! Resultados salvos em: $OUT_DIR/"
echo "=========================================================="
echo "--- Resumo: Divisão por LINHAS (life_par) ---"
cat "$OUT_DIR/linhas_T${THREADS}.txt"
echo ""
echo "--- Resumo: Divisão por COLUNAS (life_par_cols) ---"
cat "$OUT_DIR/colunas_T${THREADS}.txt"
