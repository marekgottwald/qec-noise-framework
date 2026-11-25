"""
Quantum Error Correction (QEC) Library.

This module provides a comprehensive suite of functions for generating logical 
quantum circuits protected by various error correction codes, including 
Repetition (Bit-flip/Phase-flip), Shor [[9,1,3]], and Steane [[7,1,3]].
It supports automated encoding, syndrome measurement, and active error correction
utilizing dynamic circuit instructions (classical feed-forward).
"""

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.circuit.classical import expr
from qiskit.circuit import Parameter


# --- Classical Logic Helpers ---
def _build_parity_expression(bits: list) -> expr.Expr:
    """
    Builds a Qiskit expression for the Parity (XOR) of 3 classical bits.
    Useful for classical feedback in teleportation algorithms.

    Args:
        bits (list): A list of 3 classical bit references (e.g., from a ClassicalRegister).

    Returns:
        expr.Expr: The Qiskit logical expression representing XOR(bits[0], bits[1], bits[2]).
    """
    return expr.bit_xor(expr.bit_xor(bits[0], bits[1]), bits[2])


def _build_majority_expression(bits: list) -> expr.Expr:
    """
    Builds a Qiskit expression for the majority vote of 3 classical bits.
    Returns True (1) if at least two of the three bits are 1.

    Args:
        bits (list): A list of 3 classical bit references (e.g., from a ClassicalRegister).

    Returns:
        expr.Expr: The Qiskit logical expression representing the majority vote.
    """
    and_01 = expr.bit_and(bits[0], bits[1])
    and_12 = expr.bit_and(bits[1], bits[2])
    and_02 = expr.bit_and(bits[0], bits[2])
    return expr.bit_or(expr.bit_or(and_01, and_12), and_02)


def _build_n_bit_parity_expression(bits: list) -> expr.Expr:
    """
    Builds a Qiskit expression for the Parity (XOR) of an arbitrary number of classical bits.
    Iteratively chains bit_xor operations.

    Args:
        bits (list): A list of classical bit references (e.g., from a ClassicalRegister).

    Returns:
        expr.Expr: The Qiskit logical expression representing the XOR of all input bits.
    """
    parity_expr = expr.lift(bits[0])
    for clbit in bits[1:]:
        parity_expr = expr.bit_xor(clbit, parity_expr)
    return parity_expr


# --- Bit-flip Error Correction Helpers ---
def _add_bit_flip_syndrome_measurement(
    circuit: QuantumCircuit, 
    data_block: list | QuantumRegister, 
    ancilla_pair: list | QuantumRegister, 
    syndrome_register: ClassicalRegister,
    reset_ancillas: bool = True
) -> None:
    """
    Adds Z-parity checks to detect bit-flips (X errors) in a 3-qubit logical block.
    
    Args:
        circuit (QuantumCircuit): The quantum circuit to append the gates to.
        data_block (list | QuantumRegister): The 3 physical qubits forming the logical block.
        ancilla_pair (list | QuantumRegister): The 2 ancilla qubits used for parity measurement.
        syndrome_register (ClassicalRegister): The 2-bit classical register to store the syndrome.
        reset_ancillas (bool): If True, resets the ancilla qubits after measurement to minimize idle time.

    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    # Check parity of physical qubits (0,1) and (1,2)
    circuit.cx(data_block[0:2], ancilla_pair[0])  
    circuit.cx(data_block[1:3], ancilla_pair[1])
    
    circuit.measure(ancilla_pair, syndrome_register)
    
    # Optional reset for ancilla reuse
    if reset_ancillas:
        circuit.reset(ancilla_pair)


def _add_bit_flip_correction(
    circuit: QuantumCircuit, 
    data_block: list | QuantumRegister, 
    syndrome_register: ClassicalRegister
) -> None:
    """
    Adds active correction logic (if_test) based on measured syndromes for distance d=3.
    Note: Bit-flip errors are corrected using X gates.

    Args:
        circuit (QuantumCircuit): The quantum circuit to append the correction gates to.
        data_block (list | QuantumRegister): The 3 physical qubits forming the logical block.
        syndrome_register (ClassicalRegister): The 2-bit classical register containing the measurement result.

    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    with circuit.if_test((syndrome_register, 1)): # Syndrome 01 (error on qubit 0)
        circuit.x(data_block[0]) 
    with circuit.if_test((syndrome_register, 3)): # Syndrome 11 (error on qubit 1)
        circuit.x(data_block[1]) 
    with circuit.if_test((syndrome_register, 2)): # Syndrome 10 (error on qubit 2)
        circuit.x(data_block[2])


# --- Phase-flip Error Correction Helpers ---
def _add_phase_flip_syndrome_measurement(
    circuit: QuantumCircuit, 
    data_block: list | QuantumRegister, 
    ancilla_pair: list | QuantumRegister, 
    syndrome_register: ClassicalRegister,
    reset_ancillas: bool = True
) -> None:
    """
    Adds X-parity checks to detect phase-flips (Z errors) in a 3-qubit logical block.
    Utilizes phase kickback by applying H gates to ancilla qubits.
    
    Args:
        circuit (QuantumCircuit): The quantum circuit to append the gates to.
        data_block (list | QuantumRegister): The 3 physical qubits forming the logical block.
        ancilla_pair (list | QuantumRegister): The 2 ancilla qubits used for parity measurement.
        syndrome_register (ClassicalRegister): The 2-bit classical register to store the syndrome.
        reset_ancillas (bool): If True, resets the ancilla qubits after measurement to minimize idle time.
        
    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    # Transform ancilla qubits to X-basis (Hadamard basis), apply parity check, transform back
    circuit.h(ancilla_pair)
    
    # Notice the control and target are swapped compared to bit-flip
    circuit.cx(ancilla_pair[0], data_block[0:2])    
    circuit.cx(ancilla_pair[1], data_block[1:3])
    
    circuit.h(ancilla_pair)
    
    circuit.measure(ancilla_pair, syndrome_register)
    
    # Optional reset for ancilla reuse
    if reset_ancillas:
        circuit.reset(ancilla_pair)


def _add_phase_flip_correction(
    circuit: QuantumCircuit, 
    data_block: list | QuantumRegister, 
    syndrome_register: ClassicalRegister
) -> None:
    """
    Adds active correction logic (if_test) based on measured syndromes for distance d = 3.
    Note: Phase errors are corrected using Z gates!
    
    Args:
        circuit (QuantumCircuit): The quantum circuit to append the correction gates to.
        data_block (list | QuantumRegister): The 3 physical qubits forming the logical block.
        syndrome_register (ClassicalRegister): The 2-bit classical register containing the measurement result.
        
    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    with circuit.if_test((syndrome_register, 1)): # Syndrome 01 (error on qubit 0)
        circuit.z(data_block[0]) 
    with circuit.if_test((syndrome_register, 3)): # Syndrome 11 (error on qubit 1)
        circuit.z(data_block[1]) 
    with circuit.if_test((syndrome_register, 2)): # Syndrome 10 (error on qubit 2)
        circuit.z(data_block[2])


# --- Shor Error Correction Helpers ---
def _shor_encode_block(circuit: QuantumCircuit, qubits: list | QuantumRegister) -> None:
    """
    Encodes a single logical qubit into a 9-qubit Shor code block.
    
    The encoding is nested:
    1. Outer code: 3-qubit phase-flip repetition code (qubits 0, 3, 6).
    2. Inner code: 3-qubit bit-flip repetition code for each sub-block.

    Args:
        circuit (QuantumCircuit): The quantum circuit to append the encoding gates to.
        qubits (list | QuantumRegister): The 9 physical qubits forming the logical block.

    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    # Phase-flip encoding (outer layer)
    circuit.cx(qubits[0], [qubits[3], qubits[6]])
    circuit.h(qubits[0:7:3])
    
    # Bit-flip encoding (inner layer) for each sub-block
    for i in [0, 3, 6]:
        circuit.cx(qubits[i], qubits[i+1:i+3])


def _shor_decode_block(circuit: QuantumCircuit, qubits: list | QuantumRegister) -> None:
    """
    Decodes a 9-qubit Shor code block back to a single logical qubit (inverse of encoding).
    
    Utilizes symmetric slicing [::-1] and broadcasting for a visual mirror-image 
    of the encoding process.

    Args:
        circuit (QuantumCircuit): The quantum circuit to append the decoding gates to.
        qubits (list | QuantumRegister): The 9 physical qubits forming the logical block.

    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    # Inverse of bit-flip encoding (inner layer)
    for i in [0, 3, 6]:
        # Symmetric decoding of target qubits
        circuit.cx(qubits[i], qubits[i+1:i+3][::-1])
    
    # Inverse of phase-flip encoding (outer layer)
    circuit.h(qubits[0:7:3])
    circuit.cx(qubits[0], [qubits[6], qubits[3]])


def _add_shor_z_syndrome_measurement(
    circuit: QuantumCircuit, 
    data_block: list | QuantumRegister, 
    ancilla_pair: list | QuantumRegister, 
    syndrome_z_registers: list,
    reset_ancillas: bool = True
) -> None:
    """
    Measures the three Z-syndromes (bit-flip checks) for the 9-qubit Shor block.
    This elegantly reuses the base bit-flip measurement function three times!

    Args:
        circuit (QuantumCircuit): The quantum circuit to append the gates to.
        data_block (list | QuantumRegister): The 9 physical qubits of the logical block.
        ancilla_pair (list | QuantumRegister): The 2 ancilla qubits used for parity measurement.
        syndrome_z_registers (list): List of three 2-bit ClassicalRegisters.
        reset_ancillas (bool): If True, resets the ancilla qubits after measurement.

    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    # Block 0 (qubits 0, 1, 2)
    _add_bit_flip_syndrome_measurement(circuit, data_block[0:3], ancilla_pair, syndrome_z_registers[0], reset_ancillas=True)
    # Block 1 (qubits 3, 4, 5)
    _add_bit_flip_syndrome_measurement(circuit, data_block[3:6], ancilla_pair, syndrome_z_registers[1], reset_ancillas=True)
    # Block 2 (qubits 6, 7, 8)
    _add_bit_flip_syndrome_measurement(circuit, data_block[6:9], ancilla_pair, syndrome_z_registers[2], reset_ancillas=reset_ancillas)


def _add_shor_x_syndrome_measurement(
    circuit: QuantumCircuit, 
    data_block: list | QuantumRegister, 
    ancilla_pair: list | QuantumRegister, 
    syndrome_x_register: ClassicalRegister,
    reset_ancillas: bool = True
) -> None:
    """
    Adds X-parity checks to detect phase-flips (Z errors) across the sub-blocks.
    Implements the 6-qubit stabilizers (0-5 and 3-8).

    Args:
        circuit (QuantumCircuit): The quantum circuit to append the gates to.
        data_block (list | QuantumRegister): The 9 physical qubits of the logical block.
        ancilla_pair (list | QuantumRegister): The 2 ancilla qubits used for parity measurement.
        syndrome_x_register (ClassicalRegister): The 2-bit classical register for X-syndrome.
        reset_ancillas (bool): If True, resets the ancilla qubits after measurement.

    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    circuit.h(ancilla_pair)
    
    # Ancilla 0 targets sub-blocks 0 and 1 (qubits 0-5)
    circuit.cx(ancilla_pair[0], data_block[0:6]) # Optimized with slicing
        
    # Ancilla 1 targets sub-blocks 1 and 2 (qubits 3-8)
    circuit.cx(ancilla_pair[1], data_block[3:9]) # Optimized with slicing
        
    circuit.h(ancilla_pair)
    circuit.measure(ancilla_pair, syndrome_x_register)
    
    if reset_ancillas:
        circuit.reset(ancilla_pair)


def _add_shor_phase_correction(
    circuit: QuantumCircuit, 
    data_block: list | QuantumRegister, 
    syndrome_x_register: ClassicalRegister
) -> None:
    """
    Adds active Z-correction based on the large X-syndromes.
    Applying Z to any single qubit in a sub-block flips the phase of the whole sub-block.

    Args:
        circuit (QuantumCircuit): The quantum circuit to append the gates to.
        data_block (list | QuantumRegister): The 9 physical qubits of the logical block.
        syndrome_x_register (ClassicalRegister): Register containing the X-syndrome result.

    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    with circuit.if_test((syndrome_x_register, 1)): # Syndrome 01 -> error in block 0
        circuit.z(data_block[0]) 
    with circuit.if_test((syndrome_x_register, 3)): # Syndrome 11 -> error in block 1
        circuit.z(data_block[3]) 
    with circuit.if_test((syndrome_x_register, 2)): # Syndrome 10 -> error in block 2
        circuit.z(data_block[6])


# --- Steane Error Correction Helpers ---
def _steane_encode_block(circuit: QuantumCircuit, qubits: list | QuantumRegister) -> None:
    """
    Encodes a single logical qubit into a [[7,1,3]] Steane code block.
    Assumes the initial state is on the leader qubit (qubits[0]).

    Args:
        circuit (QuantumCircuit): The quantum circuit to append the encoding gates to.
        qubits (list | QuantumRegister): The 7 physical qubits forming the logical block.

    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    circuit.h(qubits[4:7])
    
    # Broadcast CNOTs from control qubits to multiple targets
    circuit.cx(qubits[0], qubits[1:3])
    circuit.cx(qubits[6], [qubits[3], qubits[1], qubits[0]])
    circuit.cx(qubits[5], [qubits[3], qubits[2], qubits[0]])
    circuit.cx(qubits[4], [qubits[3], qubits[2], qubits[1]])


def _steane_decode_block(circuit: QuantumCircuit, qubits: list | QuantumRegister) -> None:
    """
    Decodes a 7-qubit Steane code block back to a single logical qubit (inverse of encoding).
    
    Utilizes symmetric slicing [::-1] and reversed target lists for a visual mirror-image 
    of the encoding process.

    Args:
        circuit (QuantumCircuit): The quantum circuit to append the decoding gates to.
        qubits (list | QuantumRegister): The 7 physical qubits forming the logical block.

    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    # Reverse order of controls, and reverse target lists for perfect visual symmetry
    circuit.cx(qubits[4], [qubits[1], qubits[2], qubits[3]])
    circuit.cx(qubits[5], [qubits[0], qubits[2], qubits[3]])
    circuit.cx(qubits[6], [qubits[0], qubits[1], qubits[3]])
    circuit.cx(qubits[0], qubits[1:3][::-1])
    
    circuit.h(qubits[4:7])


def _add_steane_z_syndrome_measurement(
    circuit: QuantumCircuit, 
    data_block: list | QuantumRegister, 
    ancilla_triplet: list | QuantumRegister, 
    syndrome_register: ClassicalRegister,
    reset_ancillas: bool = True
) -> None:
    """
    Measures the Z-stabilizers to detect X (bit-flip) errors.
    The parity checks are designed so that the 3-bit measurement outcome
    directly corresponds to the 1-based index of the erroneous qubit (1 to 7).

    Args:
        circuit (QuantumCircuit): The quantum circuit to append the gates to.
        data_block (list | QuantumRegister): The 7 physical qubits of the logical block.
        ancilla_triplet (list | QuantumRegister): The 3 ancilla qubits used for parity measurement.
        syndrome_register (ClassicalRegister): The 3-bit classical register to store the syndrome.
        reset_ancillas (bool): If True, resets the ancilla qubits after measurement.

    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    # Bit 0 (weight 4): qubits 0, 2, 4, 6
    # We can pass a list of specific target qubits directly
    circuit.cx([data_block[0], data_block[2], data_block[4], data_block[6]], ancilla_triplet[0])
    
    # Bit 1 (weight 4): qubits 1, 2, 5, 6
    circuit.cx([data_block[1], data_block[2], data_block[5], data_block[6]], ancilla_triplet[1])
    
    # Bit 2 (weight 4): qubits 3, 4, 5, 6 (can use standard slicing here)
    circuit.cx(data_block[3:7], ancilla_triplet[2])
    
    circuit.measure(ancilla_triplet, syndrome_register)
    
    if reset_ancillas:
        circuit.reset(ancilla_triplet)


def _add_steane_x_syndrome_measurement(
    circuit: QuantumCircuit, 
    data_block: list | QuantumRegister, 
    ancilla_triplet: list | QuantumRegister, 
    syndrome_register: ClassicalRegister,
    reset_ancillas: bool = True
) -> None:
    """
    Measures the X-stabilizers to detect Z (phase-flip) errors.
    Because Steane is a CSS code based on the Hamming code, the 
    connections are exactly identical to the Z-syndrome, just in the X-basis.

    Args:
        circuit (QuantumCircuit): The quantum circuit to append the gates to.
        data_block (list | QuantumRegister): The 7 physical qubits of the logical block.
        ancilla_triplet (list | QuantumRegister): The 3 ancilla qubits used for parity measurement.
        syndrome_register (ClassicalRegister): The 3-bit classical register to store the syndrome.
        reset_ancillas (bool): If True, resets the ancilla qubits after measurement.

    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    circuit.h(ancilla_triplet)
    
    # Bit 0 (weight 4): qubits 0, 2, 4, 6
    # We can pass a list of specific target qubits directly
    circuit.cx(ancilla_triplet[0], [data_block[0], data_block[2], data_block[4], data_block[6]])
    
    # Bit 1 (weight 4): qubits 1, 2, 5, 6
    circuit.cx(ancilla_triplet[1], [data_block[1], data_block[2], data_block[5], data_block[6]])
    
    # Bit 2 (weight 4): qubits 3, 4, 5, 6
    circuit.cx(ancilla_triplet[2], data_block[3:7])
    
    circuit.h(ancilla_triplet)
    circuit.measure(ancilla_triplet, syndrome_register)
    
    if reset_ancillas:
        circuit.reset(ancilla_triplet)


def _add_steane_correction(
    circuit: QuantumCircuit, 
    data_block: list | QuantumRegister, 
    syndrome_register: ClassicalRegister,
    error_type: str = 'X'
) -> None:
    """
    Applies the correction gate based on the 3-bit syndrome value.
    The Hamming parity check is mathematically aligned so that the 
    integer value of the syndrome (1-7) points directly to the qubit index (0-6).

    Args:
        circuit (QuantumCircuit): The quantum circuit to append the gates to.
        data_block (list | QuantumRegister): The 7 physical qubits of the logical block.
        syndrome_register (ClassicalRegister): The 3-bit classical register with the measurement result.
        error_type (str): Either 'X' (bit-flip) or 'Z' (phase-flip). Defaults to 'X'.

    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    gate = circuit.x if error_type == 'X' else circuit.z
    
    # Loop over all possible error syndromes (1 to 7)
    for syndrome_value in range(1, 8):
        with circuit.if_test((syndrome_register, syndrome_value)):
            gate(data_block[syndrome_value - 1])


# --- Bit-flip Repetition Logical Circuits ---
def generate_ghz_repetition_bit() -> QuantumCircuit:
    """
    Generates a 3-logical-qubit GHZ state protected by a distance-3 bit-flip repetition code.
    Utilizes ancilla reuse (only 2 ancillas total) with optimized mid-circuit resets.
    Includes final decoding to output exactly 3 logical bits.
    
    Returns:
        QuantumCircuit: The complete circuit including encoding, measurement, error correction, 
                        decoding, and final readout of the logical state.
    """
    data = QuantumRegister(9, name='data')
    ancilla = QuantumRegister(2, name='ancilla')
    
    syndrome_0 = ClassicalRegister(2, name='syndrome_0')
    syndrome_1 = ClassicalRegister(2, name='syndrome_1')
    syndrome_2 = ClassicalRegister(2, name='syndrome_2')
    # Readout is 3 bits instead of 9
    readout = ClassicalRegister(3, name='readout_logical')

    circuit = QuantumCircuit(data, ancilla, syndrome_0, syndrome_1, syndrome_2, readout)

    # Logical state preparation
    circuit.h(data[0])
    circuit.cx(data[0], [data[3], data[6]]) # Broadcast CNOT to other leaders
    
    for i in [0, 3, 6]:
        # Broadcast CNOT from leader to the rest of the block
        circuit.cx(data[i], data[i+1:i+3]) 
    circuit.barrier()

    # Sequential Syndrome Measurement & Active Error Correction
    _add_bit_flip_syndrome_measurement(circuit, data[0:3], ancilla, syndrome_0, reset_ancillas=True)
    _add_bit_flip_correction(circuit, data[0:3], syndrome_0)
    
    _add_bit_flip_syndrome_measurement(circuit, data[3:6], ancilla, syndrome_1, reset_ancillas=True)
    _add_bit_flip_correction(circuit, data[3:6], syndrome_1)
    
    _add_bit_flip_syndrome_measurement(circuit, data[6:9], ancilla, syndrome_2, reset_ancillas=False)
    _add_bit_flip_correction(circuit, data[6:9], syndrome_2)
    circuit.barrier()

    # Decoding (inverse of encoding)
    for i in [0, 3, 6]:
        # Applied in reverse order for perfect inversion
        circuit.cx(data[i], data[i+1:i+3][::-1])
        
    circuit.barrier()

    # Final readout
    # We only measure the leader qubits which now hold the full logical state
    circuit.measure([data[0], data[3], data[6]], readout)

    # Set a clear internal name for identification and QPY export
    circuit.name = 'ghz_repetition_bit'

    return circuit


def generate_teleportation_repetition_bit() -> QuantumCircuit:
    """
    Generates a parameterized logical teleportation circuit using a distance-3 bit-flip code.
    Alice teleportates an arbitrary state to Bob.
    Bob's readout is decoded to 1 logical bit.
    
    Returns:
        QuantumCircuit: The complete teleportation circuit including encoding, 
                        Bell measurement, classical feedback, and final validation readout.
    """
    theta = Parameter('theta')
    phi = Parameter('phi')
    lam = Parameter('lam')
    
    data = QuantumRegister(9, name='data')
    ancilla = QuantumRegister(2, name='ancilla')
    
    syndrome_bob = ClassicalRegister(2, name='syndrome_bob')
    
    # Alice must output 3 bits per block for transversal classical feedback
    readout_alice_state = ClassicalRegister(3, name='readout_alice_state') # logQ0
    readout_alice_bell = ClassicalRegister(3, name='readout_alice_bell')   # logQ1
    # Bob only outputs 1 decoded logical bit
    readout_bob = ClassicalRegister(1, name='readout_bob_logical')         # logQ2

    circuit = QuantumCircuit(data, ancilla, syndrome_bob, readout_alice_state, readout_alice_bell, readout_bob)

    # Alice's state preparation (logQ0)
    circuit.u(theta, phi, lam, data[0])
    circuit.cx(data[0], data[1:3])      
    circuit.barrier()

    # Logical Bell pair (Alice's logQ1 & Bob's logQ2)
    circuit.h(data[3])
    circuit.cx(data[3], [data[6], data[4], data[5]]) # Broadcast CNOTs
    circuit.cx(data[6], data[7:9])    
    circuit.barrier()

    # Bell measurement (Alice measures her two blocks)
    circuit.cx(data[0:3], data[3:6])    
    circuit.h(data[0:3])                
    circuit.barrier()
    
    circuit.measure(data[0:3], readout_alice_state)
    circuit.measure(data[3:6], readout_alice_bell)
    circuit.barrier()

    # QEC on Bob
    _add_bit_flip_syndrome_measurement(circuit, data[6:9], ancilla, syndrome_bob, reset_ancillas=False)    
    _add_bit_flip_correction(circuit, data[6:9], syndrome_bob)
    circuit.barrier()

    # Classical feedback (teleportation corrections)
    parity = _build_parity_expression(readout_alice_state[:])
        
    for qubit in data[6:9]:
        with circuit.if_test(parity):
            circuit.z(qubit)

    majority = _build_majority_expression(readout_alice_bell[:])

    for qubit in data[6:9]:
        with circuit.if_test(majority):
            circuit.x(qubit)
            
    circuit.barrier()

    # Decoding on Bob
    circuit.cx(data[6], [data[8], data[7]])
    circuit.barrier()
    
    # Validation and final readout
    # Invert the original random state to check if teleportation worked (should yield 0)
    circuit.u(theta, phi, lam, data[6]).inverse()
    
    # Measure only data[6] into the 1-bit register
    circuit.measure(data[6], readout_bob)

    # Set a clear internal name for identification and QPY export
    circuit.name = 'teleportation_repetition_bit'

    return circuit


# --- Phase-flip Repetition Logical Circuits ---
def generate_ghz_repetition_phase() -> QuantumCircuit:
    """
    Generates a 3-logical-qubit GHZ state protected by a distance-3 phase-flip repetition code.
    Includes final decoding to output exactly 3 logical bits.
    
    Returns:
        QuantumCircuit: The complete circuit including encoding, measurement, error correction, 
                        decoding, and final readout of the logical state.
    """
    data = QuantumRegister(9, name='data')
    ancilla = QuantumRegister(2, name='ancilla')
    
    syndrome_0 = ClassicalRegister(2, name='syndrome_0')
    syndrome_1 = ClassicalRegister(2, name='syndrome_1')
    syndrome_2 = ClassicalRegister(2, name='syndrome_2')
    # Readout is 3 bits
    readout = ClassicalRegister(3, name='readout_logical')

    circuit = QuantumCircuit(data, ancilla, syndrome_0, syndrome_1, syndrome_2, readout)

    # Logical state preparation
    circuit.h(data[0])
    circuit.cx(data[0], [data[3], data[6]]) # Broadcast CNOT to other leaders
    
    for i in [0, 3, 6]:
        # Broadcast CNOT from leader to the rest of the block
        circuit.cx(data[i], data[i+1:i+3]) 
    circuit.h(data) # Transversal H for phase-flip encoding
    circuit.barrier()

    # Sequential syndrome measurement and active error correction
    _add_phase_flip_syndrome_measurement(circuit, data[0:3], ancilla, syndrome_0, reset_ancillas=True)
    _add_phase_flip_correction(circuit, data[0:3], syndrome_0)
    
    _add_phase_flip_syndrome_measurement(circuit, data[3:6], ancilla, syndrome_1, reset_ancillas=True)
    _add_phase_flip_correction(circuit, data[3:6], syndrome_1)
    
    _add_phase_flip_syndrome_measurement(circuit, data[6:9], ancilla, syndrome_2, reset_ancillas=False)
    _add_phase_flip_correction(circuit, data[6:9], syndrome_2)
    circuit.barrier()

    # Decoding (inverse of encoding)
    circuit.h(data) # Reverse the transversal H gates
    for i in [0, 3, 6]:
        # Applied in reverse order for perfect inversion and visual symmetry
        circuit.cx(data[i], data[i+1:i+3][::-1]) 
    circuit.barrier()

    # Final readout
    # Measure only the leader qubits
    circuit.measure([data[0], data[3], data[6]], readout)

    # Set a clear internal name for identification and QPY export
    circuit.name = 'ghz_repetition_phase'

    return circuit


def generate_teleportation_repetition_phase() -> QuantumCircuit:
    """
    Generates a parameterized logical teleportation circuit using a distance-3 phase-flip code.
    Alice teleportates an arbitrary state to Bob.
    Bob's readout is decoded to 1 logical bit.
    
    Returns:
        QuantumCircuit: The complete teleportation circuit including encoding, 
                        Bell measurement, classical feedback, and final validation readout.
    """
    theta = Parameter('theta')
    phi = Parameter('phi')
    lam = Parameter('lam')
    
    data = QuantumRegister(9, name='data')
    ancilla = QuantumRegister(2, name='ancilla')
    syndrome_bob = ClassicalRegister(2, name='syndrome_bob')
    
    readout_alice_state = ClassicalRegister(3, name='readout_alice_state') # logQ0
    readout_alice_bell = ClassicalRegister(3, name='readout_alice_bell')   # logQ1
    readout_bob = ClassicalRegister(1, name='readout_bob_logical')         # logQ2

    circuit = QuantumCircuit(data, ancilla, syndrome_bob, readout_alice_state, readout_alice_bell, readout_bob)

    # Alice's state preparation (logQ0)
    circuit.u(theta, phi, lam, data[0]) 
    circuit.cx(data[0], data[1:3])
    circuit.h(data[0:3])
    circuit.barrier()

    # Logical Bell pair (Alice's logQ1 & Bob's logQ2)
    circuit.h(data[3])
    circuit.cx(data[3], [data[6], data[4], data[5]]) # Broadcast CNOTs
    circuit.cx(data[6], data[7:9])
    
    # Apply transversal H to put the shared pair into Phase-flip (X-basis)
    circuit.h(data[3:9]) 
    circuit.barrier()

    # Bell measurement (Alice measures her two blocks in X-basis)
    circuit.cx(data[3:6], data[0:3]) 
    circuit.h(data[3:6]) 
    circuit.barrier()
    
    circuit.measure(data[0:3], readout_alice_state)
    circuit.measure(data[3:6], readout_alice_bell)
    circuit.barrier()

    # QEC on Bob
    _add_phase_flip_syndrome_measurement(circuit, data[6:9], ancilla, syndrome_bob, reset_ancillas=False)    
    _add_phase_flip_correction(circuit, data[6:9], syndrome_bob)
    circuit.barrier()

    # Classical feedback (teleportation corrections)
    parity = _build_parity_expression(readout_alice_state[:])
        
    for qubit in data[6:9]:
        with circuit.if_test(parity):
            circuit.x(qubit)

    majority = _build_majority_expression(readout_alice_bell[:])

    for qubit in data[6:9]:
        with circuit.if_test(majority):
            circuit.z(qubit)
            
    circuit.barrier()
    
    # Decoding on Bob
    circuit.h(data[6:9]) 
    circuit.cx(data[6], [data[8], data[7]]) # Compact decoding for visual symmetry
    circuit.barrier()
    
    # Validation and final readout
    circuit.u(theta, phi, lam, data[6]).inverse()
    
    # Measure only data[6] into the 1-bit register
    circuit.measure(data[6], readout_bob)

    # Set a clear internal name for identification and QPY export
    circuit.name = 'teleportation_repetition_phase'

    return circuit


# --- Shor Logical Circuits ---
def generate_ghz_shor() -> QuantumCircuit:
    """
    Generates a 3-logical-qubit GHZ state protected by a 9-qubit Shor code.
    Utilizes intense ancilla reuse (only 2 ancillas for 27 data qubits!).
    Includes final decoding to output exactly 3 logical bits.
    
    Returns:
        QuantumCircuit: The complete GHZ circuit.
    """
    data = QuantumRegister(27, name='data')
    ancilla = QuantumRegister(2, name='ancilla')
    
    syndrome_z_0 = [ClassicalRegister(2, name=f'syndrome_z_0_{i}') for i in range(3)]
    syndrome_x_0 = ClassicalRegister(2, name='syndrome_x_0')
    
    syndrome_z_1 = [ClassicalRegister(2, name=f'syndrome_z_1_{i}') for i in range(3)]
    syndrome_x_1 = ClassicalRegister(2, name='syndrome_x_1')
    
    syndrome_z_2 = [ClassicalRegister(2, name=f'syndrome_z_2_{i}') for i in range(3)]
    syndrome_x_2 = ClassicalRegister(2, name='syndrome_x_2')
    
    readout = ClassicalRegister(3, name='readout_logical')

    registers = (
        [data, ancilla] 
        + syndrome_z_0 + [syndrome_x_0] 
        + syndrome_z_1 + [syndrome_x_1] 
        + syndrome_z_2 + [syndrome_x_2] 
        + [readout]
    )
    circuit = QuantumCircuit(*registers)

    # Logical state preparation
    # Physical GHZ on leader qubits
    circuit.h(data[0])
    circuit.cx(data[0], [data[9], data[18]]) # Broadcast

    # Encode all blocks using the helper function
    _shor_encode_block(circuit, data[0:9])
    _shor_encode_block(circuit, data[9:18])
    _shor_encode_block(circuit, data[18:27])
    circuit.barrier()

    # QEC operations
    # Block 0
    _add_shor_z_syndrome_measurement(circuit, data[0:9], ancilla, syndrome_z_0, reset_ancillas=True)
    _add_bit_flip_correction(circuit, data[0:3], syndrome_z_0[0])
    _add_bit_flip_correction(circuit, data[3:6], syndrome_z_0[1])
    _add_bit_flip_correction(circuit, data[6:9], syndrome_z_0[2])
    
    _add_shor_x_syndrome_measurement(circuit, data[0:9], ancilla, syndrome_x_0, reset_ancillas=True)
    _add_shor_phase_correction(circuit, data[0:9], syndrome_x_0)
    circuit.barrier()

    # Block 1
    _add_shor_z_syndrome_measurement(circuit, data[9:18], ancilla, syndrome_z_1, reset_ancillas=True)
    _add_bit_flip_correction(circuit, data[9:12], syndrome_z_1[0])
    _add_bit_flip_correction(circuit, data[12:15], syndrome_z_1[1])
    _add_bit_flip_correction(circuit, data[15:18], syndrome_z_1[2])
    
    _add_shor_x_syndrome_measurement(circuit, data[9:18], ancilla, syndrome_x_1, reset_ancillas=True)
    _add_shor_phase_correction(circuit, data[9:18], syndrome_x_1)
    circuit.barrier()

    # Block 2
    _add_shor_z_syndrome_measurement(circuit, data[18:27], ancilla, syndrome_z_2, reset_ancillas=True)
    _add_bit_flip_correction(circuit, data[18:21], syndrome_z_2[0])
    _add_bit_flip_correction(circuit, data[21:24], syndrome_z_2[1])
    _add_bit_flip_correction(circuit, data[24:27], syndrome_z_2[2])
    
    _add_shor_x_syndrome_measurement(circuit, data[18:27], ancilla, syndrome_x_2, reset_ancillas=False)
    _add_shor_phase_correction(circuit, data[18:27], syndrome_x_2)
    circuit.barrier()

    # Decoding (inverse of encoding)
    _shor_decode_block(circuit, data[0:9])
    _shor_decode_block(circuit, data[9:18])
    _shor_decode_block(circuit, data[18:27])
    circuit.barrier()

    # Final readout
    circuit.measure([data[0], data[9], data[18]], readout)

    # Set a clear internal name for identification and QPY export
    circuit.name = 'ghz_shor'

    return circuit


def generate_teleportation_shor() -> QuantumCircuit:
    """
    Generates a parameterized logical teleportation circuit using a 9-qubit Shor code.
    Alice teleportates an arbitrary state to Bob.
    Bob's readout is decoded to 1 logical bit.
    
    Returns:
        QuantumCircuit: The complete teleportation circuit.
    """
    theta = Parameter('theta')
    phi = Parameter('phi')
    lam = Parameter('lam')
    
    data = QuantumRegister(27, name='data')
    ancilla = QuantumRegister(2, name='ancilla')
    
    syndrome_z_bob = [ClassicalRegister(2, name=f'syndrome_z_bob_{i}') for i in range(3)]
    syndrome_x_bob = ClassicalRegister(2, name='syndrome_x_bob')
    
    readout_alice_state = ClassicalRegister(9, name='readout_alice_state') # logQ0
    readout_alice_bell = ClassicalRegister(9, name='readout_alice_bell')   # logQ1
    readout_bob = ClassicalRegister(1, name='readout_bob_logical')         # logQ2

    registers = (
        [data, ancilla] 
        + syndrome_z_bob 
        + [syndrome_x_bob, readout_alice_state, readout_alice_bell, readout_bob]
    )    
    circuit = QuantumCircuit(*registers)

    # Alice's state preparation (logQ0)
    circuit.u(theta, phi, lam, data[0])
    _shor_encode_block(circuit, data[0:9])
    circuit.barrier()
    
    # Logical Bell pair (Alice's logQ1 & Bob's logQ2)
    circuit.h(data[9])
    circuit.cx(data[9], data[18])

    _shor_encode_block(circuit, data[9:18])
    _shor_encode_block(circuit, data[18:27])
    circuit.barrier()
    
    # Bell measurement (Alice measures her two blocks)
    circuit.cx(data[0:9], data[9:18])
    circuit.h(data[0:9])
    circuit.barrier()
    
    circuit.measure(data[0:9], readout_alice_state)
    circuit.measure(data[9:18], readout_alice_bell)
    circuit.barrier()
    
    # QEC on Bob
    _add_shor_z_syndrome_measurement(circuit, data[18:27], ancilla, syndrome_z_bob, reset_ancillas=True)
    _add_bit_flip_correction(circuit, data[18:21], syndrome_z_bob[0])
    _add_bit_flip_correction(circuit, data[21:24], syndrome_z_bob[1])
    _add_bit_flip_correction(circuit, data[24:27], syndrome_z_bob[2])
    
    _add_shor_x_syndrome_measurement(circuit, data[18:27], ancilla, syndrome_x_bob, reset_ancillas=False) 
    _add_shor_phase_correction(circuit, data[18:27], syndrome_x_bob)
    circuit.barrier()
    
    # Classical feedback (teleportation corrections)
    # 1. Z-correction -> majority of parities
    parity0 = _build_parity_expression([readout_alice_state[0], readout_alice_state[1], readout_alice_state[2]])
    parity1 = _build_parity_expression([readout_alice_state[3], readout_alice_state[4], readout_alice_state[5]])
    parity2 = _build_parity_expression([readout_alice_state[6], readout_alice_state[7], readout_alice_state[8]])
    majority_for_z = _build_majority_expression([parity0, parity1, parity2])

    for qubit in data[18:27]:
        with circuit.if_test(majority_for_z):
            circuit.z(qubit)

    # 2. X-correction -> parity of majorities
    majority0 = _build_majority_expression([readout_alice_bell[0], readout_alice_bell[1], readout_alice_bell[2]])
    majority1 = _build_majority_expression([readout_alice_bell[3], readout_alice_bell[4], readout_alice_bell[5]])
    majority2 = _build_majority_expression([readout_alice_bell[6], readout_alice_bell[7], readout_alice_bell[8]])
    parity_for_x = _build_parity_expression([majority0, majority1, majority2])

    for qubit in data[18:27]:
        with circuit.if_test(parity_for_x):
            circuit.x(qubit)
            
    circuit.barrier()

    # Decoding on Bob
    _shor_decode_block(circuit, data[18:27])
    circuit.barrier()

    # Validation and final readout
    circuit.u(theta, phi, lam, data[18]).inverse()
    circuit.measure(data[18], readout_bob)

    # Set a clear internal name for identification and QPY export
    circuit.name = 'teleportation_shor'
    
    return circuit


# --- Steane Logical Circuits ---
def generate_ghz_steane() -> QuantumCircuit:
    """
    Generates a 3-logical-qubit GHZ state protected by the [[7,1,3]] Steane code.
    Utilizes 3 recycled ancillas for the entire 21 data qubit circuit.
    
    Returns:
        QuantumCircuit: The complete GHZ circuit including encoding, QEC, and decoding.
    """
    data = QuantumRegister(21, name='data')
    ancilla = QuantumRegister(3, name='ancilla') 
    
    syndrome_z_0 = ClassicalRegister(3, name='syndrome_z_0')
    syndrome_x_0 = ClassicalRegister(3, name='syndrome_x_0')
    
    syndrome_z_1 = ClassicalRegister(3, name='syndrome_z_1')
    syndrome_x_1 = ClassicalRegister(3, name='syndrome_x_1')
    
    syndrome_z_2 = ClassicalRegister(3, name='syndrome_z_2')
    syndrome_x_2 = ClassicalRegister(3, name='syndrome_x_2')
    
    readout = ClassicalRegister(3, name='readout_logical')

    registers = [data, ancilla, 
                 syndrome_z_0, syndrome_x_0, 
                 syndrome_z_1, syndrome_x_1, 
                 syndrome_z_2, syndrome_x_2, 
                 readout]
                 
    circuit = QuantumCircuit(*registers)

    # Logical state preparation
    circuit.h(data[0])
    circuit.cx(data[0], [data[7], data[14]]) # Physical GHZ on leaders

    _steane_encode_block(circuit, data[0:7])
    _steane_encode_block(circuit, data[7:14])
    _steane_encode_block(circuit, data[14:21])
    circuit.barrier()

    # QEC operations
    # Block 0 QEC
    _add_steane_z_syndrome_measurement(circuit, data[0:7], ancilla, syndrome_z_0, reset_ancillas=True)
    _add_steane_correction(circuit, data[0:7], syndrome_z_0, error_type='X')
    
    _add_steane_x_syndrome_measurement(circuit, data[0:7], ancilla, syndrome_x_0, reset_ancillas=True)
    _add_steane_correction(circuit, data[0:7], syndrome_x_0, error_type='Z')
    circuit.barrier()

    # Block 1 QEC
    _add_steane_z_syndrome_measurement(circuit, data[7:14], ancilla, syndrome_z_1, reset_ancillas=True)
    _add_steane_correction(circuit, data[7:14], syndrome_z_1, error_type='X')
    
    _add_steane_x_syndrome_measurement(circuit, data[7:14], ancilla, syndrome_x_1, reset_ancillas=True)
    _add_steane_correction(circuit, data[7:14], syndrome_x_1, error_type='Z')
    circuit.barrier()

    # Block 2 QEC
    _add_steane_z_syndrome_measurement(circuit, data[14:21], ancilla, syndrome_z_2, reset_ancillas=True)
    _add_steane_correction(circuit, data[14:21], syndrome_z_2, error_type='X')
    
    _add_steane_x_syndrome_measurement(circuit, data[14:21], ancilla, syndrome_x_2, reset_ancillas=False)
    _add_steane_correction(circuit, data[14:21], syndrome_x_2, error_type='Z')
    circuit.barrier()

    # Decoding (inverse of encoding)
    _steane_decode_block(circuit, data[0:7])
    _steane_decode_block(circuit, data[7:14])
    _steane_decode_block(circuit, data[14:21])
    circuit.barrier()

    # Final readout
    circuit.measure([data[0], data[7], data[14]], readout)

    # Set a clear internal name for identification and QPY export
    circuit.name = 'ghz_steane'

    return circuit


def generate_teleportation_steane() -> QuantumCircuit:
    """
    Generates a parameterized logical teleportation circuit using the [[7,1,3]] Steane code.
    Alice teleportates an arbitrary state to Bob.
    Bob's readout is decoded to 1 logical bit.
    
    Returns:
        QuantumCircuit: The complete teleportation circuit.
    """
    theta = Parameter('theta')
    phi = Parameter('phi')
    lam = Parameter('lam')
    
    data = QuantumRegister(21, name='data')
    ancilla = QuantumRegister(3, name='ancilla')
    
    syndrome_z_bob = ClassicalRegister(3, name='syndrome_z_bob')
    syndrome_x_bob = ClassicalRegister(3, name='syndrome_x_bob')
    
    readout_alice_state = ClassicalRegister(7, name='readout_alice_state') # logQ0
    readout_alice_bell = ClassicalRegister(7, name='readout_alice_bell')   # logQ1
    readout_bob = ClassicalRegister(1, name='readout_bob_logical')         # logQ2

    registers = [data, ancilla, 
                 syndrome_z_bob, syndrome_x_bob, 
                 readout_alice_state, readout_alice_bell, 
                 readout_bob]
    circuit = QuantumCircuit(*registers)

    # Alice's state preparation (logQ0)
    circuit.u(theta, phi, lam, data[0])
    _steane_encode_block(circuit, data[0:7])
    circuit.barrier()
    
    # Logical Bell pair (Alice's logQ1 & Bob's logQ2)
    circuit.h(data[7])
    circuit.cx(data[7], data[14])

    _steane_encode_block(circuit, data[7:14])
    _steane_encode_block(circuit, data[14:21])
    circuit.barrier()
    
    # Bell measurement (Alice measures her two blocks)
    circuit.cx(data[0:7], data[7:14]) # Transversal CNOT via slicing
    circuit.h(data[0:7])
    circuit.barrier()
    
    circuit.measure(data[0:7], readout_alice_state)
    circuit.measure(data[7:14], readout_alice_bell)
    circuit.barrier()
    
    # QEC on Bob
    _add_steane_z_syndrome_measurement(circuit, data[14:21], ancilla, syndrome_z_bob, reset_ancillas=True)
    _add_steane_correction(circuit, data[14:21], syndrome_z_bob, error_type='X')
    
    _add_steane_x_syndrome_measurement(circuit, data[14:21], ancilla, syndrome_x_bob, reset_ancillas=False)
    _add_steane_correction(circuit, data[14:21], syndrome_x_bob, error_type='Z')
    circuit.barrier()
    
    # Classical feedback (teleportation corrections)
    # Z-Correction -> parity of 7 bits
    parity_state = _build_n_bit_parity_expression(readout_alice_state[:])
    for qubit in data[14:21]:
        with circuit.if_test(parity_state):
            circuit.z(qubit) 

    # X-Correction -> parity of 7 bits
    parity_bell = _build_n_bit_parity_expression(readout_alice_bell[:])
    for qubit in data[14:21]:
        with circuit.if_test(parity_bell):
            circuit.x(qubit) 
            
    circuit.barrier()

    # Decoding on Bob (inverse of encoding)
    _steane_decode_block(circuit, data[14:21])
    circuit.barrier()

    # Validation and final readout
    circuit.u(theta, phi, lam, data[14]).inverse()
    circuit.measure(data[14], readout_bob)

    # Set a clear internal name for identification and QPY export
    circuit.name = 'teleportation_steane'
    
    return circuit