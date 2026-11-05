"""
IonQ Quantum Data Harvester.

This module provides utilities to extract, normalize, and freeze calibration data
and properties from IonQ Quantum backends. It strictly enforces data consistency
to ensure reliable noise modeling and saves the resulting circuits and metadata
for reproducible experiments.
"""

import datetime as dt
import json
import os
from typing import Any

import requests
from qiskit import QuantumCircuit, qpy
from qiskit_ionq.ionq_backend import IonQBackend


# --- Data Extraction ---
def harvest_ionq_data(backend: IonQBackend, 
                      layouts_dict: dict[str, dict[int, int]]) -> dict[str, Any]:
    """
    Extracts calibration data, properties, and configuration from an IonQ Backend.

    This implementation enforces a strict consistency policy. It assumes the backend 
    is fully calibrated. If any qubit or instruction data is missing from the API,
    the extraction will intentionally fail (raise KeyError) to avoid creating a flawed 
    noise model.
    
    Unlike IBM backends, IonQ provides global average fidelity metrics via their API 
    rather than per-qubit calibration data. This function maps these average values 
    to all qubits/edges to create a uniform data structure compatible with the 
    IBM-style noise model builder.

    Args:
        backend (IonQBackend): The initialized IonQ backend instance.
        layouts_dict (dict): A dictionary containing layouts for specific circuits.
                             Example: {'ghz_steane': {0: 2, 1: 5}, ...}

    Returns:
        dict[str, Any]: A dictionary containing all normalized backend properties 
                        ready for JSON serialization.
    """
    # Obtain data sources (API endpoint configuration)
    # API v0.3 is explicitly used because v0.4 currently returns zeroed timing data
    # The Qiskit backend name often has an 'ionq_' prefix, which must be removed for the API call
    target = backend.target
    backend_name = backend.name.removeprefix('ionq_')
    url = f'https://api.ionq.co/v0.3/characterizations/backends/{backend_name}/current'
    headers = {'Authorization': f"apiKey {os.getenv('IONQ_API_KEY')}"}
    
    data_raw = requests.get(url, headers=headers).json()

    num_qubits = backend.num_qubits
    basis_gates = list(backend.basis_gates)

    # Filter basis gates: Check if the target actually supports the advertised 2Q gates (ms/zz)
    for operation_name in {'ms', 'zz'}:
        if not target.instruction_supported(operation_name=operation_name):
            if operation_name in basis_gates:
                basis_gates.remove(operation_name)
    
    # Build coupling map
    # Convert CouplingMap object to a standard sorted list of lists for JSON serialization
    coupling_map = sorted([list(edge) for edge in backend.coupling_map])

    properties = {}
    gate_errors = {}
    gate_lengths = {}

    # Extract qubit properties (T1, T2) and readout
    # IonQ reports a single global average which is broadcast to match IBM's list format
    properties['t1s'] = [data_raw['timing']['t1']] * num_qubits
    properties['t2s'] = [data_raw['timing']['t2']] * num_qubits

    # Extract standard readout error
    # Readout error is approximated as (1 - SPAM) where SPAM stands for State Preparation And Measurement
    properties['readout_errors'] = [1 - data_raw['fidelity']['spam']['mean']] * num_qubits
    
    # Extract specific asymmetric readout probabilities (P0|1, P1|0)
    # Symmetric approximation is used for IonQ
    properties['probs_meas0_prep1'] = properties['readout_errors']
    properties['probs_meas1_prep0'] = properties['readout_errors']
    
    # Extract readout lengths
    properties['readout_lengths'] = [data_raw['timing']['readout']] * num_qubits

    # Extract gate properties
    # Iterate through all basis gates supported by the backend
    for operation_name in basis_gates:
        # Filter out basis gates that are not standard physical gates
        if operation_name in {'id', 'rz'}:
            continue

        # Determine the number of qubits the operation acts on
        operation_size = target.operation_from_name(operation_name).num_qubits
    
        # 1-Qubit gates (e.g., gpi, gpi2)
        if operation_size == 1:
            # Map average error to every qubit, key format matches IBM (e.g., "[0]")
            gate_errors[operation_name] = {
                str([qubit]): 1 - data_raw['fidelity']['1q']['mean'] 
                for qubit in range(num_qubits)
            }
            gate_lengths[operation_name] = {
                str([qubit]): data_raw['timing']['1q'] 
                for qubit in range(num_qubits)
            }
        
        # 2-Qubit gates (e.g., ms, zz)
        elif operation_size == 2:
            # Map average error to every existing edge, key format matches IBM (e.g., "[0, 1]")
            gate_errors[operation_name] = {
                str(edge): 1 - data_raw['fidelity']['2q']['mean'] 
                for edge in coupling_map
            }
            gate_lengths[operation_name] = {
                str(edge): data_raw['timing']['2q'] 
                for edge in coupling_map
            }
    
    properties['gate_errors'] = gate_errors
    properties['gate_lengths'] = gate_lengths

    # Construct final dictionary
    data = {
        'backend_name': backend_name,
        'provider': 'ionq',
        'calibration_date': dt.datetime.fromtimestamp(data_raw['date'], dt.timezone.utc).isoformat(),
        'calibration_id': data_raw['id'],
        'extraction_date': dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),    
        'num_qubits': num_qubits,
        'basis_gates': basis_gates,
        'coupling_map': coupling_map,
        'dt': backend.dt,  # None
        'layouts': layouts_dict,
        'properties': properties
    }

    return data


# --- Data Storage ---
def save_ionq_data(circuits: list[QuantumCircuit] | QuantumCircuit,
                   data: dict[str, Any], 
                   backend: IonQBackend,
                   output_directory: str) -> None:
    """
    Saves the harvested backend metadata to JSON and transpiled circuits to QPY.

    Args:
        circuits (list | QuantumCircuit): One or more transpiled circuits to save.
        data (dict): The dictionary returned by harvest_ionq_data.
        backend (IonQBackend): The backend instance (used for raw properties backup).
        output_directory (str): The absolute path to the directory where data should be saved.
        
    Returns:
        None: Files are written directly to the target directory.
    """
    # Use the cleaned backend name for consistent file naming 
    # Removes 'qpu.' if present and replaces hyphens with underscores
    clean_backend_name = backend.name.replace('qpu.', '').replace('-', '_')
    
    # Retrieve the specific characterization snapshot to ensure exact calibration backup
    url = f"https://api.ionq.co/v0.3/characterizations/{data['calibration_id']}"
    headers = {'Authorization': f"apiKey {os.getenv('IONQ_API_KEY')}"}

    # Ensure existence of the target folder
    os.makedirs(output_directory, exist_ok=True)

    # Save circuits (QPY format allows saving lists of circuits)        
    qpy_path = os.path.join(output_directory, f'{clean_backend_name}_circuits.qpy')
    with open(qpy_path, 'wb') as f:
        qpy.dump(circuits, f)
    
    # Save normalized metadata
    json_path = os.path.join(output_directory, f'{clean_backend_name}_data.json')
    with open(json_path, 'w') as f:
        json.dump(data, f, indent=4)

    # Save raw metadata for backup
    backup_path = os.path.join(output_directory, f'{clean_backend_name}_data_raw.json')
    with open(backup_path, 'w') as f:
        # Fetch directly from API as fallback backup
        json.dump(requests.get(url, headers=headers).json(), f, indent=4)