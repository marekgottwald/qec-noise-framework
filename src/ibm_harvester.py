"""
IBM Quantum Data Harvester.

This module provides utilities to extract, normalize, and freeze calibration data
and properties from IBM Quantum backends. It strictly enforces data consistency
to ensure reliable noise modeling and saves the resulting circuits and metadata
for reproducible experiments.
"""

import datetime as dt
import json
import os
from typing import Any

from qiskit import QuantumCircuit, qpy
from qiskit_ibm_runtime import IBMBackend


# --- Data Extraction ---
def harvest_ibm_data(backend: IBMBackend, 
                     layouts_dict: dict[str, dict[int, int]]) -> dict[str, Any]:
    """
    Extracts calibration data, properties, and configuration from an IBM Backend.
    
    This implementation enforces a strict consistency policy. It assumes the backend 
    is fully calibrated. If any qubit or instruction data is missing from the target 
    or properties, the extraction will intentionally fail (raise KeyError) to avoid 
    creating a flawed noise model.

    Args:
        backend (IBMBackend): The initialized IBM backend instance.
        layouts_dict (dict): A dictionary containing layouts for specific circuits.
                             Example: {'ghz_steane': {0: 29, 1: 38}, ...}

    Returns:
        dict[str, Any]: A dictionary containing all normalized backend properties 
                        ready for JSON serialization.
    """
    # Refresh properties and target to get the latest calibration data
    # The argument refresh=True is crucial to fetch specific readout probabilities
    # (P0|1, P1|0) which are currently not available in the high-level target API
    target = backend.target
    backend_properties = backend.properties(refresh=True)
    
    num_qubits = backend.num_qubits
    basis_gates = backend.basis_gates
    # Convert CouplingMap object to a standard (sorted) list of lists for JSON serialization
    coupling_map = [list(edge) for edge in backend.coupling_map]

    properties = {}
    gate_errors = {}
    gate_lengths = {}

    # Extract qubit properties (T1, T2)
    # Returns a list of QubitProperties objects for efficient bulk retrieval
    qubit_times = backend.qubit_properties(range(num_qubits))
    properties['t1s'] = [qubit.t1 for qubit in qubit_times]
    properties['t2s'] = [qubit.t2 for qubit in qubit_times]

    # Extract standard readout error (average) directly from target
    # This serves as a quick quality metric
    properties['readout_errors'] = [
        target['measure'][(qubit,)].error for qubit in range(num_qubits)
    ]

    # Extract specific asymmetric readout probabilities (P0|1, P1|0) from properties
    # Necessary for constructing an accurate readout errors in a noise model
    properties['probs_meas0_prep1'] = []
    properties['probs_meas1_prep0'] = []

    for qubit in range(num_qubits):
        # Retrieve raw property data
        qubit_data = backend_properties.qubit_property(qubit)
        
        # Strict extraction: Access dictionary keys directly
        properties['probs_meas0_prep1'].append(qubit_data['prob_meas0_prep1'][0])
        properties['probs_meas1_prep0'].append(qubit_data['prob_meas1_prep0'][0])
        
    # Extract readout lengths directly from target
    properties['readout_lengths'] = [
        target['measure'][(qubit,)].duration for qubit in range(num_qubits)
    ]

    # Extract gate properties
    # Iterate through all basis gates supported by the backend
    for operation_name in basis_gates:
        # Filter out basis gates that are not standard physical gates
        if operation_name in {'id', 'rz'}:
            continue
            
        # Determine the number of qubits the operation acts on
        operation_size = target.operation_from_name(operation_name).num_qubits
            
        # 1-Qubit gates (e.g., x, sx)
        if operation_size == 1:
            # Enforce that the gate must be defined for every qubit (missing qubits -> KeyError)
            gate_errors[operation_name] = {
                str([qubit]): target[operation_name][(qubit,)].error 
                for qubit in range(num_qubits)
            }
            gate_lengths[operation_name] = {
                str([qubit]): target[operation_name][(qubit,)].duration 
                for qubit in range(num_qubits)
            }

        # 2-Qubit gates (e.g., ecr, cz, cx)
        elif operation_size == 2:
            # Enforce that every physical link has a calibrated gate
            gate_errors[operation_name] = {
                str(edge): target[operation_name][tuple(edge)].error 
                for edge in coupling_map
            }
            gate_lengths[operation_name] = {
                str(edge): target[operation_name][tuple(edge)].duration 
                for edge in coupling_map
            }
    
    properties['gate_errors'] = gate_errors
    properties['gate_lengths'] = gate_lengths

    # Construct final dictionary
    data = {
        'backend_name': backend.name,
        'provider': 'ibm',
        'calibration_date': backend_properties.last_update_date.astimezone(dt.timezone.utc).isoformat(),
        'calibration_id': backend.calibration_id,
        'extraction_date': dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        'num_qubits': num_qubits,
        'basis_gates': basis_gates,
        'coupling_map': coupling_map,
        'dt': backend.dt,
        'layouts': layouts_dict,
        'properties': properties
    }

    return data


# --- Data Storage ---
def save_ibm_data(circuits: list[QuantumCircuit] | QuantumCircuit, 
                  data: dict[str, Any], 
                  backend: IBMBackend,
                  output_directory: str) -> None:
    """
    Saves the harvested backend metadata to JSON and transpiled circuits to QPY.

    Args:
        circuits (list | QuantumCircuit): One or more transpiled circuits to save.
        data (dict): The dictionary returned by harvest_ibm_data.
        backend (IBMBackend): The backend instance (used for raw properties backup).
        output_directory (str): The absolute path to the directory where data should be saved.
        
    Returns:
        None: Files are written directly to the target directory.
    """
    # Ensure existence of the target folder
    os.makedirs(output_directory, exist_ok=True)

    # Save circuits (QPY format allows saving lists of circuits)        
    qpy_path = os.path.join(output_directory, f'{backend.name}_circuits.qpy')
    with open(qpy_path, 'wb') as f:
        qpy.dump(circuits, f)
    
    # Save normalized metadata
    json_path = os.path.join(output_directory, f'{backend.name}_data.json')
    with open(json_path, 'w') as f:
        json.dump(data, f, indent=4)

    # Save raw metadata for backup
    backup_path = os.path.join(output_directory, f'{backend.name}_data_raw.json')
    with open(backup_path, 'w') as f:
        json.dump(backend.properties().to_dict(), f, indent=4, default=str)