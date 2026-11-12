#!/bin/bash

# Batch Suite for Quantum Noise Simulations.
# Primary orchestration script defining the experimental test matrix.
# Modify the configuration arrays below to execute different evaluation scenarios
# (e.g., uniform noise scaling, thermal relaxation sweeps, or latency studies).
# Automatically applies truncated bond dimension (chi=64) to heavily entangled GHZ states (ghz_steane, 
# ghz_shor) while simulating teleportation and repetition circuits with exact MPS (no truncation).

# Example usage:
#   ./batch_suite.sh

# Trap keyboard interrupt to cleanly terminate the entire suite
trap "echo -e '\nExecution aborted by user.'; exit 1" SIGINT SIGTERM


# --- Configuration (User-Defined Experiment Matrix) ---
# Define target provider environments
TARGET_PREFIXES=(
    "ibm_boston"
    "ionq_forte_enterprise_1"
    "iqm_emerald"
)

# Define circuits to simulate
CIRCUIT_NAMES=(
    "teleportation"
    "teleportation_repetition_bit"
    "teleportation_repetition_phase"
    "teleportation_shor"
    "teleportation_steane"
    # "ghz"
    # "ghz_repetition_bit"
    # "ghz_repetition_phase"
    # "ghz_shor"
    # "ghz_steane"
)

# Define identical 1Q, 2Q, and readout error scaling factors (0.0 to 1.0)
NOISE_FACTORS=(
    "0.0" "0.1" "0.2" "0.3" "0.4" 
    "0.5" "0.6" "0.7" "0.8" "0.9" "1.0"
)

# Fixed parameters for this suite: thermal relaxation and latency disabled to isolate gate/readout noise
# GATE_1Q_FACTOR="0.0"
# GATE_2Q_FACTOR="0.0"
# READOUT_FACTOR="0.0"
THERMAL_FACTOR="0.0"
FEEDBACK_LATENCY="0.0"

# Optional environment overrides (uncomment as needed)
# export SHOTS_OVERRIDE="2048"     # Override total shots
# export JOBS_OVERRIDE="8"         # Override CPU worker count (e.g. 8 jobs x 16 threads)
# export THREADS_OVERRIDE="16"     # Override threads per worker


# --- Suite Execution ---
TOTAL_EXPERIMENTS=$(( ${#TARGET_PREFIXES[@]} * ${#CIRCUIT_NAMES[@]} * ${#NOISE_FACTORS[@]} ))
CURRENT_EXPERIMENT=1

echo -e "\nStarting quantum simulation batch suite ($TOTAL_EXPERIMENTS total runs)..."
echo

for TARGET_PREFIX in "${TARGET_PREFIXES[@]}"
do
    PROVIDER_FOLDER="${TARGET_PREFIX%%_*}"
    DIRECTORY="data/experiments/$PROVIDER_FOLDER"

    for CIRCUIT_NAME in "${CIRCUIT_NAMES[@]}"
    do
        # Dynamic max bond dimension policy:
        MAX_BOND_DIMENSION=""
        # if [[ "$CIRCUIT_NAME" =~ ghz_steane|ghz_shor ]]; then
            # MAX_BOND_DIMENSION="64"
        # fi

        for NOISE_FACTOR in "${NOISE_FACTORS[@]}"
        do
            # Construct a descriptive output filename base
            # Example: ibm_boston_teleportation_steane_1q_0.5_2q_0.5_ro_0.5_thm_0.0_lat_0.0
            OUTPUT_NAME="${TARGET_PREFIX}_${CIRCUIT_NAME}"
            OUTPUT_NAME+="_1q_${NOISE_FACTOR}_2q_${NOISE_FACTOR}_ro_${NOISE_FACTOR}"
            OUTPUT_NAME+="_thm_${THERMAL_FACTOR}_lat_${FEEDBACK_LATENCY}"
            
            # Skip simulation if the final merged result already exists
            if [ -f "$DIRECTORY/${OUTPUT_NAME}.json" ]; then
                echo "[$CURRENT_EXPERIMENT / $TOTAL_EXPERIMENTS] Skipping (already exists): ${OUTPUT_NAME}.json"
                CURRENT_EXPERIMENT=$((CURRENT_EXPERIMENT + 1))
                continue
            fi

            echo "=========================================================="
            echo "[$CURRENT_EXPERIMENT / $TOTAL_EXPERIMENTS] Executing: $OUTPUT_NAME"
            echo "=========================================================="
            
            # Execute the experiment runner script
            # Positional arguments: 
            # 1: target_prefix
            # 2: circuit_name
            # 3: output_name
            # 4: gate_1q_factor
            # 5: gate_2q_factor
            # 6: readout_factor
            # 7: thermal_factor
            # 8: feedback_latency
            BOND_DIM_OVERRIDE="$MAX_BOND_DIMENSION" ./run_experiment.sh \
                "$TARGET_PREFIX" \
                "$CIRCUIT_NAME" \
                "$OUTPUT_NAME" \
                "$NOISE_FACTOR" \
                "$NOISE_FACTOR" \
                "$NOISE_FACTOR" \
                "$THERMAL_FACTOR" \
                "$FEEDBACK_LATENCY"
                
            CURRENT_EXPERIMENT=$((CURRENT_EXPERIMENT + 1))
        done
    done
done

echo "Batch suite complete."
