"""
Quantum Circuit Processing and Optimization Tools.

This module provides utilities for noise-adaptive transpilation, stochastic 
layout optimization, heuristic error estimation, and circuit diagram export. 
It also facilitates hardware-specific refinements for IonQ backends, including 
native gate reconstruction, unitary transformation, and circuit pruning.
"""

import os

from IPython.display import display
import matplotlib.pyplot as plt
import numpy as np
import numpy.typing as npt
import pandas as pd
from qiskit import QuantumCircuit
from qiskit.circuit import IfElseOp
from qiskit.providers import BackendV2
from qiskit.transpiler import generate_preset_pass_manager


# --- Internal Helpers ---
def _is_physical_instruction(instruction_name: str) -> bool:
    """
    Identifies if a Qiskit instruction is considered an active physical gate for our noise heuristic.
    
    This helper filters out virtual gates (like rz or id), compiler directives (like barriers), 
    and specific operations (like resets or delays) that are either error-free or handled 
    outside the standard gate error scoring.

    Args:
        instruction_name (str): The name of the Qiskit instruction (e.g., cx, measure).

    Returns:
        bool: True if the instruction is a physical operation, False if it is virtual.
    """
    return instruction_name not in {'id', 'rz', 'delay', 'reset', 'barrier'}


# --- Error Estimation Metrics (Heuristic) ---
def _estimate_additive_error(circuit: QuantumCircuit, backend: BackendV2) -> float:
    """
    Recursively calculates the cumulative error score of a circuit using backend calibration data.
    
    This function traverses the circuit and sums the error rates of all physical operations 
    (gates and measurements). For control flow (if_else), it conservatively sums the errors 
    from all available branches to provide a worst-case heuristic for the transpiler.

    Args:
        circuit (QuantumCircuit): The transpiled circuit (or sub-circuit) to analyze.
        backend (BackendV2): The backend instance providing the target with error properties.

    Returns:
        float: The total summed error probability (lower is better).
    """
    error_score = 0.0
    target = backend.target
    
    for instruction in circuit.data:
        instruction_name = instruction.name
        operation = instruction.operation
        
        if _is_physical_instruction(instruction_name):
            # Handle control flow: Recurse into sub-circuits
            if instruction_name == 'if_else':
                # Add error from the 'if' branch (conservative worst-case heuristic)
                error_score += _estimate_additive_error(operation.params[0], backend)
                # Add error from the 'else' branch (if it exists)
                if len(operation.params) > 1 and operation.params[1]:
                    error_score += _estimate_additive_error(operation.params[1], backend)
            
            # Handle standard physical operations (gates and measurements)
            else:
                # Retrieve physical qubit indices
                qubit_indices = tuple(circuit.find_bit(qubit).index for qubit in instruction.qubits)
                
                gate_error = target[instruction_name][qubit_indices].error
                    
                error_score += gate_error

    return error_score


def _estimate_multiplicative_error(circuit: QuantumCircuit, backend: BackendV2) -> float:
    """
    Recursively calculates the cumulative error score of a circuit using backend calibration data.
    
    This function traverses the circuit and multiplies the fidelities (1 - error) of all 
    physical operations. For control flow (if_else), it conservatively includes the errors 
    from all available branches to provide a worst-case heuristic for the transpiler.

    Args:
        circuit (QuantumCircuit): The transpiled circuit (or sub-circuit) to analyze.
        backend (BackendV2): The backend instance providing the target with error properties.

    Returns:
        float: The total multiplicative error (1.0 - total_fidelity), where lower is better.
    """
    fidelity_score = 1.0
    target = backend.target
    
    for instruction in circuit.data:
        instruction_name = instruction.name
        operation = instruction.operation
        
        if _is_physical_instruction(instruction_name):
            # Handle control flow: Recurse into sub-circuits
            if instruction_name == 'if_else':
                # Evaluate both branches (if they exist) to create a conservative worst-case error bound
                # This heavily penalizes mapping corrections to noisy qubits
                fidelity_score *= (1.0 - _estimate_multiplicative_error(operation.params[0], backend))
                if operation.params[1]:
                    fidelity_score *= (1.0 - _estimate_multiplicative_error(operation.params[1], backend))
            
            # Handle standard physical operations (gates and measurements)
            else:
                qubit_indices = tuple(circuit.find_bit(qubit).index for qubit in instruction.qubits)
                
                gate_error = target[instruction_name][qubit_indices].error
                    
                fidelity_score *= (1.0 - gate_error)

    # Return as an error metric so that lower is better logic still applies
    return 1.0 - fidelity_score


def calculate_metrics(transpiled_circuit: QuantumCircuit, 
                      original_circuit: QuantumCircuit, 
                      backend: BackendV2 = None, 
                      fidelities: dict = None) -> tuple[int, int, float, int, int]:
    """
    Calculates key physical metrics of a transpiled circuit across any hardware platform.
    Universal implementation that does not hardcode specific gate names.

    Args:
        transpiled_circuit (QuantumCircuit): The routed and optimized circuit.
        original_circuit (QuantumCircuit): The logical circuit (used for ancilla count).
        backend (BackendV2, optional): Target backend for standard error estimation (IBM/IQM).
        fidelities (dict, optional): Global mean fidelities for theoretical error calculation (IonQ).
                                     Format: {'1q': float, '2q': float, 'spam': float}.

    Returns:
        tuple[int, int, float, int, int]: 
            - 1Q gate count, 2Q gate count, Error Score, Depth, Ancillas used.
    """
    operations = transpiled_circuit.count_ops()
    total_operations = sum(operations.values())
    
    # Agnostic 2Q gate count (counts any gate acting on 2 qubits)
    num_2q_gates = 0
    for instruction in transpiled_circuit.data:
        if len(instruction.qubits) == 2 and _is_physical_instruction(instruction.name):
            num_2q_gates += 1
    
    # 1Q gate count (total - 2Q - measurements/barriers/resets/delays)
    non_1q_operations = (
        num_2q_gates 
        + operations.get('measure', 0) 
        + operations.get('barrier', 0) 
        + operations.get('reset', 0)
        + operations.get('delay', 0)
    )
    num_1q_gates = total_operations - non_1q_operations

    # Ancilla count
    active_indices = {
        transpiled_circuit.find_bit(qubit).index 
        for instruction in transpiled_circuit.data for qubit in instruction.qubits
    }
    num_ancillas = len(active_indices) - original_circuit.num_qubits

    # Depth
    depth = transpiled_circuit.depth()

    # Error score
    if fidelities:
        # IonQ Path: Theoretical score using global averages
        num_measures = operations.get('measure', 0)
        total_fidelity = (fidelities['1q'] ** num_1q_gates) * \
                         (fidelities['2q'] ** num_2q_gates) * \
                         (fidelities['spam'] ** num_measures)
        error_score = 1.0 - total_fidelity
    elif backend:
        # IBM/IQM Path: Specific heuristic based on backend targets
        error_score = _estimate_multiplicative_error(transpiled_circuit, backend)
    else:
        error_score = 0.0  # Fallback if neither is provided

    return num_1q_gates, num_2q_gates, error_score, depth, num_ancillas


# --- Noise-Adaptive Stochastic Transpilation ---
def transpile_best_of_n(
    circuit: QuantumCircuit, 
    backend: BackendV2, 
    n: int = 500, 
    optimization_level: int = 1,
    max_attempts_multiplier: int = 10
) -> tuple[QuantumCircuit, int]:
    """
    Transpiles a circuit multiple times using stochastic routing and selects the best result
    based on a hierarchy of physics-informed metrics. Enforces a strict 0-ancilla constraint.

    Selection Priority (applied only to 0-ancilla configurations):
    1. 2Q Gate Count: Minimize the dominant source of noise (cnot/ecr/cz).
    2. Total Error Score: Select the physical qubits with the best calibration data.
    3. Circuit Depth: Minimize execution time to reduce decoherence impact.

    Args:
        circuit (QuantumCircuit): The logical circuit to transpile.
        backend (BackendV2): The backend instance used for topology and noise properties.
        n (int): Number of valid (0-ancilla) stochastic attempts to evaluate. Defaults to 500.
        optimization_level (int): Qiskit transpilation level. Defaults to 1.
        max_attempts_multiplier (int): Safety limit to prevent infinite loops. Maximum total 
                                       transpilations = n * max_attempts_multiplier.

    Raises:
        RuntimeError: If n valid 0-ancilla circuits cannot be found within the maximum attempts.

    Returns:
        tuple[QuantumCircuit, int]:
            - QuantumCircuit: The optimal transpiled circuit.
            - int: The total iteration index (total_attempts) when the best circuit was found.
    """
    
    pass_manager = generate_preset_pass_manager(optimization_level=optimization_level, target=backend.target)
    
    best_circuit = None
    # Metrics tuple no longer needs ancillas, as it's guaranteed to be 0
    minimal_metrics = (float('inf'), float('inf'), float('inf'))
    best_found_at = 0
    
    valid_attempts = 0
    total_attempts = 0
    max_total_attempts = n * max_attempts_multiplier
    
    while valid_attempts < n and total_attempts < max_total_attempts:
        total_attempts += 1
        
        # Run transpilation
        candidate_circuit = pass_manager.run(circuit)

        # Extract all metrics universally using our helper function
        # We ignore 1Q gates with '_' as they are not part of the selection criteria
        _, num_2q_gates, error_score, depth, num_ancillas = calculate_metrics(
            transpiled_circuit=candidate_circuit, 
            original_circuit=circuit, 
            backend=backend
        )

        # Hard constraint: Check for ancillas immediately
        # If the circuit uses extra routing qubits, discard it and try again
        if num_ancillas > 0:
            continue
            
        # We found a valid 0-ancilla circuit
        valid_attempts += 1
        
        # Construct the metrics tuple for selection logic
        metrics = (num_2q_gates, error_score, depth)
        
        # Selection logic
        if best_circuit is None or metrics < minimal_metrics:
            best_circuit = candidate_circuit
            minimal_metrics = metrics
            best_found_at = total_attempts # Track how much work the router actually did

    # Safety check: Did we find at least one valid circuit?
    if best_circuit is None:
        raise RuntimeError(
            f"Failed to find any 0-ancilla layouts after {max_total_attempts} attempts. "
            f"The backend topology might not support this logical circuit without routing ancillas."
        )

    best_circuit.name = circuit.name

    return best_circuit, best_found_at


# --- Circuit Pruning & Layout Extraction ---
def extract_layout_and_prune(circuit: QuantumCircuit) -> tuple[dict[int, int], QuantumCircuit]:
    """
    Removes idle qubits based on actual instruction usage, extracts the final layout,
    and standardizes the circuit to use a single 'q' QuantumRegister.
    
    This formatting is crucial after transpilation to shrink the circuit back to 
    a human-readable size, preserve the mapping to physical indices, and ensure 
    compatibility with Qiskit's scheduler (which strictly requires physical 
    circuits to be flattened into a single 'q' register).

    Args:
        circuit (QuantumCircuit): The input (typically transpiled) circuit to process.
        
    Returns:
        tuple[dict[int, int], QuantumCircuit]: 
            1. Layout (dict): {new virtual index: original physical index}.
            2. Pruned Circuit: The standardized circuit with contiguous virtual qubit indices.
    """
    # Identify indices of active physical qubits
    active_qubit_indices = {
        circuit.find_bit(qubit).index 
        for instruction in circuit.data 
        for qubit in instruction.qubits
    }
    sorted_qubit_indices = sorted(active_qubit_indices)

    # Create the layout mapping
    layout = dict(enumerate(sorted_qubit_indices))

    # Construct the standardized pruned circuit
    # Passing an int automatically creates a single QuantumRegister named 'q'
    pruned_circuit = QuantumCircuit(len(sorted_qubit_indices))
    
    # Exact copy of classical registers
    # This preserves QEC syndrome logic and dynamic circuit conditions
    for creg in circuit.cregs:
        pruned_circuit.add_register(creg)

    pruned_circuit.name = circuit.name
    pruned_circuit.global_phase = circuit.global_phase

    # Inverse map for fast lookup: {original physical: new virtual}
    inverse_layout = {p: v for v, p in layout.items()}

    # Reconstruct instructions
    for instruction in circuit.data:
        # Remap only the physical qubits to the new compressed virtual indices
        new_qubits = [
            inverse_layout[circuit.find_bit(q).index] for q in instruction.qubits
        ]
        
        # Do not remap classical bits, pass the exact original objects
        pruned_circuit.append(instruction.operation, new_qubits, instruction.clbits)

    return layout, pruned_circuit


# --- IonQ Native Gate Definitions ---
def _gpi_matrix(phi: float) -> npt.NDArray[np.complex128]:
    """
    Calculates the unitary matrix for the IonQ native gpi gate.
    
    Source: IonQ native gates documentation.
    
    Formula:
        gpi(phi) = [[0, exp(-i*2*pi*phi)], 
                    [exp(i*2*pi*phi), 0]]
                    
    Args:
        phi (float): Phase parameter in turns.

    Returns:
        npt.NDArray[np.complex128]: A 2x2 complex numpy array.
    """
    
    # Calculate argument
    # Convert turns to the complex exponent argument (2 * pi * i * phi)
    argument = 2 * np.pi * 1j * phi
    
    # Construct the matrix
    # Build the off-diagonal matrix
    matrix = np.array([
        [0, np.exp(-argument)], 
        [np.exp(argument), 0]
    ], dtype=complex)

    return matrix


def _gpi2_matrix(phi: float) -> npt.NDArray[np.complex128]:
    """
    Calculates the unitary matrix for the IonQ native gpi2 gate.
    This corresponds to a pi/2 rotation (single-qubit Clifford gate).
    
    Source: IonQ native gates documentation.
    
    Formula:
        gpi2(phi) = 1/sqrt(2) * [[1, -i*exp(-i*2*pi*phi)], 
                                 [-i*exp(i*2*pi*phi), 1]]
                                 
    Args:
        phi (float): Phase parameter in turns.

    Returns:
        npt.NDArray[np.complex128]: A 2x2 complex numpy array.
    """
    
    # Define scaling factor
    # gpi2 involves a scaling factor of 1/sqrt(2)
    factor = 1 / np.sqrt(2)

    # Calculate argument
    argument = 2 * np.pi * 1j * phi
    
    # Construct the matrix
    # Combine the factor with the matrix structure
    matrix = factor * np.array([
        [1, -1j * np.exp(-argument)], 
        [-1j * np.exp(argument), 1]
    ], dtype=complex)

    return matrix


def _ms_matrix(phi0: float, phi1: float, theta: float) -> npt.NDArray[np.complex128]:
    """
    Calculates the unitary matrix for the IonQ native Mølmer-Sørensen (MS) gate.
    Handles both fully entangling (theta=0.25) and partially entangling gates.

    Source: IonQ native gates documentation.
    
    Formula:
        MS(phi0, phi1, theta) = 
        [[cos(pi*theta), 0, 0, -i*sin(pi*theta)*exp(-i*2*pi*(phi0+phi1))],
         [0, cos(pi*theta), -i*sin(pi*theta)*exp(-i*2*pi*(phi0-phi1)), 0],
         [0, -i*sin(pi*theta)*exp(i*2*pi*(phi0-phi1)), cos(pi*theta), 0],
         [-i*sin(pi*theta)*exp(i*2*pi*(phi0+phi1)), 0, 0, cos(pi*theta)]]
    
    Args:
        phi0 (float): Phase for qubit 0 in turns.
        phi1 (float): Phase for qubit 1 in turns.
        theta (float): Rotation angle in turns (0.25 corresponds to maximal entanglement).

    Returns:
        npt.NDArray[np.complex128]: A 4x4 complex numpy array.
    """

    # Pre-calculate arguments
    # Convert inputs from turns to appropriate radians/complex exponents
    argument_theta = np.pi * theta
    argument_sum = 2 * np.pi * 1j * (phi0 + phi1)
    argument_difference = 2 * np.pi * 1j * (phi0 - phi1)

    # Calculate diagonal terms
    # The main diagonal consists of cos(pi * theta)
    diagonal = np.full(4, np.cos(argument_theta), dtype=complex)

    # Calculate anti-diagonal terms
    # Structure: -i * sin(pi * theta) * phases
    factor = -1j * np.sin(argument_theta)
    
    phases = np.array([
        np.exp(-argument_sum), 
        np.exp(-argument_difference), 
        np.exp(argument_difference), 
        np.exp(argument_sum)
    ], dtype=complex)

    antidiagonal = factor * phases

    # Construct the final matrix
    # Combine diagonal and anti-diagonal (using fliplr for the off-diagonal structure)
    matrix = np.diag(diagonal) + np.fliplr(np.diag(antidiagonal))

    return matrix


def _zz_matrix(theta: float) -> npt.NDArray[np.complex128]:
    """
    Calculates the unitary matrix for the IonQ native zz gate.

    Source: IonQ native gates documentation.
    
    Formula:
        zz(theta) = exp(-i * pi * theta * (z tensor z))
        
        Diagonal: [exp(-i*pi*theta), exp(i*pi*theta), exp(i*pi*theta), exp(-i*pi*theta)]
    
    Args:
        theta (float): Rotation angle in turns.

    Returns:
        npt.NDArray[np.complex128]: A 4x4 complex diagonal matrix.
    """
    
    # Calculate argument
    argument = 1j * np.pi * theta

    # Define diagonal elements
    # The signs correspond to parity basis states (|00>, |01>, |10>, |11>)
    diagonal = [
        np.exp(-argument), 
        np.exp(argument), 
        np.exp(argument), 
        np.exp(-argument)
    ]

    # Construct the matrix
    # Since zz is diagonal in the computational basis, we use np.diag
    matrix = np.diag(diagonal)

    return matrix


# --- Conversion to Unitary Circuit ---
def unitarize(circuit: QuantumCircuit) -> QuantumCircuit:
    """
    Reconstructs the circuit using unitary gates defined by custom IonQ matrices.
    Handles recursion for dynamic circuits (if_else).
    
    This function iterates through the extracted instructions and replaces standard
    basis gate definitions with custom calculated unitary matrices. This is essential 
    for applying a custom noise model based on specific gate labels.

    Args:
        circuit (QuantumCircuit): The input (likely transpiled and pruned) circuit.

    Returns:
        QuantumCircuit: The transformed circuit with basis gates composed of unitary gates.
    """

    # Initialize new circuit (copy structure)
    unitary_circuit = circuit.copy_empty_like()

    # Iterate instructions
    for instruction in circuit.data:
        operation = instruction.operation
        instruction_name = instruction.name
        qubits = instruction.qubits
        clbits = instruction.clbits
        
        # IonQ gate conversion
        if instruction_name in {'gpi', 'gpi2', 'ms', 'zz'}:
            if instruction_name == 'gpi':
                matrix = _gpi_matrix(*operation.params)
            elif instruction_name == 'gpi2':
                matrix = _gpi2_matrix(*operation.params)
            elif instruction_name == 'ms':
                matrix = _ms_matrix(*operation.params)
            elif instruction_name == 'zz':
                matrix = _zz_matrix(*operation.params)
            
            # Append a unitary gate with the original gate name as the label
            unitary_circuit.unitary(matrix, qubits, label=instruction_name)

        # Recursion for if_else
        # Pull out the inner circuits and convert them to unitary
        elif instruction_name == 'if_else':
            # Recursive calls for inner blocks
            true_body = unitarize(operation.params[0])
            false_body = unitarize(operation.params[1]) if operation.params[1] else None
            
            # Reconstruct and apply IfElseOp
            # Important: Pass clbits to append to maintain connectivity!
            if_else = IfElseOp(operation.condition, true_body, false_body)
            unitary_circuit.append(if_else, qubits, clbits)
        
        # Everything else (barrier, measure)
        else:
            # We simply copy the existing instruction
            unitary_circuit.append(instruction)

    return unitary_circuit

# --- Parameter Generation (Haar Measure) ---
def generate_haar_angles(n: int, seed: int = None) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    """
    Generates n pairs of (theta, phi) angles uniformly distributed 
    over the Bloch sphere according to the Haar measure.

    Naive uniform sampling of theta in [0, pi] leads to clustering at the poles.
    To achieve a true uniform distribution on the sphere surface, theta is sampled 
    using the inverse transform method: theta = arccos(1 - 2u).

    Args:
        n (int): Number of angle pairs to generate.
        seed (int, optional): Random seed for reproducibility. Defaults to None.

    Returns:
        tuple: (theta_array, phi_array)
            - theta_array: Polar angles in [0, pi].
            - phi_array: Azimuthal angles in [0, 2*pi).
    """
    if seed is not None:
        np.random.seed(seed)
        
    # Phi is uniformly distributed in [0, 2*pi)
    phis = np.random.uniform(0.0, 2.0 * np.pi, n)
    
    # Theta requires the inverse cumulative distribution function for the sphere area
    u = np.random.uniform(0.0, 1.0, n)
    thetas = np.arccos(1.0 - 2.0 * u)
    
    return thetas, phis


# --- Performance Profiling & Baseline Extraction ---
def profile_transpilation_variance(circuit: QuantumCircuit, 
                                   backend: BackendV2, 
                                   n: int = 2000, 
                                   fidelities: dict = None) -> pd.DataFrame:
    """
    Profiles the stochastic variance of the Qiskit transpiler over N iterations.
    
    If fidelities are provided (IonQ path), it assumes a deterministic 
    all-to-all compilation and only performs a single baseline extraction.

    Args:
        circuit (QuantumCircuit): The logical circuit to profile.
        backend (BackendV2): The target hardware used for transpilation.
        n (int): Number of independent runs for stochastic backends. Defaults to 2000.
        fidelities (dict, optional): Global mean fidelities for theoretical error calculation (IonQ).

    Returns:
        pd.DataFrame: A dataset containing the physical metrics for every transpilation attempt.
    """
    # Determine execution mode (stochastic vs. deterministic)
    is_deterministic = fidelities is not None
    iterations = 1 if is_deterministic else n
    
    mode_name = "deterministic baseline" if is_deterministic else f"stochastic variance (N={n})"
    print(f"Extracting {mode_name} for '{circuit.name}'...")

    # Standard pass manager for backend (optimization Level 1 to preserve QEC structure)
    pass_manager = generate_preset_pass_manager(optimization_level=1, target=backend.target)

    profiling_records = []

    for iteration in range(iterations):
        # Print progress only for long stochastic runs
        if not is_deterministic and (iteration + 1) % 500 == 0:
            print(f"  Processing iteration {iteration + 1} / {n}...")

        transpiled_circuit = pass_manager.run(circuit)

        # Extract metrics using the universal helper
        num_1q_gates, num_2q_gates, error_score, depth, num_ancillas = calculate_metrics(
            transpiled_circuit=transpiled_circuit, 
            original_circuit=circuit, 
            backend=backend if not is_deterministic else None,
            fidelities=fidelities
        )

        # Store the metrics
        profiling_records.append({
            'Iteration': iteration + 1,
            '1Q Gates': num_1q_gates,
            '2Q Gates': num_2q_gates,
            'Error Score': error_score,
            'Depth': depth,
            'Ancillas': num_ancillas
        })

    return pd.DataFrame(profiling_records)


# --- Circuit Visualization ---
def save_and_display_circuit(
    circuit: QuantumCircuit,
    file_stem: str,
    figures_dir: str,
    project_root: str,
    subdir: str = "",
    show_plot: bool = True,
) -> None:
    """
    Renders, optionally displays, and saves a circuit diagram in both PDF and PNG formats.

    Args:
        circuit (QuantumCircuit): The quantum circuit to render.
        file_stem (str): Output filename without file extension.
        figures_dir (str): Base output directory for rendered circuit diagrams.
        project_root (str): Absolute path to the repository root for clean relative logging.
        subdir (str): Optional subdirectory relative to figures_dir. Defaults to "".
        show_plot (bool): If True, displays the rendered figure in the notebook output. Defaults to True.

    Returns:
        None: Saves diagrams to disk, prints the output path, and optionally displays the figure.
    """
    target_dir = os.path.join(figures_dir, subdir) if subdir else figures_dir
    os.makedirs(target_dir, exist_ok=True)

    figure = circuit.draw(output='mpl', fold=-1)
    pdf_path = os.path.join(target_dir, f'{file_stem}.pdf')
    png_path = os.path.join(target_dir, f'{file_stem}.png')
    figure.savefig(pdf_path, bbox_inches='tight')
    figure.savefig(png_path, dpi=300, bbox_inches='tight')

    rel_dir = os.path.relpath(target_dir, project_root)
    print(f"  Saved: '{os.path.join(rel_dir, file_stem)}.{{pdf,png}}'")

    if show_plot:
        display(figure)
    plt.close(figure)