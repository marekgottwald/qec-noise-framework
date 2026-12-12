#!/bin/bash

# Experiment Runner for Quantum Noise Simulations.
# Manages multi-process parallel execution of main.py and aggregates results
# into a shot-partitioned output directory.

# Example usage:
#   # Run with MPS (exact, no bond truncation):
#   ./run_experiment.sh ibm_boston teleportation_shor ibm_teleport_shor_example 1.0 1.0 1.0 1.0 160e-9
#
#   # Run with MPS and truncated bond dimension (e.g. for GHZ states):
#   BOND_DIM_OVERRIDE=64 ./run_experiment.sh ibm_boston ghz_shor ibm_ghz_shor_example 1.0 1.0 1.0 1.0 160e-9


# --- Command-Line Arguments ---
# Identity (mandatory)
TARGET_PREFIX=${1:?Error: Target prefix missing (e.g., ibm_boston)}
CIRCUIT_NAME=${2:?Error: Circuit name missing (e.g., ghz_shor)}
OUTPUT_NAME=${3:?Error: Output filename missing (e.g., ibm_ghz_example)}

# Noise parameters
GATE_1Q_FACTOR=${4:-1.0}
GATE_2Q_FACTOR=${5:-1.0}
READOUT_FACTOR=${6:-1.0}
THERMAL_FACTOR=${7:-1.0}
FEEDBACK_LATENCY=${8:-0.0}


# --- HPC Configuration Setup (Execution Parameters) ---
# Optional runtime overrides: BOND_DIM_OVERRIDE=64 SHOTS_OVERRIDE=5008 JOBS_OVERRIDE=8 THREADS_OVERRIDE=16 ./run_experiment.sh ...
# Default HPC strategy: 16 parallel jobs x 8 threads = 128 cores
MAX_BOND_DIMENSION=${BOND_DIM_OVERRIDE:-}
TOTAL_SHOTS=${SHOTS_OVERRIDE:-1024}
PARALLEL_JOBS=${JOBS_OVERRIDE:-16}
THREADS_PER_JOB=${THREADS_OVERRIDE:-8}

BASE_SEED=42

SHOTS_PER_JOB=$(( TOTAL_SHOTS / PARALLEL_JOBS ))
REAL_TOTAL_SHOTS=$(( PARALLEL_JOBS * SHOTS_PER_JOB ))
TOTAL_THREADS=$(( PARALLEL_JOBS * THREADS_PER_JOB ))


# --- Cleanup & Setup ---
PROVIDER_FOLDER="${TARGET_PREFIX%%_*}"
DIRECTORY="data/experiments/shots_${REAL_TOTAL_SHOTS}/${PROVIDER_FOLDER}"
mkdir -p "$DIRECTORY"

# Unique batch tag to prevent collisions between concurrent experiment runs
BATCH_PREFIX="batch_${OUTPUT_NAME}_part_"

echo -e "\nChecking for residual batch files..."
echo
rm -f "$DIRECTORY/${BATCH_PREFIX}"*_results.json

# MPS Max Bond Dimension CLI parameter
BOND_FLAG=()
if [ -n "$MAX_BOND_DIMENSION" ]; then
    BOND_FLAG=(--max-bond-dimension "$MAX_BOND_DIMENSION")
fi

echo "=========================================================="
echo " Starting Parallel Quantum Simulation"
echo "=========================================================="
echo "Output path:       $DIRECTORY/$OUTPUT_NAME.json"
echo "Circuit name:      $CIRCUIT_NAME"
echo "Target prefix:     $TARGET_PREFIX"
echo "Noise factors:"
echo "  1Q gate:         $GATE_1Q_FACTOR"
echo "  2Q gate:         $GATE_2Q_FACTOR"
echo "  Readout:         $READOUT_FACTOR"
echo "  Thermal:         $THERMAL_FACTOR"
echo "Feedback latency:  $FEEDBACK_LATENCY s"
echo "HPC strategy:"
echo "  Method:          matrix_product_state"
echo "  Bond dimension:  ${MAX_BOND_DIMENSION:-None}"
echo "  Parallel jobs:   $PARALLEL_JOBS"
echo "  Shots per job:   $SHOTS_PER_JOB (Total: $REAL_TOTAL_SHOTS)"
echo "  Threads per job: $THREADS_PER_JOB (Total: $TOTAL_THREADS)"
echo "=========================================================="
echo


# --- Process Signal Handling ---
WORKER_PIDS=()
cleanup() {
    echo -e "\nAborting experiment runner: terminating worker processes..."
    for pid in "${WORKER_PIDS[@]}"; do
        kill -TERM "$pid" 2>/dev/null
    done
    wait 2>/dev/null
    rm -f "$DIRECTORY/${BATCH_PREFIX}"*_results.json
    exit 1
}
trap cleanup SIGINT SIGTERM


# --- Parallel Execution ---
echo "Dispatching $PARALLEL_JOBS parallel jobs with 'nice -n 15'..."

for (( i=1; i<=PARALLEL_JOBS; i++ ))
do
    JOB_SEED=$((BASE_SEED + i - 1))

    nice -n 15 python main.py \
        --target-prefix "$TARGET_PREFIX" \
        --circuit-name "$CIRCUIT_NAME" \
        --gate-1q-factor "$GATE_1Q_FACTOR" \
        --gate-2q-factor "$GATE_2Q_FACTOR" \
        --readout-factor "$READOUT_FACTOR" \
        --thermal-factor "$THERMAL_FACTOR" \
        --feedback-latency "$FEEDBACK_LATENCY" \
        "${BOND_FLAG[@]}" \
        --shots "$SHOTS_PER_JOB" \
        --threads "$THREADS_PER_JOB" \
        --seed "$JOB_SEED" \
        --output-dir "$DIRECTORY" \
        --name "${BATCH_PREFIX}$i" &
    WORKER_PIDS+=($!)
done

# Wait and verify all jobs succeeded
JOB_FAILED=0
for pid in "${WORKER_PIDS[@]}"; do
    wait "$pid" || JOB_FAILED=1
done

if [ $JOB_FAILED -ne 0 ]; then
    echo -e "\nError: One or more parallel compute jobs failed. Aborting merge." >&2
    exit 1
fi

echo "All parallel compute jobs completed successfully."
echo


# --- Results Merging ---
python merge_results.py \
    --target-prefix "$TARGET_PREFIX" \
    --batch-prefix "$BATCH_PREFIX" \
    --output-name "$OUTPUT_NAME" \
    --output-dir "$DIRECTORY"

# Clean up intermediate batch files after successful merge
echo
echo "Cleaning up intermediate batch files..."
rm -f "$DIRECTORY/${BATCH_PREFIX}"*_results.json

echo "Experiment complete."
echo
