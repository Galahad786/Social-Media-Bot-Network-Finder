#!/usr/bin/env bash
set -euo pipefail

# Cross-platform build, data generation, k-sweep, OpenMP/MPI benchmark, verification, plot & RPC test.

SIZES="${SIZES:-10000 100000 500000}"
KS="${KS:-1 2 4 6 8 10 15 20 25 30 40}"
THREADS_LIST="${THREADS_LIST:-1 2 4 8}"
PROCS_LIST="${PROCS_LIST:-1 2 4 8}"
SEED="${SEED:-42}"
BENCH_K="${BENCH_K:-10}"
VERIFY_ONLY="${VERIFY_ONLY:-0}"

mkdir -p data results

# Detect Python.
if command -v python3 >/dev/null 2>&1 && python3 -c "import sys" >/dev/null 2>&1; then
    PYTHON=python3
elif command -v python >/dev/null 2>&1; then
    PYTHON=python
else
    echo "ERROR: Python not found." >&2
    exit 1
fi

# Detect MPI runner & oversubscribe flag.
if command -v mpirun >/dev/null 2>&1; then
    MPIRUN=mpirun
    if mpirun --help 2>&1 | grep -q -- '--oversubscribe'; then
        MPI_EXTRA=(--oversubscribe)
    else
        MPI_EXTRA=()
    fi
elif command -v mpiexec >/dev/null 2>&1; then
    MPIRUN=mpiexec
    MPI_EXTRA=()
else
    echo "ERROR: Neither mpirun nor mpiexec found." >&2
    exit 1
fi

# Detect CPU core count and record system info.
if command -v nproc >/dev/null 2>&1; then
    CORES="$(nproc)"
else
    CORES="${NUMBER_OF_PROCESSORS:-unknown}"
fi

{
    echo "date=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "uname=$(uname -a)"
    echo "logical_cores=$CORES"
    echo "python=$($PYTHON --version 2>&1)"
    echo "mpirun=$MPIRUN ${MPI_EXTRA[*]:-}"
    if command -v lscpu >/dev/null 2>&1; then
        lscpu | grep -E "Model name|Core\(s\) per socket|CPU\(s\)|Socket" || true
    fi
} > results/system_info.txt

echo "=== System info (cores=$CORES) ==="
cat results/system_info.txt

# 1. Build with -O3.
echo "=== Building bots_omp and bots_mpi (-O3) ==="
make clean
make all

if [ -x ./bots_omp.exe ]; then
    OMP_BIN=./bots_omp.exe
    MPI_BIN=./bots_mpi.exe
else
    OMP_BIN=./bots_omp
    MPI_BIN=./bots_mpi
fi

# Helper: extract timing fields from program stdout.
parse_val() {
    local text="$1"
    local key="$2"
    echo "$text" | awk -v k="$key" '$1 == k { print $2; exit }'
}

parse_kv() {
    local text="$1"
    local key="$2"
    echo "$text" | sed -n "s/.*${key}=\([^ ]*\).*/\1/p" | head -n 1
}

# 2. Generate datasets.
echo "=== Generating datasets (seed=$SEED) ==="
for N in $SIZES; do
    G="data/graph_${N}.txt"
    T="data/truth_${N}.txt"
    if [ ! -f "$G" ] || [ ! -f "$T" ]; then
        $PYTHON generate.py "$N" --seed "$SEED" --outdir data
    else
        echo "Using existing $G and $T"
    fi
done

# 3. Sweep k on all sizes using OpenMP (max bench threads) and verify against MPI.
echo "=== Running k sweep ==="
SWEEP_CSV="results/k_sweep.csv"
echo "N,k,strong_edges,rounds,step1_s,step2_s,total_s,found,total_groups,detected_groups,normal_flagged,bot_flagged,total_flagged" > "$SWEEP_CSV"

for N in $SIZES; do
    G="data/graph_${N}.txt"
    T="data/truth_${N}.txt"
    for k in $KS; do
        OUT_OMP="results/tmp_omp_${N}_k${k}.txt"
        LOG="$($OMP_BIN "$G" "$k" 8 "$OUT_OMP")"
        STRONG="$(parse_kv "$LOG" "strong_edges")"
        ROUNDS="$(parse_kv "$LOG" "Rounds:" || true)"
        if [ -z "$ROUNDS" ]; then
            ROUNDS="$(echo "$LOG" | awk '/^Rounds:/ { print $2; exit }')"
        fi
        S1="$(echo "$LOG" | awk '/^Step 1:/ { print $3; exit }')"
        S2="$(echo "$LOG" | awk '/^Step 2:/ { print $3; exit }')"
        TOT="$(echo "$LOG" | awk '/^Total:/ { print $2; exit }')"
        EVAL="$($PYTHON evaluate.py "$T" "$OUT_OMP" --csv-row)"
        echo "${N},${k},${STRONG},${ROUNDS},${S1},${S2},${TOT},${EVAL}" >> "$SWEEP_CSV"
        echo "N=$N k=$k -> strong=$STRONG rounds=$ROUNDS total=${TOT}s eval=$EVAL"

        # Save representative result file for BENCH_K (used by draw_group.py and RPC test).
        if [ "$k" = "$BENCH_K" ]; then
            cp "$OUT_OMP" "results/result_${N}_k${k}.txt"
        else
            rm -f "$OUT_OMP"
        fi
    done
done

# Verify OpenMP vs MPI exact output equality across all k on smallest size and at BENCH_K on all sizes.
echo "=== Verifying OpenMP vs MPI output equality ==="
FIRST_N="$(echo "$SIZES" | awk '{print $1}')"
for k in $KS; do
    G="data/graph_${FIRST_N}.txt"
    OUT_O="results/verify_omp.txt"
    OUT_M="results/verify_mpi.txt"
    $OMP_BIN "$G" "$k" 4 "$OUT_O" >/dev/null
    "$MPIRUN" "${MPI_EXTRA[@]}" -n 4 "$MPI_BIN" "$G" "$k" "$OUT_M" >/dev/null
    cmp -s "$OUT_O" "$OUT_M" || { echo "MISMATCH on N=$FIRST_N k=$k!" >&2; exit 1; }
done
echo "Verified identical outputs for all k on N=$FIRST_N (4 threads vs 4 MPI ranks)."

# 4. Parallel scaling benchmarks (OpenMP threads and MPI processes 1,2,4,8) at BENCH_K.
echo "=== Benchmarking OpenMP & MPI scaling (k=$BENCH_K) ==="
OMP_CSV="results/timings_omp.csv"
MPI_CSV="results/timings_mpi.csv"
echo "N,k,threads,strong_edges,rounds,step1_s,step2_s,total_s,speedup_total,speedup_step1" > "$OMP_CSV"
echo "N,k,procs,strong_edges,rounds,bcast_s,step1_s,step2_s,total_s,speedup_total,speedup_step1" > "$MPI_CSV"

for N in $SIZES; do
    G="data/graph_${N}.txt"
    REF_FILE="results/result_${N}_k${BENCH_K}.txt"
    if [ ! -f "$REF_FILE" ]; then
        $OMP_BIN "$G" "$BENCH_K" 1 "$REF_FILE" >/dev/null
    fi

    BASE_TOT=""
    BASE_S1=""
    for th in $THREADS_LIST; do
        OUT_O="results/verify_omp.txt"
        LOG="$($OMP_BIN "$G" "$BENCH_K" "$th" "$OUT_O")"
        cmp -s "$REF_FILE" "$OUT_O" || { echo "MISMATCH OpenMP N=$N threads=$th!" >&2; exit 1; }
        STRONG="$(parse_kv "$LOG" "strong_edges")"
        ROUNDS="$(echo "$LOG" | awk '/^Rounds:/ { print $2; exit }')"
        S1="$(echo "$LOG" | awk '/^Step 1:/ { print $3; exit }')"
        S2="$(echo "$LOG" | awk '/^Step 2:/ { print $3; exit }')"
        TOT="$(echo "$LOG" | awk '/^Total:/ { print $2; exit }')"
        if [ -z "$BASE_TOT" ]; then
            BASE_TOT="$TOT"
            BASE_S1="$S1"
        fi
        SP_TOT="$(awk -v b="$BASE_TOT" -v t="$TOT" 'BEGIN { printf "%.3f", (t>0)?b/t:0 }')"
        SP_S1="$(awk -v b="$BASE_S1" -v t="$S1" 'BEGIN { printf "%.3f", (t>0)?b/t:0 }')"
        echo "${N},${BENCH_K},${th},${STRONG},${ROUNDS},${S1},${S2},${TOT},${SP_TOT},${SP_S1}" >> "$OMP_CSV"
        echo "OMP N=$N th=$th -> s1=${S1}s s2=${S2}s tot=${TOT}s speedup=${SP_TOT}x"
    done

    BASE_TOT=""
    BASE_S1=""
    for np in $PROCS_LIST; do
        OUT_M="results/verify_mpi.txt"
        LOG="$("$MPIRUN" "${MPI_EXTRA[@]}" -n "$np" "$MPI_BIN" "$G" "$BENCH_K" "$OUT_M")"
        cmp -s "$REF_FILE" "$OUT_M" || { echo "MISMATCH MPI N=$N procs=$np!" >&2; exit 1; }
        STRONG="$(parse_kv "$LOG" "strong_edges")"
        ROUNDS="$(echo "$LOG" | awk '/^Rounds:/ { print $2; exit }')"
        BC="$(echo "$LOG" | awk '/^Bcast:/ { print $2; exit }')"
        S1="$(echo "$LOG" | awk '/^Step 1:/ { print $3; exit }')"
        S2="$(echo "$LOG" | awk '/^Step 2:/ { print $3; exit }')"
        TOT="$(echo "$LOG" | awk '/^Total:/ { print $2; exit }')"
        if [ -z "$BASE_TOT" ]; then
            BASE_TOT="$TOT"
            BASE_S1="$S1"
        fi
        SP_TOT="$(awk -v b="$BASE_TOT" -v t="$TOT" 'BEGIN { printf "%.3f", (t>0)?b/t:0 }')"
        SP_S1="$(awk -v b="$BASE_S1" -v t="$S1" 'BEGIN { printf "%.3f", (t>0)?b/t:0 }')"
        echo "${N},${BENCH_K},${np},${STRONG},${ROUNDS},${BC},${S1},${S2},${TOT},${SP_TOT},${SP_S1}" >> "$MPI_CSV"
        echo "MPI N=$N np=$np -> bc=${BC}s s1=${S1}s s2=${S2}s tot=${TOT}s speedup=${SP_TOT}x"
    done
done

rm -f results/verify_omp.txt results/verify_mpi.txt results/tmp_omp_*.txt

# 5. Draw one found bot group from the largest tested size.
LAST_N="$(echo "$SIZES" | awk '{print $NF}')"
echo "=== Drawing bot_group.png from N=$LAST_N k=$BENCH_K ==="
$PYTHON draw_group.py "data/graph_${LAST_N}.txt" "data/truth_${LAST_N}.txt" "results/result_${LAST_N}_k${BENCH_K}.txt" --out bot_group.png

# 6. Test threaded XML-RPC server with concurrent clients.
echo "=== Testing RPC server and concurrent clients ==="
PORT=18765
$PYTHON rpc_server.py "results/result_${LAST_N}_k${BENCH_K}.txt" --port "$PORT" > results/rpc_server.log 2>&1 &
SRV_PID=$!
trap 'kill "$SRV_PID" 2>/dev/null || true' EXIT
sleep 1

SAMPLE_BOT="$(head -n 1 "data/truth_${LAST_N}.txt" | awk '{print $1}')"
$PYTHON client_lookup.py "$SAMPLE_BOT" 0 --url "http://127.0.0.1:${PORT}" --repeat 20 > results/rpc_lookup.log 2>&1 &
P1=$!
$PYTHON client_report.py 10 --url "http://127.0.0.1:${PORT}" --repeat 20 > results/rpc_report.log 2>&1 &
P2=$!
wait "$P1"
wait "$P2"

# Also confirm clear error on invalid account id (expect non-zero exit code 2).
if $PYTHON client_lookup.py 999999999 --url "http://127.0.0.1:${PORT}" > results/rpc_invalid.log 2>&1; then
    echo "ERROR: Invalid ID check should have failed!" >&2
    exit 1
fi
cat results/rpc_lookup.log
cat results/rpc_report.log
cat results/rpc_invalid.log

kill "$SRV_PID" 2>/dev/null || true
wait "$SRV_PID" 2>/dev/null || true
trap - EXIT

echo "=== ALL DONE ==="
