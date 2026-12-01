"""
Offline Target Reconstruction, Circuit Rendering, and Layout QA Utilities.

Provides shared helper classes and functions for offline transpilation,
circuit diagram export, and hardware calibration validation (IQM T1/T2 QA)
across frozen IBM, IonQ, and IQM backend snapshots without requiring live
cloud API access.
"""

from __future__ import annotations

import ast
import os
from typing import Any

import matplotlib.pyplot as plt
from IPython.display import display
from qiskit import QuantumCircuit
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

        instruction_properties = {
            tuple(ast.literal_eval(qubit_key)): InstructionProperties(
                duration=gate_lengths[gate_name][qubit_key],
                error=error
            )
            for qubit_key, error in gate_errors[gate_name].items()
        }
        target.add_instruction(gate_map[gate_name], instruction_properties)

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