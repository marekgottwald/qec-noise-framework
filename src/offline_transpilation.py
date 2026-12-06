"""
Offline Target Reconstruction and Layout QA Utilities.

Provides shared helper classes and functions for offline transpilation
and hardware calibration validation (IQM T1/T2 QA) across frozen IBM,
IonQ, and IQM backend snapshots without requiring live cloud API access.
"""

from __future__ import annotations

import ast
from typing import Any

from qiskit.circuit import Delay, IfElseOp, Measure, Parameter, Reset
from qiskit.circuit.library import CZGate, ECRGate, RGate, RZGate, SXGate, XGate
from qiskit.transpiler import InstructionProperties, Target
from qiskit_ionq import GPIGate, GPI2Gate, MSGate, ZZGate


# --- Target Reconstruction ---
class TargetWrapper:
    """
    Minimal wrapper exposing .target for circuit_processing helpers without BackendV2 boilerplate.

    Args:
        target (Target): Populated Qiskit Target object representing hardware constraints.
    """

    def __init__(self, target: Target):
        self.target = target


def build_offline_target(harvested_data: dict[str, Any]) -> TargetWrapper:
    """
    Reconstructs a calibrated Qiskit Target from a harvested *_data.json dictionary.

    Qubits lacking T1 or T2 calibration are excluded from 2Q coupling edges and
    penalized with 1Q gate error=1.0 to prevent routing onto uncalibrated qubits
    while preserving ApplyLayout compatibility.

    Args:
        harvested_data (dict[str, Any]): Normalized backend calibration dictionary.

    Returns:
        TargetWrapper: Wrapper exposing the populated Qiskit Target object.
    """
    num_qubits = harvested_data['num_qubits']
    dt = harvested_data['dt'] if harvested_data['dt'] is not None else 1e-9
    properties = harvested_data['properties']
    gate_errors = properties['gate_errors']
    gate_lengths = properties['gate_lengths']

    # Identify qubits lacking T1 or T2 calibration (e.g., uncalibrated IQM qubits)
    t1s = properties.get('t1s', [])
    t2s = properties.get('t2s', [])
    uncalibrated_qubits = {
        qubit for qubit in range(num_qubits)
        if (qubit < len(t1s) and t1s[qubit] is None) or (qubit < len(t2s) and t2s[qubit] is None)
    }

    target = Target(num_qubits=num_qubits, dt=dt)

    gate_map = {
        'rz': RZGate(Parameter('theta')),
        'sx': SXGate(),
        'x': XGate(),
        'cz': CZGate(),
        'ecr': ECRGate(),
        'r': RGate(Parameter('theta'), Parameter('phi')),
        'gpi': GPIGate(Parameter('phi')),
        'gpi2': GPI2Gate(Parameter('phi')),
        'ms': MSGate(Parameter('phi0'), Parameter('phi1'), Parameter('theta')),
        'zz': ZZGate(Parameter('theta')),
    }

    # Populate 1Q and 2Q basis gates with calibrated durations and error rates
    for gate_name in harvested_data['basis_gates']:
        if gate_name == 'id':
            continue
        if gate_name == 'rz':
            target.add_instruction(
                gate_map['rz'],
                {(qubit,): InstructionProperties(duration=0.0, error=0.0) for qubit in range(num_qubits)}
            )
            continue
        if gate_name not in gate_map or gate_name not in gate_errors:
            continue

        instruction_properties = {}
        for qubit_key, error in gate_errors[gate_name].items():
            qubits = tuple(ast.literal_eval(qubit_key))
            has_uncalibrated = any(q in uncalibrated_qubits for q in qubits)

            # Skip 2Q edges touching uncalibrated qubits so SABRE cannot route onto them;
            # keep 1Q gates in Target (required by ApplyLayout) but penalize them with error=1.0
            if len(qubits) > 1 and has_uncalibrated:
                continue

            instruction_properties[qubits] = InstructionProperties(
                duration=gate_lengths[gate_name][qubit_key],
                error=1.0 if has_uncalibrated else error,
            )
        target.add_instruction(gate_map[gate_name], instruction_properties)

    # Add measurement, structural, and control-flow instructions for all qubits
    # (required for Qiskit's ApplyLayout pass consistency)
    target.add_instruction(
        Measure(),
        {
            (qubit,): InstructionProperties(
                duration=properties['readout_lengths'][qubit],
                error=properties['readout_errors'][qubit]
            )
            for qubit in range(num_qubits)
        }
    )
    target.add_instruction(
        Delay(Parameter('t')),
        {(qubit,): InstructionProperties(duration=0.0, error=0.0) for qubit in range(num_qubits)}
    )
    target.add_instruction(
        Reset(),
        {(qubit,): InstructionProperties(duration=0.0, error=0.0) for qubit in range(num_qubits)}
    )
    target.add_instruction(IfElseOp, name='if_else')

    return TargetWrapper(target)


# --- Layout Quality Assurance ---
def validate_iqm_layouts(layouts_dict: dict[str, dict[int, int]], properties: dict[str, Any]) -> bool:
    """
    Verifies that all physical qubits selected for IQM layouts have valid T1 and T2 calibration data.

    Args:
        layouts_dict (dict[str, dict[int, int]]): Mapping from circuit name to {virtual_qubit: physical_qubit}.
        properties (dict[str, Any]): Backend properties dictionary containing 't1s' and 't2s'.

    Returns:
        bool: True if all mapped physical qubits have valid T1 and T2 values, False otherwise.
    """
    t1s = properties['t1s']
    t2s = properties['t2s']
    all_valid = True

    print("Running quality assurance (QA) on IQM circuit layouts...\n")
    print("Status:")

    for circuit_name, layout in layouts_dict.items():
        issues = [
            physical_qubit for physical_qubit in layout.values()
            if t1s[physical_qubit] is None or t2s[physical_qubit] is None
        ]
        if issues:
            print(f"  [!] Circuit '{circuit_name}' uses uncalibrated physical qubits: {issues}\n")
            all_valid = False

    if all_valid:
        print("  [OK] All circuits passed QA. Layouts map to fully calibrated qubits.\n")

    return all_valid