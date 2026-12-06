#!/bin/bash

# Batch Suite for Quantum Noise Simulations.
# Primary orchestration script defining the experimental test matrix.
# Modify the configuration arrays below to execute different evaluation scenarios
# (e.g., uniform noise scaling, thermal relaxation sweeps, or latency studies).

# Example usage:
#   ./batch_suite.sh

# Trap keyboard interrupt to cleanly terminate the entire suite
trap "echo -e '\nExecution aborted by user.'; exit 1" SIGINT SIGTERM


# --- Configuration (User-Defined Experiment Matrix) ---
# Active sweep scenario ('1q', '2q', 'ro', 'thm', '1q_2q', '1q_2q_ro', '1q_2q_ro_thm')
SWEEP_PARAM="1q_2q_ro"

# Target provider environments
TARGET_PREFIXES=(
    "ibm_boston"
    "ionq_forte_enterprise_1"
    "iqm_emerald"
    # "ibm_boston_primitives"
    # "ionq_forte_enterprise_1_primitives"
    # "iqm_emerald_primitives"
    # "ibm_boston_3xcnot"
    # "ionq_forte_enterprise_1_3xcnot"
    # "iqm_emerald_3xcnot"
)

# Circuits to simulate
CIRCUIT_NAMES=(
    "ghz"
    "ghz_repetition_bit"
    "ghz_repetition_phase"
    "ghz_shor"
    "ghz_steane"
    # "teleportation"
    # "teleportation_repetition_bit"
    # "teleportation_repetition_phase"
    # "teleportation_shor"
    # "teleportation_steane"
    # "primitive_id"
    # "primitive_id_repetition_bit"
    # "primitive_id_shor"
    # "primitive_not"
    # "primitive_not_repetition_bit"
    # "primitive_not_shor"
    # "primitive_cnot"
    # "primitive_cnot_repetition_bit"
    # "primitive_cnot_shor"
    # "primitive_cnot_3x_uncorrected"
)

# Scaling factors
NOISE_FACTORS=(
    "0.0" "0.1" "0.2" "0.3" "0.4" 
    "0.5" "0.6" "0.7" "0.8" "0.9" "1.0"
)

# Fixed baseline parameters (used when not overridden by SWEEP_PARAM)
GATE_1Q_FACTOR="0.0"
GATE_2Q_FACTOR="0.0"
READOUT_FACTOR="0.0"
THERMAL_FACTOR="0.0"
FEEDBACK_LATENCY="0.0"
MAX_BOND_DIMENSION=""

# Optional environment overrides
# export SHOTS_OVERRIDE="5008"     # Override total shots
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

        for NOISE_FACTOR in "${NOISE_FACTORS[@]}"
        do
            # Resolve active noise factors for the selected sweep scenario
            CURRENT_1Q_FACTOR="$GATE_1Q_FACTOR"
            CURRENT_2Q_FACTOR="$GATE_2Q_FACTOR"
            CURRENT_READOUT_FACTOR="$READOUT_FACTOR"
            CURRENT_THERMAL_FACTOR="$THERMAL_FACTOR"

            case "$SWEEP_PARAM" in
                "1q")
                    CURRENT_1Q_FACTOR="$NOISE_FACTOR"
                    ;;
                "2q")
                    CURRENT_2Q_FACTOR="$NOISE_FACTOR"
                    ;;
                "ro")
                    CURRENT_READOUT_FACTOR="$NOISE_FACTOR"
                    ;;
                "thm")
                    CURRENT_THERMAL_FACTOR="$NOISE_FACTOR"
                    ;;
                "1q_2q")
                    CURRENT_1Q_FACTOR="$NOISE_FACTOR"
                    CURRENT_2Q_FACTOR="$NOISE_FACTOR"
                    ;;
                "1q_2q_ro")
                    CURRENT_1Q_FACTOR="$NOISE_FACTOR"
                    CURRENT_2Q_FACTOR="$NOISE_FACTOR"
                    CURRENT_READOUT_FACTOR="$NOISE_FACTOR"
                    ;;
                "1q_2q_ro_thm")
                    CURRENT_1Q_FACTOR="$NOISE_FACTOR"
                    CURRENT_2Q_FACTOR="$NOISE_FACTOR"
                    CURRENT_READOUT_FACTOR="$NOISE_FACTOR"
                    CURRENT_THERMAL_FACTOR="$NOISE_FACTOR"
                    ;;
                *)
                    echo "Error: Unsupported SWEEP_PARAM '$SWEEP_PARAM'." >&2
                    exit 1
                    ;;
            esac

            # Construct a descriptive output filename base
            # Example: ibm_boston_ghz_steane_1q_0.5_2q_0.5_ro_0.5_thm_0.0_lat_0.0
            OUTPUT_NAME="${TARGET_PREFIX}_${CIRCUIT_NAME}"
            OUTPUT_NAME+="_1q_${CURRENT_1Q_FACTOR}_2q_${CURRENT_2Q_FACTOR}_ro_${CURRENT_READOUT_FACTOR}"
            OUTPUT_NAME+="_thm_${CURRENT_THERMAL_FACTOR}_lat_${FEEDBACK_LATENCY}"
            
            # Skip simulation if the final merged result already exists
            if [ -f "$DIRECTORY/${OUTPUT_NAME}.json" ]; then
                echo "[$CURRENT_EXPERIMENT / $TOTAL_EXPERIMENTS] Skipping (already exists): ${OUTPUT_NAME}.json"
                echo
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
                "$CURRENT_1Q_FACTOR" \
                "$CURRENT_2Q_FACTOR" \
                "$CURRENT_READOUT_FACTOR" \
                "$CURRENT_THERMAL_FACTOR" \
                "$FEEDBACK_LATENCY"
                
            CURRENT_EXPERIMENT=$((CURRENT_EXPERIMENT + 1))
        done
    done
done

echo "Batch suite complete."
