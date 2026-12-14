#!/bin/bash

# Batch Suite for Quantum Noise Simulations.
# Primary orchestration script defining the experimental test matrix.
# Modify the configuration arrays below to execute different evaluation scenarios
# sequentially (e.g., isolated noise sweeps, combined scaling, or latency studies).

# Example usage:
#   ./batch_suite.sh

# Trap keyboard interrupt to cleanly terminate the entire suite
trap "echo -e '\nExecution aborted by user.'; exit 1" SIGINT SIGTERM


# --- Configuration (User-Defined Experiment Matrix) ---
# Active sweep scenarios executed sequentially:
#   '1q', '2q', 'ro', 'thm', "thm_fixed_lat_10e-6", '1q_2q', '1q_2q_ro', '1q_2q_ro_thm',
#   '1q_2q_ro_thm_fixed_lat_10e-6', 'ro_fixed_1q_2q_0.5', '2q_fixed_1q_ro_0.5'
SWEEP_PARAMS=(
    "1q_2q_ro"
    "2q"
    "ro"
    "1q"
    "1q_2q"
    "ro_fixed_1q_2q_0.5"
    "2q_fixed_1q_ro_0.5"
    "thm"
    "thm_fixed_lat_10e-6"
    "1q_2q_ro_thm"
    "1q_2q_ro_thm_fixed_lat_10e-6"
)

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
    "teleportation"
    "ghz_repetition_bit"
    "teleportation_repetition_bit"
    "ghz_repetition_phase"
    "teleportation_repetition_phase"
    "ghz_shor"
    "teleportation_shor"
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
NOISE_FACTORS=("0.0" "0.1" "0.2" "0.3" "0.4" "0.5" "0.6" "0.7" "0.8" "0.9" "1.0")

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


# --- Resolve Effective Shot Count for Output Directory Matching ---
EFFECTIVE_SHOTS=${SHOTS_OVERRIDE:-1024}
EFFECTIVE_JOBS=${JOBS_OVERRIDE:-16}
REAL_TOTAL_SHOTS=$(( EFFECTIVE_JOBS * (EFFECTIVE_SHOTS / EFFECTIVE_JOBS) ))


# --- Suite Execution ---
TOTAL_EXPERIMENTS=$(( ${#SWEEP_PARAMS[@]} * ${#TARGET_PREFIXES[@]} * ${#CIRCUIT_NAMES[@]} * ${#NOISE_FACTORS[@]} ))
CURRENT_EXPERIMENT=1

echo -e "\nStarting quantum simulation batch suite ($TOTAL_EXPERIMENTS total runs across ${#SWEEP_PARAMS[@]} scenarios, $REAL_TOTAL_SHOTS shots/run)..."
echo

for SWEEP_PARAM in "${SWEEP_PARAMS[@]}"
do
    echo "##########################################################"
    echo "# Active Sweep Scenario: $SWEEP_PARAM"
    echo "##########################################################"
    echo

    for TARGET_PREFIX in "${TARGET_PREFIXES[@]}"
    do
        PROVIDER_FOLDER="${TARGET_PREFIX%%_*}"
        DIRECTORY="data/experiments/shots_${REAL_TOTAL_SHOTS}/${PROVIDER_FOLDER}"

        for CIRCUIT_NAME in "${CIRCUIT_NAMES[@]}"
        do
            for NOISE_FACTOR in "${NOISE_FACTORS[@]}"
            do
                # Resolve active noise factors and latency for the selected sweep scenario
                CURRENT_1Q_FACTOR="$GATE_1Q_FACTOR"
                CURRENT_2Q_FACTOR="$GATE_2Q_FACTOR"
                CURRENT_READOUT_FACTOR="$READOUT_FACTOR"
                CURRENT_THERMAL_FACTOR="$THERMAL_FACTOR"
                CURRENT_LATENCY="$FEEDBACK_LATENCY"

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
                    "thm_fixed_lat_10e-6")
                        CURRENT_THERMAL_FACTOR="$NOISE_FACTOR"
                        CURRENT_LATENCY="10e-6"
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
                    "1q_2q_ro_thm_fixed_lat_10e-6")
                        CURRENT_1Q_FACTOR="$NOISE_FACTOR"
                        CURRENT_2Q_FACTOR="$NOISE_FACTOR"
                        CURRENT_READOUT_FACTOR="$NOISE_FACTOR"
                        CURRENT_THERMAL_FACTOR="$NOISE_FACTOR"
                        CURRENT_LATENCY="10e-6"
                        ;;
                    "ro_fixed_1q_2q_0.5")
                        CURRENT_1Q_FACTOR="0.5"
                        CURRENT_2Q_FACTOR="0.5"
                        CURRENT_READOUT_FACTOR="$NOISE_FACTOR"
                        ;;
                    "2q_fixed_1q_ro_0.5")
                        CURRENT_1Q_FACTOR="0.5"
                        CURRENT_2Q_FACTOR="$NOISE_FACTOR"
                        CURRENT_READOUT_FACTOR="0.5"
                        ;;
                    *)
                        echo "Error: Unsupported SWEEP_PARAM '$SWEEP_PARAM'." >&2
                        exit 1
                        ;;
                esac

                # Dynamic max bond dimension policy: cap at 64 only for 29-qubit ghz_shor under thermal noise
                EFFECTIVE_BOND_DIMENSION="$MAX_BOND_DIMENSION"
                if [ -z "$EFFECTIVE_BOND_DIMENSION" ] && [ "$CIRCUIT_NAME" = "ghz_shor" ] && [ "$CURRENT_THERMAL_FACTOR" != "0.0" ]; then
                    EFFECTIVE_BOND_DIMENSION="64"
                fi

                # Construct a descriptive output filename base
                # Example: ibm_boston_ghz_shor_1q_0.5_2q_0.5_ro_0.5_thm_0.0_lat_0.0
                OUTPUT_NAME="${TARGET_PREFIX}_${CIRCUIT_NAME}"
                OUTPUT_NAME+="_1q_${CURRENT_1Q_FACTOR}_2q_${CURRENT_2Q_FACTOR}_ro_${CURRENT_READOUT_FACTOR}"
                OUTPUT_NAME+="_thm_${CURRENT_THERMAL_FACTOR}_lat_${CURRENT_LATENCY}"
                
                # Skip simulation if the final merged result already exists
                if [ -f "$DIRECTORY/${OUTPUT_NAME}.json" ]; then
                    echo "[$CURRENT_EXPERIMENT / $TOTAL_EXPERIMENTS] Skipping (already exists): ${OUTPUT_NAME}.json"
                    echo
                    CURRENT_EXPERIMENT=$((CURRENT_EXPERIMENT + 1))
                    continue
                fi

                echo "=========================================================="
                echo "[$CURRENT_EXPERIMENT / $TOTAL_EXPERIMENTS] Executing ($SWEEP_PARAM): $OUTPUT_NAME"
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
                BOND_DIM_OVERRIDE="$EFFECTIVE_BOND_DIMENSION" ./run_experiment.sh \
                    "$TARGET_PREFIX" \
                    "$CIRCUIT_NAME" \
                    "$OUTPUT_NAME" \
                    "$CURRENT_1Q_FACTOR" \
                    "$CURRENT_2Q_FACTOR" \
                    "$CURRENT_READOUT_FACTOR" \
                    "$CURRENT_THERMAL_FACTOR" \
                    "$CURRENT_LATENCY"
                    
                CURRENT_EXPERIMENT=$((CURRENT_EXPERIMENT + 1))
            done
        done
    done
done

echo "Batch suite complete."
