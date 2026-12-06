"""
Quantum Error Correction (QEC) Circuits.

This module provides a comprehensive suite of functions for generating logical
quantum circuits protected by Repetition (Bit-flip/Phase-flip) and Shor [[9,1,3]]
error correction codes.
It supports automated encoding, syndrome measurement, and active error correction
utilizing dynamic circuit instructions (classical feed-forward).
"""

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.circuit import Parameter
from qiskit.circuit.classical import expr


# --- Classical Logic Helpers ---
def _build_parity_expression(bits: list) -> expr.Expr:
    """
    Builds a Qiskit expression for the Parity (XOR) of an arbitrary number of classical bits.
    Iteratively chains bit_xor operations. Useful for classical feedback in teleportation.

    Args:
        bits (list): A list of classical bit references (e.g., from a ClassicalRegister).

    Returns:
        expr.Expr: The Qiskit logical expression representing the XOR of all input bits.
    """
    parity_expr = expr.lift(bits[0])
    for clbit in bits[1:]:
        parity_expr = expr.bit_xor(clbit, parity_expr)
    return parity_expr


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
    with circuit.if_test((syndrome_register, 1)):  # Syndrome 01 (error on qubit 0)
        circuit.x(data_block[0])
    with circuit.if_test((syndrome_register, 3)):  # Syndrome 11 (error on qubit 1)
        circuit.x(data_block[1])
    with circuit.if_test((syndrome_register, 2)):  # Syndrome 10 (error on qubit 2)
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
    Adds active correction logic (if_test) based on measured syndromes for distance d=3.
    Note: Phase errors are corrected using Z gates.

    Args:
        circuit (QuantumCircuit): The quantum circuit to append the correction gates to.
        data_block (list | QuantumRegister): The 3 physical qubits forming the logical block.
        syndrome_register (ClassicalRegister): The 2-bit classical register containing the measurement result.

    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    with circuit.if_test((syndrome_register, 1)):  # Syndrome 01 (error on qubit 0)
        circuit.z(data_block[0])
    with circuit.if_test((syndrome_register, 3)):  # Syndrome 11 (error on qubit 1)
        circuit.z(data_block[1])
    with circuit.if_test((syndrome_register, 2)):  # Syndrome 10 (error on qubit 2)
        circuit.z(data_block[2])


# --- Shor Error Correction Helpers ---
def _shor_encode_block(
    circuit: QuantumCircuit,
    qubits: list | QuantumRegister,
    entangle_outer: bool = False
) -> None:
    """
    Encodes a single logical qubit into a 9-qubit Shor code block.

    The encoding follows a nested structure:
        1. Outer layer: Optional CNOT chain (0->3->6) for non-|0> states, followed by H on leaders.
        2. Inner layer: 3-qubit bit-flip repetition code for each sub-block.

    Args:
        circuit (QuantumCircuit): The quantum circuit to append the encoding gates to.
        qubits (list | QuantumRegister): The 9 physical qubits forming the logical block.
        entangle_outer (bool): If True, applies CX(0,3) and CX(3,6) before Hadamards
                               (required for arbitrary or |+> states, unnecessary for |0>).

    Returns:
        None: The function modifies the given QuantumCircuit in place.
    """
    # Phase-flip encoding (outer layer)
    if entangle_outer:
        circuit.cx(qubits[0], qubits[3])
        circuit.cx(qubits[3], qubits[6])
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
        circuit.cx(qubits[i], qubits[i+1:i+3][::-1])

    # Inverse of phase-flip encoding (outer layer)
    circuit.h(qubits[0:7:3])
    circuit.cx(qubits[3], qubits[6])
    circuit.cx(qubits[0], qubits[3])


def _add_shor_z_syndrome_measurement(
    circuit: QuantumCircuit,
    data_block: list | QuantumRegister,
    ancilla_pair: list | QuantumRegister,
    syndrome_z_registers: list,
    reset_ancillas: bool = True
) -> None:
    """
    Measures the three Z-syndromes (bit-flip checks) for the 9-qubit Shor block.
    Reuses the base bit-flip measurement function three times.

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
    circuit.cx(ancilla_pair[0], data_block[0:6])

    # Ancilla 1 targets sub-blocks 1 and 2 (qubits 3-8)
    circuit.cx(ancilla_pair[1], data_block[3:9])

    circuit.h(ancilla_pair)
    circuit.measure(ancilla_pair, syndrome_x_register)

    if reset_ancillas:
        circuit.reset(ancilla_pair)


# --- Bit-flip Repetition Logical Circuits ---
def generate_ghz_repetition_bit() -> QuantumCircuit:
    """
    Generates a 3-logical-qubit GHZ state protected by a distance-3 bit-flip repetition code.
    Utilizes ancilla reuse (only 2 ancillas total) with optimized mid-circuit resets.

    Returns:
        QuantumCircuit: The complete circuit including encoding, syndrome measurement,
                        active error correction, and final readout of all data qubits.
    """
    data = QuantumRegister(9, name='data')
    ancilla = QuantumRegister(2, name='ancilla')

    syndrome_0 = ClassicalRegister(2, name='syndrome_0')
    syndrome_1 = ClassicalRegister(2, name='syndrome_1')
    syndrome_2 = ClassicalRegister(2, name='syndrome_2')
    readout = ClassicalRegister(9, name='readout_logical')

    circuit = QuantumCircuit(data, ancilla, syndrome_0, syndrome_1, syndrome_2, readout)

    # Logical state preparation
    circuit.h(data[0])
    circuit.cx(data[0], [data[1], data[2]])
    circuit.barrier()

    # Transversal CNOTs to entangle the remaining logical blocks
    circuit.cx(data[0:6], data[3:9])
    circuit.barrier()

    # Sequential Syndrome Measurement & Active Error Correction
    _add_bit_flip_syndrome_measurement(circuit, data[0:3], ancilla, syndrome_0, reset_ancillas=True)
    _add_bit_flip_correction(circuit, data[0:3], syndrome_0)

    _add_bit_flip_syndrome_measurement(circuit, data[3:6], ancilla, syndrome_1, reset_ancillas=True)
    _add_bit_flip_correction(circuit, data[3:6], syndrome_1)

    _add_bit_flip_syndrome_measurement(circuit, data[6:9], ancilla, syndrome_2, reset_ancillas=False)
    _add_bit_flip_correction(circuit, data[6:9], syndrome_2)
    circuit.barrier()

    # Final readout
    circuit.measure(data, readout)

    circuit.name = 'ghz_repetition_bit'

    return circuit


def generate_teleportation_repetition_bit() -> QuantumCircuit:
    """
    Generates a parameterized logical teleportation circuit using a distance-3 bit-flip code.
    Alice teleports an arbitrary state to Bob.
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
    readout_alice_state = ClassicalRegister(3, name='readout_alice_state')  # logQ0
    readout_alice_bell = ClassicalRegister(3, name='readout_alice_bell')    # logQ1
    # Bob only outputs 1 decoded logical bit
    readout_bob = ClassicalRegister(1, name='readout_bob_logical')          # logQ2

    circuit = QuantumCircuit(data, ancilla, syndrome_bob, readout_alice_state, readout_alice_bell, readout_bob)

    # Alice's state preparation (logQ0)
    circuit.u(theta, phi, lam, data[0])
    circuit.cx(data[0], data[1:3])

    # Logical Bell pair (Alice's logQ1 & Bob's logQ2)
    circuit.h(data[3])
    circuit.cx(data[3], [data[4], data[5]])
    circuit.barrier()

    circuit.cx(data[3:6], data[6:9])

    # Bell measurement (Alice measures her two blocks)
    circuit.cx(data[0:3], data[3:6])
    circuit.h(data[0:3])
    circuit.barrier()

    circuit.measure(data[0:3], readout_alice_state)
    circuit.measure(data[3:6], readout_alice_bell)

    # Classical feedback (teleportation corrections)
    majority = _build_majority_expression(readout_alice_bell[:])
    parity = _build_parity_expression(readout_alice_state[:])

    for qubit in data[6:9]:
        with circuit.if_test(majority):
            circuit.x(qubit)
    with circuit.if_test(parity):
        circuit.z(data[6])
    circuit.barrier()

    # QEC on Bob
    _add_bit_flip_syndrome_measurement(circuit, data[6:9], ancilla, syndrome_bob, reset_ancillas=False)
    _add_bit_flip_correction(circuit, data[6:9], syndrome_bob)
    circuit.barrier()

    # Decoding on Bob
    circuit.cx(data[6], [data[8], data[7]])

    # Validation and final readout
    # Invert the original random state to check if teleportation worked (should yield 0)
    circuit.u(theta, phi, lam, data[6]).inverse()

    # Measure only data[6] into the 1-bit register
    circuit.measure(data[6], readout_bob)

    circuit.name = 'teleportation_repetition_bit'

    return circuit


# --- Phase-flip Repetition Logical Circuits ---
def generate_ghz_repetition_phase() -> QuantumCircuit:
    """
    Generates a 3-logical-qubit GHZ state protected by a distance-3 phase-flip repetition code.

    Returns:
        QuantumCircuit: The complete circuit including encoding, syndrome measurement,
                        active error correction, X-basis rotation, and final readout.
    """
    data = QuantumRegister(9, name='data')
    ancilla = QuantumRegister(2, name='ancilla')

    syndrome_0 = ClassicalRegister(2, name='syndrome_0')
    syndrome_1 = ClassicalRegister(2, name='syndrome_1')
    syndrome_2 = ClassicalRegister(2, name='syndrome_2')
    readout = ClassicalRegister(9, name='readout_logical')

    circuit = QuantumCircuit(data, ancilla, syndrome_0, syndrome_1, syndrome_2, readout)

    # Logical state preparation
    circuit.h(data[0])
    circuit.cx(data[0], [data[1], data[2]])
    circuit.h(data)
    circuit.barrier()

    # Transversal CNOTs in X-basis (reversed direction)
    circuit.cx(data[3:9], data[0:6])
    circuit.barrier()

    # Sequential syndrome measurement and active error correction
    _add_phase_flip_syndrome_measurement(circuit, data[0:3], ancilla, syndrome_0, reset_ancillas=True)
    _add_phase_flip_correction(circuit, data[0:3], syndrome_0)

    _add_phase_flip_syndrome_measurement(circuit, data[3:6], ancilla, syndrome_1, reset_ancillas=True)
    _add_phase_flip_correction(circuit, data[3:6], syndrome_1)

    _add_phase_flip_syndrome_measurement(circuit, data[6:9], ancilla, syndrome_2, reset_ancillas=False)
    _add_phase_flip_correction(circuit, data[6:9], syndrome_2)
    circuit.barrier()

    # Basis rotation & final readout
    circuit.h(data)
    circuit.measure(data, readout)

    circuit.name = 'ghz_repetition_phase'

    return circuit


def generate_teleportation_repetition_phase() -> QuantumCircuit:
    """
    Generates a parameterized logical teleportation circuit using a distance-3 phase-flip code.
    Alice teleports an arbitrary state to Bob.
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

    readout_alice_state = ClassicalRegister(3, name='readout_alice_state')  # logQ0
    readout_alice_bell = ClassicalRegister(3, name='readout_alice_bell')    # logQ1
    readout_bob = ClassicalRegister(1, name='readout_bob_logical')          # logQ2

    circuit = QuantumCircuit(data, ancilla, syndrome_bob, readout_alice_state, readout_alice_bell, readout_bob)

    # Alice's state preparation (logQ0)
    circuit.u(theta, phi, lam, data[0])
    circuit.cx(data[0], data[1:3])

    # Logical Bell pair (Alice's logQ1 & Bob's logQ2)
    circuit.h(data[3])
    circuit.cx(data[3], [data[4], data[5]])
    circuit.h(data)
    circuit.barrier()

    # Entangle the shared Bell pair in X-basis
    circuit.cx(data[6:9], data[3:6])

    # Bell measurement (Alice measures her two blocks in X-basis)
    circuit.cx(data[3:6], data[0:3])
    circuit.h(data[3:6])
    circuit.barrier()

    circuit.measure(data[0:3], readout_alice_state)
    circuit.measure(data[3:6], readout_alice_bell)

    # Classical feedback (teleportation corrections)
    majority = _build_majority_expression(readout_alice_bell[:])
    parity = _build_parity_expression(readout_alice_state[:])

    for qubit in data[6:9]:
        with circuit.if_test(majority):
            circuit.z(qubit)
    with circuit.if_test(parity):
        circuit.x(data[6])
    circuit.barrier()

    # QEC on Bob
    _add_phase_flip_syndrome_measurement(circuit, data[6:9], ancilla, syndrome_bob, reset_ancillas=False)
    _add_phase_flip_correction(circuit, data[6:9], syndrome_bob)
    circuit.barrier()

    # Decoding on Bob
    circuit.h(data[6:9])
    circuit.cx(data[6], [data[8], data[7]])

    # Validation and final readout
    circuit.u(theta, phi, lam, data[6]).inverse()
    circuit.measure(data[6], readout_bob)

    circuit.name = 'teleportation_repetition_phase'

    return circuit


# --- Shor Logical Circuits ---
def generate_ghz_shor() -> QuantumCircuit:
    """
    Generates a 3-logical-qubit GHZ state protected by a 9-qubit Shor code.
    Utilizes intense ancilla reuse (only 2 ancillas for 27 data qubits).

    Returns:
        QuantumCircuit: The complete GHZ circuit including encoding, syndrome measurement,
                        active error correction, X-basis rotation, and final readout.
    """
    data = QuantumRegister(27, name='data')
    ancilla = QuantumRegister(2, name='ancilla')

    # Naming: syndrome_<stabilizer_basis>_<logical_qubit>[_<subblock>]
    syndrome_z_0 = [ClassicalRegister(2, name=f'syndrome_z_0_{i}') for i in range(3)]
    syndrome_x_0 = ClassicalRegister(2, name='syndrome_x_0')

    syndrome_z_1 = [ClassicalRegister(2, name=f'syndrome_z_1_{i}') for i in range(3)]
    syndrome_x_1 = ClassicalRegister(2, name='syndrome_x_1')

    syndrome_z_2 = [ClassicalRegister(2, name=f'syndrome_z_2_{i}') for i in range(3)]
    syndrome_x_2 = ClassicalRegister(2, name='syndrome_x_2')

    readout = ClassicalRegister(27, name='readout_logical')

    registers = (
        [data, ancilla]
        + syndrome_z_0 + [syndrome_x_0]
        + syndrome_z_1 + [syndrome_x_1]
        + syndrome_z_2 + [syndrome_x_2]
        + [readout]
    )
    circuit = QuantumCircuit(*registers)

    # Logical state preparation (|0_L> -> |+_L> on block 0, |0_L> on blocks 1 and 2)
    circuit.h(data[0])
    _shor_encode_block(circuit, data[0:9], entangle_outer=True)
    _shor_encode_block(circuit, data[9:18], entangle_outer=False)
    _shor_encode_block(circuit, data[18:27], entangle_outer=False)
    circuit.barrier()

    # Logical CNOTs: 0_L -> 1_L and 1_L -> 2_L (reversed direction for Shor code)
    circuit.cx(data[9:27], data[0:18])
    circuit.barrier()

    # QEC operations
    # Block 0
    _add_shor_z_syndrome_measurement(circuit, data[0:9], ancilla, syndrome_z_0, reset_ancillas=True)
    _add_bit_flip_correction(circuit, data[0:3], syndrome_z_0[0])
    _add_bit_flip_correction(circuit, data[3:6], syndrome_z_0[1])
    _add_bit_flip_correction(circuit, data[6:9], syndrome_z_0[2])

    _add_shor_x_syndrome_measurement(circuit, data[0:9], ancilla, syndrome_x_0, reset_ancillas=True)
    _add_phase_flip_correction(circuit, data[0:7:3], syndrome_x_0)
    circuit.barrier()

    # Block 1
    _add_shor_z_syndrome_measurement(circuit, data[9:18], ancilla, syndrome_z_1, reset_ancillas=True)
    _add_bit_flip_correction(circuit, data[9:12], syndrome_z_1[0])
    _add_bit_flip_correction(circuit, data[12:15], syndrome_z_1[1])
    _add_bit_flip_correction(circuit, data[15:18], syndrome_z_1[2])

    _add_shor_x_syndrome_measurement(circuit, data[9:18], ancilla, syndrome_x_1, reset_ancillas=True)
    _add_phase_flip_correction(circuit, data[9:16:3], syndrome_x_1)
    circuit.barrier()

    # Block 2
    _add_shor_z_syndrome_measurement(circuit, data[18:27], ancilla, syndrome_z_2, reset_ancillas=True)
    _add_bit_flip_correction(circuit, data[18:21], syndrome_z_2[0])
    _add_bit_flip_correction(circuit, data[21:24], syndrome_z_2[1])
    _add_bit_flip_correction(circuit, data[24:27], syndrome_z_2[2])

    _add_shor_x_syndrome_measurement(circuit, data[18:27], ancilla, syndrome_x_2, reset_ancillas=False)
    _add_phase_flip_correction(circuit, data[18:25:3], syndrome_x_2)
    circuit.barrier()

    # Basis rotation & final readout
    circuit.h(data)
    circuit.measure(data, readout)

    circuit.name = 'ghz_shor'

    return circuit


def generate_teleportation_shor() -> QuantumCircuit:
    """
    Generates a parameterized logical teleportation circuit using a 9-qubit Shor code.
    Alice teleports an arbitrary state to Bob.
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

    readout_alice_state = ClassicalRegister(9, name='readout_alice_state')  # logQ0
    readout_alice_bell = ClassicalRegister(9, name='readout_alice_bell')    # logQ1
    readout_bob = ClassicalRegister(1, name='readout_bob_logical')          # logQ2

    registers = (
        [data, ancilla]
        + syndrome_z_bob
        + [syndrome_x_bob, readout_alice_state, readout_alice_bell, readout_bob]
    )
    circuit = QuantumCircuit(*registers)

    # Alice's state preparation (logQ0) and Bell pair initialization (logQ1)
    circuit.u(theta, phi, lam, data[0])
    circuit.h(data[9])

    _shor_encode_block(circuit, data[0:9], entangle_outer=True)
    _shor_encode_block(circuit, data[9:18], entangle_outer=True)
    _shor_encode_block(circuit, data[18:27], entangle_outer=False)
    circuit.barrier()

    # Logical Bell pair (Alice's logQ1 & Bob's logQ2)
    circuit.cx(data[18:27], data[9:18])

    # Bell measurement (Alice measures her two blocks)
    circuit.cx(data[9:18], data[0:9])
    circuit.h(data[9:18])
    circuit.barrier()

    circuit.measure(data[0:9], readout_alice_state)
    circuit.measure(data[9:18], readout_alice_bell)

    # Classical feedback (teleportation corrections)
    # Classical feedback (teleportation corrections)
    parity_0 = _build_parity_expression(readout_alice_bell[0:3])
    parity_1 = _build_parity_expression(readout_alice_bell[3:6])
    parity_2 = _build_parity_expression(readout_alice_bell[6:9])
    majority = _build_majority_expression([parity_0, parity_1, parity_2])
    parity = _build_parity_expression(readout_alice_state[:])

    for qubit in [data[18], data[21], data[24]]:  # Logical X (one Z per sub-block)
        with circuit.if_test(majority):
            circuit.z(qubit)
    for qubit in data[18:21]:  # Logical Z (X^3 on one sub-block)
        with circuit.if_test(parity):
            circuit.x(qubit)
    circuit.barrier()

    # QEC on Bob
    _add_shor_z_syndrome_measurement(circuit, data[18:27], ancilla, syndrome_z_bob, reset_ancillas=True)
    _add_bit_flip_correction(circuit, data[18:21], syndrome_z_bob[0])
    _add_bit_flip_correction(circuit, data[21:24], syndrome_z_bob[1])
    _add_bit_flip_correction(circuit, data[24:27], syndrome_z_bob[2])

    _add_shor_x_syndrome_measurement(circuit, data[18:27], ancilla, syndrome_x_bob, reset_ancillas=False)
    _add_phase_flip_correction(circuit, data[18:25:3], syndrome_x_bob)
    circuit.barrier()

    # Decoding on Bob
    _shor_decode_block(circuit, data[18:27])

    # Validation and final readout
    circuit.u(theta, phi, lam, data[18]).inverse()
    circuit.measure(data[18], readout_bob)

    circuit.name = 'teleportation_shor'

    return circuit