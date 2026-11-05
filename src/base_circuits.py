"""
Baseline Quantum Circuits Library.

This module provides standard, base (unprotected) quantum circuits.
These circuits serve as the experimental baseline (reference point) for 
evaluating the performance overhead and fidelity gains of the QEC codes 
implemented in the qec_circuits module.
"""

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.circuit import Parameter


# --- Base (Unprotected) GHZ Circuit ---
def generate_ghz() -> QuantumCircuit:
    """
    Generates a standard 3-qubit GHZ state without any error correction.
    
    Returns:
        QuantumCircuit: The complete GHZ circuit with final readout.
    """
    data = QuantumRegister(3, name='data')
    readout = ClassicalRegister(3, name='readout_logical')
    
    circuit = QuantumCircuit(data, readout)
    
    # State preparation
    circuit.h(data[0])
    circuit.cx(data[0], [data[1], data[2]]) 
    circuit.barrier()
    
    # Final readout
    circuit.measure(data, readout)
    
    circuit.name = 'ghz'
    
    return circuit


# --- Base (Unprotected) Teleportation Circuit ---
def generate_teleportation() -> QuantumCircuit:
    """
    Generates a parameterized 3-qubit teleportation circuit without error correction.
    Alice teleportates an arbitrary state to Bob using classical feed-forward.
    
    Returns:
        QuantumCircuit: The complete teleportation circuit including state prep, 
                        Bell measurement, dynamic feedback, and validation readout.
    """
    theta = Parameter('theta')
    phi = Parameter('phi')
    lam = Parameter('lam')
    
    data = QuantumRegister(3, name='data')
    
    readout_alice_state = ClassicalRegister(1, name='readout_alice_state')
    readout_alice_bell = ClassicalRegister(1, name='readout_alice_bell')
    readout_bob = ClassicalRegister(1, name='readout_bob_logical')
    
    circuit = QuantumCircuit(data, readout_alice_state, readout_alice_bell, readout_bob)
    
    # Alice's state preparation (qubit 0)
    circuit.u(theta, phi, lam, data[0])
    circuit.barrier()
    
    # Shared bell pair (qubits 1 and 2)
    circuit.h(data[1])
    circuit.cx(data[1], data[2])
    circuit.barrier()
    
    # Bell measurement (Alice measures qubits 0 and 1)
    circuit.cx(data[0], data[1])
    circuit.h(data[0])
    circuit.barrier()
    
    circuit.measure(data[0], readout_alice_state)
    circuit.measure(data[1], readout_alice_bell)
    circuit.barrier()
    
    # Classical feedback (Bob applies corrections to qubit 2)
    # Direct if_test on single classical bits (no parity/majority logic needed here)
    with circuit.if_test((readout_alice_state, 1)):
        circuit.z(data[2])
        
    with circuit.if_test((readout_alice_bell, 1)):
        circuit.x(data[2])
        
    circuit.barrier()
    
    # Validation and final readout
    # Invert the original random state to check if teleportation worked (should yield 0)
    circuit.u(theta, phi, lam, data[2]).inverse()
    circuit.measure(data[2], readout_bob)
    
    circuit.name = 'teleportation'
    
    return circuit