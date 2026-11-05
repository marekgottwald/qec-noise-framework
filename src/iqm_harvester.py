"""
IQM Quantum Data Harvester.

This module provides utilities to extract, normalize, and freeze calibration data
and properties from IQM Quantum backends. It strictly enforces data consistency
to ensure reliable noise modeling and saves the resulting circuits and metadata
for reproducible experiments.
"""

import datetime as dt
import json
import os
from typing import Any

from qiskit import QuantumCircuit, qpy
from iqm.qiskit_iqm import IQMBackend


# --- Data Extraction ---
def harvest_iqm_data(backend: IQMBackend, 
                     layouts_dict: dict[str, dict[int, int]], 
                     backend_name: str) -> dict[str, Any]:
    """
    Extracts calibration data, properties, and configuration from an IQM Backend.
    
    This implementation enforces a strict consistency policy. It assumes the backend 
    is fully calibrated. If any qubit or instruction data is missing from the target, 
    metrics, or calibration set, the extraction will intentionally fail (raise KeyError) 
    to avoid creating a flawed noise model.

    Args:
        backend (IQMBackend): The initialized IQM backend instance.
        layouts_dict (dict): A dictionary containing layouts for specific circuits.
                             Example: {'ghz_steane': {0: 2, 1: 5}, ...}
        backend_name (str): The unique string identifier of the IQM backend (e.g., 'emerald').

    Returns:
        dict[str, Any]: A dictionary containing all normalized backend properties 
                        ready for JSON serialization.
    """
    # Obtain data sources
    # High-level target API is combined with detailed Metrics for maximum accuracy
    target = backend.target
    metrics = backend.metrics
    calibration = backend.client.get_calibration_set()
    
    num_qubits = backend.num_qubits
    operation_names = list(backend.target.operation_names)

    # Filter operations to get physical basis gates (backend.basis_gates is missing on IQM)
    basis_gates = [
        operation_name for operation_name in operation_names 
        if operation_name not in {
            'delay', 'reset', 'if_else', 'measure',
            'barrier', 'box', 'switch_case', 
            'break_loop', 'continue_loop', 'for_loop', 'while_loop'
        }
    ]

    # Build symmetric coupling map
    # Physical couplings on superconducting chips are bidirectional
    # Ensure that if (0, 1) exists, (1, 0) is also present to standardize the topology format
    # across different providers
    edges = set()
    for edge in backend.coupling_map:
        edges.add(edge)
        edges.add(edge[::-1])  # Add reverse direction

    # Sort for deterministic JSON output (internal format: list of tuples [(0, 1), (1, 0)...])
    # Keep it as tuples here for fast dictionary lookups later
    coupling_map = sorted(edges)

    properties = {}
    gate_errors = {}
    gate_lengths = {}

    # Extract qubit properties (T1, T2) for efficient bulk retrieval via Qiskit API
    qubit_times = backend.qubit_properties(range(num_qubits))
    properties['t1s'] = [qubit.t1 for qubit in qubit_times]
    properties['t2s'] = [qubit.t2 for qubit in qubit_times]

    # Extract standard readout error (average) directly from target
    # This serves as a quick quality metric.
    properties['readout_errors'] = [
        target['measure'][(qubit,)].error for qubit in range(num_qubits)
    ]

    # Extract specific asymmetric readout probabilities (P0|1, P1|0)
    # IQM provides detailed SPAM metrics which are crucial for realistic readout simulation
    properties['probs_meas0_prep1'] = []
    properties['probs_meas1_prep0'] = []

    measure_data = metrics['metrics']['ssro']['measure']['constant']

    # IQM Metrics use 1-based indexing (QB1, QB2, ..., QB54)
    for qubit in range(num_qubits):
        qubit_name = f'QB{qubit+1}'
        
        # Retrieve raw property data from the metrics dictionary
        measure_qubit_data = measure_data[qubit_name]

        # Strict extraction: Access .value directly
        # Fails fast (raises KeyError) if calibration data is incomplete
        properties['probs_meas0_prep1'].append(measure_qubit_data['error_1_to_0'].value)
        properties['probs_meas1_prep0'].append(measure_qubit_data['error_0_to_1'].value)
        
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
            
        # 1-Qubit gates (e.g., r)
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

        # 2-Qubit gates (e.g., cz)
        elif operation_size == 2:
            gate_errors[operation_name] = {}
            gate_lengths[operation_name] = {}
            
            # Enforce that every physical link has a calibrated gate
            # Iterate over the full symmetric coupling map
            for edge in coupling_map:
                # Convert tuple to stringified list "[0, 1]" so JSON keys match other providers exactly
                edge_str = str(list(edge))

                # Check if data exists for the tuple edge If not, check the reverse direction
                if edge in target[operation_name]:
                    gate_properties = target[operation_name][edge]
                else:
                    gate_properties = target[operation_name][edge[::-1]]
                
                gate_errors[operation_name][edge_str] = gate_properties.error
                gate_lengths[operation_name][edge_str] = gate_properties.duration
    
    properties['gate_errors'] = gate_errors
    properties['gate_lengths'] = gate_lengths

    # Construct final dictionary
    data = {
        'backend_name': backend_name,
        'provider': 'iqm',
        'calibration_date': calibration.created_timestamp.astimezone(dt.timezone.utc).isoformat(),
        'calibration_id': str(calibration.observation_set_id),
        'extraction_date': dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        'num_qubits': num_qubits,
        'basis_gates': basis_gates,
        # Convert the internal tuples back to lists for JSON serialization
        'coupling_map': [list(edge) for edge in coupling_map],
        'dt': backend.dt,
        'layouts': layouts_dict,
        'properties': properties
    }

    return data


# --- Data Storage ---
def save_iqm_data(circuits: list[QuantumCircuit] | QuantumCircuit, 
                  data: dict[str, Any], 
                  backend: IQMBackend,
                  output_directory: str) -> None:
    """
    Saves the harvested backend metadata to JSON and transpiled circuits to QPY.

    Args:
        circuits (list | QuantumCircuit): One or more transpiled circuits to save.
        data (dict): The dictionary returned by harvest_iqm_data.
        backend (IQMBackend): The backend instance (used for raw properties backup).
        output_directory (str): The absolute path to the directory where data should be saved.
        
    Returns:
        None: Files are written directly to the target directory.
    """
    backend_name = data['backend_name']
    
    # Ensure existence of the target folder
    os.makedirs(output_directory, exist_ok=True)

    # Save circuits (QPY format allows saving lists of circuits)        
    qpy_path = os.path.join(output_directory, f'iqm_{backend_name}_circuits.qpy')
    with open(qpy_path, 'wb') as f:
        qpy.dump(circuits, f)
    
    # Save normalized metadata
    json_path = os.path.join(output_directory, f'iqm_{backend_name}_data.json')
    with open(json_path, 'w') as f:
        json.dump(data, f, indent=4)

    # Save raw metadata for backup
    backup_path = os.path.join(output_directory, f'iqm_{backend_name}_data_raw.json')
    with open(backup_path, 'w') as f:
        json.dump(backend.metrics, f, indent=4, default=str)