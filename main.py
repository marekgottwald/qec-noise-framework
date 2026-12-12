"""
Command-Line Interface for Quantum Noise Simulations.

This script serves as the primary entry point for executing batch simulations
of baseline and quantum error correction (QEC) circuits. It bridges the extracted
hardware data (transpiled circuits and JSON properties) with the AerSimulator,
utilizing CPU-based Matrix Product State (MPS) execution optimized for multi-core
HPC environments.

Example usage:
    # Run with MPS (exact, no bond truncation):
    python main.py \
        --target-prefix ibm_boston \
        --circuit-name teleportation_shor \
        --gate-1q-factor 1.0 \
        --gate-2q-factor 1.0 \
        --readout-factor 1.0 \
        --thermal-factor 1.0 \
        --feedback-latency 160e-9 \
        --shots 1024 \
        --threads 32 \
        --name ibm_teleportation_shor_example

    # Run with MPS and truncated bond dimension (e.g. for GHZ states):
    python main.py \
        --target-prefix ibm_boston \
        --circuit-name ghz_shor \
        --gate-1q-factor 1.0 \
        --gate-2q-factor 1.0 \
        --readout-factor 1.0 \
        --thermal-factor 1.0 \
        --feedback-latency 160e-9 \
        --max-bond-dimension 64 \
        --shots 1024 \
        --threads 32 \
        --name ibm_ghz_shor_example
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import time

from qiskit_aer import AerSimulator

# Import custom modules
from src import circuit_processing as cp
from src.noise_modeling import NoiseExperiment


# --- Fidelity Evaluation ---
def _compute_shor_parities(bitstring: str) -> tuple[int, int, int]:
    """
    Computes the modulo-2 parities of the three 3-qubit blocks in a 9-qubit
    Shor code readout bitstring.

    Args:
        bitstring (str): Raw measurement bitstring from Qiskit counts.

    Returns:
        tuple[int, int, int]: Parities (0 = even, 1 = odd) for each 3-qubit block.
    """
    b = bitstring.split()[0]
    return (b[0:3].count('1') % 2, b[3:6].count('1') % 2, b[6:9].count('1') % 2)


def compute_fidelities(counts: dict[str, int], circuit_name: str) -> tuple[float | None, float | None]:
    """
    Calculates strict state fidelity and classical majority-vote logical fidelity
    from raw Qiskit measurement counts (little-endian readout_logical order).

    Args:
        counts (dict[str, int]): Aggregated measurement counts dictionary.
        circuit_name (str): Name of the evaluated benchmark circuit.

    Returns:
        tuple[float | None, float | None]: (fidelity, fidelity_majority), where
            fidelity_majority is None for unprotected baselines and teleportation.
    """
    total_shots = sum(counts.values())
    if total_shots == 0:
        return None, None

    name = circuit_name.lower()

    if 'ghz' in name:
        if 'shor' in name:
            # 27-bit transversal X-basis readout: three 9-qubit Shor blocks
            strict_shots = 0
            majority_shots = 0
            for s, c in counts.items():
                b = s.split()[0]
                block_parities = [_compute_shor_parities(b[i:i + 9]) for i in (0, 9, 18)]
                if all(p == (0, 0, 0) for p in block_parities) or all(p == (1, 1, 1) for p in block_parities):
                    strict_shots += c
                # Decode each 9-qubit block to 1 logical bit via majority vote over its 3 sub-block parities
                logical_bits = [1 if sum(p) >= 2 else 0 for p in block_parities]
                if logical_bits in ([0, 0, 0], [1, 1, 1]):
                    majority_shots += c
            return strict_shots / total_shots, majority_shots / total_shots

        if 'repetition' in name:
            # 9-bit readout: three 3-qubit repetition blocks
            strict_shots = 0
            majority_shots = 0
            for s, c in counts.items():
                b = s.split()[0]
                if b in ('000000000', '111111111'):
                    strict_shots += c
                logical_bits = [1 if b[i:i + 3].count('1') >= 2 else 0 for i in (0, 3, 6)]
                if logical_bits in ([0, 0, 0], [1, 1, 1]):
                    majority_shots += c
            return strict_shots / total_shots, majority_shots / total_shots

        # Unprotected baseline ghz (3-bit readout)
        success_shots = sum(c for s, c in counts.items() if s.split()[0] in ('000', '111'))
        return success_shots / total_shots, None

    if 'teleportation' in name:
        success_shots = sum(c for s, c in counts.items() if s.split()[0] == '0')
        return success_shots / total_shots, None

    if 'primitive_id' in name:
        if 'repetition_bit' in name:
            strict_shots = sum(c for s, c in counts.items() if s.split()[0] == '000')
            majority_shots = sum(c for s, c in counts.items() if s.split()[0].count('0') >= 2)
            return strict_shots / total_shots, majority_shots / total_shots
        if 'shor' in name:
            strict_shots = sum(c for s, c in counts.items() if _compute_shor_parities(s) == (0, 0, 0))
            majority_shots = sum(c for s, c in counts.items() if sum(_compute_shor_parities(s)) <= 1)
            return strict_shots / total_shots, majority_shots / total_shots
        # Unprotected baseline primitive_id (1-bit readout)
        strict_shots = sum(c for s, c in counts.items() if s.split()[0] == '0')
        return strict_shots / total_shots, None

    if 'primitive_not' in name or 'primitive_cnot' in name:
        if 'repetition_bit' in name or '3x_uncorrected' in name:
            strict_shots = sum(c for s, c in counts.items() if s.split()[0] == '111')
            majority_shots = sum(c for s, c in counts.items() if s.split()[0].count('1') >= 2)
            return strict_shots / total_shots, majority_shots / total_shots
        if 'shor' in name:
            strict_shots = sum(c for s, c in counts.items() if _compute_shor_parities(s) == (1, 1, 1))
            majority_shots = sum(c for s, c in counts.items() if sum(_compute_shor_parities(s)) >= 2)
            return strict_shots / total_shots, majority_shots / total_shots
        # Unprotected baseline primitive_not / primitive_cnot (1-bit readout)
        strict_shots = sum(c for s, c in counts.items() if s.split()[0] == '1')
        return strict_shots / total_shots, None

    return None, None


# --- Starting Simulation ---
def run_simulation(
    # Identity
    target_prefix: str,
    circuit_name: str,
    # Noise parameters (mandatory experiment configuration)
    gate_1q_factor: float,
    gate_2q_factor: float,
    readout_factor: float,
    thermal_factor: float,
    feedback_latency: float,
    # Execution parameters
    max_bond_dimension: int | None = None,
    shots: int = 1024,
    threads: int = 32,
    seed: int = 42,
    # Output configuration
    output_dir: str | None = None,
    name: str | None = None
) -> None:
    """
    Initializes and executes a noise simulation for a specific hardware target.

    This function loads the transpiled circuit and calibration data, applies
    feedback latency and scheduling, constructs a scalable noise model, and
    runs the simulation via Qiskit Aer MPS.

    Args:
        target_prefix (str): The root name of the data files.
                             The provider folder is extracted from the text before the first underscore.
        circuit_name (str): Name of the target circuit.
        gate_1q_factor (float): Scaling factor for 1-qubit gate depolarization errors.
        gate_2q_factor (float): Scaling factor for 2-qubit gate depolarization errors.
        readout_factor (float): Scaling factor for measurement assignment errors.
        thermal_factor (float): Scaling factor for thermal relaxation error rates (T1 and T2 damping).
        feedback_latency (float): Classical feedback latency applied before dynamic if_else
                                  instructions (in seconds).
        max_bond_dimension (int | None, optional): Maximum bond dimension for MPS. If None, SVD is exact.
        shots (int): Number of measurement shots to simulate. Defaults to 1024.
        threads (int): Number of OpenMP CPU threads for parallel execution. Defaults to 32.
        seed (int): Random seed for Haar state parameter generation. Defaults to 42.
        output_dir (str | None, optional): Target directory for output JSON files.
                                           If None, defaults to data/experiments/<provider>.
        name (str | None, optional): Custom name for the experiment instance.
                                     If None, it is derived automatically. Defaults to None.

    Returns:
        None: The function writes the results and metadata directly to disk.
    """
    # Construct data paths based on project structure
    provider_folder = target_prefix.split('_')[0]
    json_path = os.path.join('data', 'harvests', provider_folder, f'{target_prefix}_data.json')
    qpy_path = os.path.join('data', 'harvests', provider_folder, f'{target_prefix}_circuits.qpy')

    if not os.path.exists(json_path) or not os.path.exists(qpy_path):
        raise FileNotFoundError(f"Data files for '{target_prefix}' not found in '{json_path}' or '{qpy_path}'")

    # Initialize the experiment scenario
    experiment = NoiseExperiment.from_files(
        json_path=json_path,
        qpy_path=qpy_path,
        circuit_name=circuit_name,
        feedback_latency=feedback_latency,
        name=name
    )

    # Reset, inject feedback latency, and schedule the blueprint circuit (pad idle periods)
    experiment.reset()
    experiment.apply_delays()

    # Extract the scheduled blueprint for simulation
    circuit = experiment.circuit

    # Setup execution strategy (parameter binding and unitarization)
    if circuit.parameters:
        thetas, phis = cp.generate_haar_angles(n=shots, seed=seed)

        # We must bind parameters before unitarization so Numpy gets real floats
        experiment_circuits = []
        for i in range(shots):
            bound_circuit = circuit.assign_parameters({'theta': thetas[i], 'phi': phis[i], 'lam': 0.0})
            experiment_circuits.append(bound_circuit)

        if experiment.provider == 'ionq':
            # Unitarize every bound circuit in the list
            experiment_circuits = [cp.unitarize(c) for c in experiment_circuits]

        # When evaluating multiple parameter sets, each circuit is evaluated exactly once
        experiment_shots = 1
        is_parameterized = True

        # Parallelize across different circuits, not shots
        max_parallel_experiments = 0
        max_parallel_shots = 1

    else:
        if experiment.provider == 'ionq':
            experiment_circuits = cp.unitarize(circuit)
        else:
            experiment_circuits = circuit

        experiment_shots = shots
        is_parameterized = False

        # Parallelize across shots for the single circuit
        max_parallel_experiments = 1
        max_parallel_shots = 0

    # Apply thermal relaxation to idle periods (delays)
    relaxation_pass = experiment.build_relaxation_pass(thermal_factor)

    # Apply thermal relaxation errors to the scheduled circuit or list of circuits
    if relaxation_pass:
        if isinstance(experiment_circuits, list):
            experiment_circuits = [relaxation_pass(c) for c in experiment_circuits]
        else:
            experiment_circuits = relaxation_pass(experiment_circuits)

    # Construct the scalable noise model
    noise_model = experiment.build_noise_model(
        gate_1q_factor=gate_1q_factor,
        gate_2q_factor=gate_2q_factor,
        readout_factor=readout_factor,
        thermal_factor=thermal_factor
    )

    # Configure backend options
    backend_options = {
        'method': 'matrix_product_state',
        'max_parallel_threads': threads,
        'max_parallel_experiments': max_parallel_experiments,
        'max_parallel_shots': max_parallel_shots
    }

    if max_bond_dimension is not None:
        backend_options['matrix_product_state_max_bond_dimension'] = max_bond_dimension

    simulator = AerSimulator(noise_model=noise_model, **backend_options)

    # Execute the circuit simulation
    start_time = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    perf_start = time.perf_counter()  # Precise hardware-independent duration measurement

    job = simulator.run(experiment_circuits, shots=experiment_shots)
    result = job.result()

    execution_time = time.perf_counter() - perf_start  # Stop clock immediately after retrieval

    # Aggregate counts
    if is_parameterized:
        aggregated_counts = {}
        # Qiskit returns shots number of results (one for each circuit in the list)
        for i in range(shots):
            current_counts = result.get_counts(i)
            for state, count in current_counts.items():
                aggregated_counts[state] = aggregated_counts.get(state, 0) + count
        counts = aggregated_counts
    else:
        counts = result.get_counts()

    # Result post-processing
    # Sort counts by frequency descending, then by bitstring ascending
    sorted_counts = dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))

    # Calculate strict state fidelity and majority-vote logical fidelity
    fidelity, fidelity_majority = compute_fidelities(counts, circuit_name)

    # Save the results and metadata
    directory = output_dir if output_dir is not None else os.path.join('data', 'experiments', provider_folder)
    os.makedirs(directory, exist_ok=True)
    filepath = os.path.join(directory, f'{experiment.name}_results.json')
    end_time = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()

    output_data = {
        'metadata': {
            # Identity
            'circuit_name': circuit_name,
            # Time
            'start_time': start_time,
            'end_time': end_time,
            'execution_time': execution_time,
            # Hardware information
            'provider': experiment.provider,
            'backend_name': experiment.backend_name,
            'basis_gates': experiment.basis_gates,
            # Noise parameters
            'noise_factors': {
                'gate_1q': gate_1q_factor,
                'gate_2q': gate_2q_factor,
                'readout': readout_factor,
                'thermal': thermal_factor
            },
            'feedback_latency': feedback_latency,
            # Execution settings
            'method': 'matrix_product_state',
            'max_bond_dimension': max_bond_dimension,
            'shots': shots,
            'threads': threads,
            'seed': seed if is_parameterized else None,
        },
        # Results
        'counts': sorted_counts,
        'fidelity': fidelity,
        'fidelity_majority': fidelity_majority
    }

    with open(filepath, 'w') as f:
        json.dump(output_data, f, indent=4)


# --- Command-Line Interface ---
if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Run noisy quantum circuit simulations with QEC protocols via Qiskit Aer MPS.")

    # Identity (mandatory)
    parser.add_argument('--target-prefix', type=str, required=True, help="Root name of data files (e.g., ibm_boston)")
    parser.add_argument('--circuit-name', type=str, required=True, help="Circuit name (e.g., ghz_shor)")

    # Noise parameters
    parser.add_argument('--gate-1q-factor', type=float, default=1.0, help="1Q gate error scaling (default: 1.0)")
    parser.add_argument('--gate-2q-factor', type=float, default=1.0, help="2Q gate error scaling (default: 1.0)")
    parser.add_argument('--readout-factor', type=float, default=1.0, help="Readout error scaling (default: 1.0)")
    parser.add_argument('--thermal-factor', type=float, default=1.0, help="Thermal relaxation scaling (default: 1.0)")
    parser.add_argument('--feedback-latency', type=float, default=0.0, help="Feedback latency in seconds (default: 0.0)")

    # Execution parameters
    parser.add_argument('--max-bond-dimension', type=int, default=None, help="Max MPS bond dimension limit (default: None for exact)")
    parser.add_argument('--shots', type=int, default=1024, help="Number of measurement shots to simulate (default: 1024)")
    parser.add_argument('--threads', type=int, default=32, help="Number of OpenMP CPU threads for parallel execution (default: 32)")
    parser.add_argument('--seed', type=int, default=42, help="Random seed for Haar state generation (default: 42)")

    # Output configuration
    parser.add_argument('--output-dir', type=str, default=None, help="Target directory for output JSON files (defaults to data/experiments/<provider>)")
    parser.add_argument('--name', type=str, default=None, help="Custom experiment name (also used as filename)")

    args = parser.parse_args()

    run_simulation(
        target_prefix=args.target_prefix,
        circuit_name=args.circuit_name,
        gate_1q_factor=args.gate_1q_factor,
        gate_2q_factor=args.gate_2q_factor,
        readout_factor=args.readout_factor,
        thermal_factor=args.thermal_factor,
        feedback_latency=args.feedback_latency,
        max_bond_dimension=args.max_bond_dimension,
        shots=args.shots,
        threads=args.threads,
        seed=args.seed,
        output_dir=args.output_dir,
        name=args.name
    )