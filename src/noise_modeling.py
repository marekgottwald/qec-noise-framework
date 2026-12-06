"""
Quantum Noise Modeling Environment.

This module provides the NoiseExperiment class, which combines transpiled 
quantum circuits with harvested hardware calibration data. It handles the 
injection of feedback latencies, dynamic circuit scheduling, and the 
construction of highly customizable, scalable noise models for AerSimulator.
"""

from __future__ import annotations

import os
import json

from qiskit import QuantumCircuit, qpy
from qiskit.circuit import Delay, IfElseOp
from qiskit.transpiler import InstructionDurations, PassManager
from qiskit_aer.noise import (
    NoiseModel,
    ReadoutError,
    RelaxationNoisePass,
    depolarizing_error,
    thermal_relaxation_error
)
from qiskit_ibm_runtime.transpiler.passes.scheduling import ALAPScheduleAnalysis, PadDelay


class NoiseExperiment:
    """
    Manages a quantum noise experiment scenario by bridging a transpiled circuit
    with hardware-specific calibration data.
    """

    # --- Initialization & State Management ---
    @classmethod
    def from_files(cls, json_path: str, qpy_path: str, circuit_name: str,
                   feedback_latency: float = 0.0, name: str = None) -> 'NoiseExperiment':
        """
        Factory method to create a NoiseExperiment instance directly from saved data files.
        
        This method loads the extracted metadata JSON and searches the accompanying QPY 
        file for a specific transpiled circuit by its name.

        Args:
            json_path (str): Path to the JSON metadata file created by data harvesting.
            qpy_path (str): Path to the QPY file containing one or more saved circuits.
            circuit_name (str): The specific name of the circuit to load (e.g., ghz_shor).
            feedback_latency (float): Classical feedback latency (delay) in seconds (e.g., 160e-9 for IBM).
                                      Defaults to 0.0.
            name (str, optional): Custom name for the experiment instance. 
                                  If None, it is derived automatically. Defaults to None.

        Returns:
            NoiseExperiment: A new initialized instance of the experiment.

        Raises:
            FileNotFoundError: If the specified JSON or QPY paths do not exist.
            ValueError: If the requested circuit is not found in the QPY file.
        """
        # Fail fast: Validate file paths before attempting to read
        if not os.path.exists(json_path):
            raise FileNotFoundError(f"Hardware calibration data not found at '{json_path}'")
        if not os.path.exists(qpy_path):
            raise FileNotFoundError(f"Transpiled circuits file not found at '{qpy_path}'")

        # Load calibration data from JSON
        with open(json_path, 'r') as f:
            data = json.load(f)
        
        # Load transpiled circuits from QPY
        with open(qpy_path, 'rb') as f:
            loaded_circuits = qpy.load(f)

        # Search for the target circuit
        circuit = None
        for loaded_circuit in loaded_circuits:
            if loaded_circuit.name == circuit_name:
                circuit = loaded_circuit
                break
        
        # Safety verification for circuit existence
        if circuit is None:
            available_names = [c.name for c in loaded_circuits]
            raise ValueError(
                f"Circuit '{circuit_name}' not found in {qpy_path}. "
                f"Available circuits: {', '.join(available_names)}"
            )

        # Initialize and return the class instance
        return cls(circuit=circuit, data=data, feedback_latency=feedback_latency, name=name)
    
    def __init__(self, circuit: QuantumCircuit, data: dict, feedback_latency: float = 0.0, name: str = None):
        """
        Initializes the noise experiment scenario.

        Args:
            circuit (QuantumCircuit): The mapped and pruned quantum circuit.
            data (dict): Dictionary extracted via hardware harvesters (IBM, IQM, IonQ).
            feedback_latency (float): Classical feedback latency (delay) in seconds applied before dynamic 
                                      if_else instructions (in seconds). Defaults to 0.0.
            name (str, optional): Custom identifier for the experiment. Defaults to None.
        """
        # State management
        # Create a protected backup of the original circuit to allow resetting
        self._original_circuit = circuit.copy()
        # Initialize the working circuit as an independent copy
        self.circuit = self._original_circuit.copy()
        
        self.data = data
            
        # Hardware topology and shortcuts
        self.basis_gates = self.data['basis_gates']
        self.backend_name = self.data['backend_name']
        # For systems without native dt (like IonQ), we provide a 1ns virtual resolution
        self.dt = self.data['dt'] if self.data['dt'] is not None else 1e-9
        self.properties = self.data['properties']
        self.provider = self.data['provider']
        
        # Routing and layout mapping
        # Optimize coupling map into a set of tuples for O(1) ultra-fast lookups
        self.coupling_map = {tuple(edge) for edge in self.data['coupling_map']}
        self.layout = {int(v): p for v, p in self.data['layouts'][self.circuit.name].items()}
        # Reverse lookup to easily find virtual qubits from physical edges
        self.inverse_layout = {p: v for v, p in self.layout.items()}

        # Global experiment properties
        self.feedback_latency = feedback_latency

        # Active topology
        # Precompute active physical qubits and edges used by this specific circuit
        self.active_physical_qubits = list(self.layout.values())
        self.active_physical_edges = [
            list(edge) for edge in self.coupling_map 
            if edge[0] in self.active_physical_qubits and edge[1] in self.active_physical_qubits
        ]

        # Dynamic reset timing
        # Calculated once upon initialization to maintain state consistency
        self.reset_lengths = self._calculate_reset_lengths()

        # Naming logic
        # Fallback to {provider}_{circuit_name} if no custom name is provided
        self.name = name if name else f"{self.provider}_{self.circuit.name}"


    # --- Timing & Circuit Scheduling ---
    def _calculate_reset_lengths(self) -> list[float]:
        """
        Dynamically calculates active reset lengths for all physical qubits.
        Formula: Readout time + classical feedback latency + 1Q correction gate time.
        
        Returns:
            list[float]: Calculated reset durations for each physical qubit.

        Raises:
            ValueError: If the current provider is not supported for active reset calculation.
        """
        # Local variable aliasing
        gate_lengths = self.properties['gate_lengths']
        provider = self.provider
        readout_lengths = self.properties['readout_lengths']
        
        reset_lengths = []

        for qubit in range(self.data['num_qubits']):
            qubit_str = str([qubit])
            readout_time = readout_lengths[qubit]
            
            # Determine the 1Q gate duration based on the provider.
            # Direct indexing is used to strictly enforce data consistency (fail fast).
            if provider == 'ibm':
                correction_time = gate_lengths['x'][qubit_str]
            elif provider == 'ionq':
                correction_time = gate_lengths['gpi'][qubit_str]
            elif provider == 'iqm':
                correction_time = gate_lengths['r'][qubit_str]
            else:
                raise ValueError(f"Unsupported provider '{provider}' for active reset calculation.")

            reset_time = readout_time + self.feedback_latency + correction_time
            reset_lengths.append(reset_time)
            
        return reset_lengths

    def _build_instruction_durations(self) -> InstructionDurations:
        """
        Dynamically builds InstructionDurations only for the qubits and 
        links actively used in the mapped circuit.

        Returns:
            InstructionDurations: An object populated with gate and instruction durations 
                                  mapped to the virtual circuit indices, required by the 
                                  scheduling passes (e.g., ALAP).
        """
        # Local variable aliasing
        active_physical_edges = self.active_physical_edges
        active_physical_qubits = self.active_physical_qubits
        layout = self.layout
        inverse_layout = self.inverse_layout
        provider = self.provider
        reset_lengths = self.reset_lengths
        
        gate_lengths = self.properties['gate_lengths']
        readout_lengths = self.properties['readout_lengths']
        
        durations_list = []

        # Safe lookup keys for JSON data (which strictly uses physical indices)
        physical_qubit0_str = str([active_physical_qubits[0]])
        physical_edge0_str = str(active_physical_edges[0]) if active_physical_edges else None
        
        # Extract durations for 1Q and 2Q gates
        for gate_name, qubits_dict in gate_lengths.items():  

            # Look up 1Q gates
            if physical_qubit0_str in qubits_dict:
                for virtual_qubit, physical_qubit in layout.items():
                    duration = qubits_dict[str([physical_qubit])]
                    durations_list.append((gate_name, [virtual_qubit], duration, 's'))
            
            # Look up 2Q gates
            elif physical_edge0_str and physical_edge0_str in qubits_dict:
                for edge in active_physical_edges:
                    duration = qubits_dict[str(edge)]
                    
                    # Map physical edge back to virtual edge for the scheduler
                    virtual_edge = [
                        inverse_layout[edge[0]], 
                        inverse_layout[edge[1]]
                    ]
                    durations_list.append((gate_name, virtual_edge, duration, 's'))

        # Extract durations for measurement, reset, and virtual instructions
        for virtual_qubit, physical_qubit in layout.items():
            # Physical instructions (lookup by physical, store by virtual)
            durations_list.append(('measure', [virtual_qubit], readout_lengths[physical_qubit], 's'))
            durations_list.append(('reset', [virtual_qubit], reset_lengths[physical_qubit], 's'))

            if provider == 'ibm':
                durations_list.append(('id', [virtual_qubit], 0.0, 's'))
                durations_list.append(('rz', [virtual_qubit], 0.0, 's'))
            
            if provider == 'iqm':
                durations_list.append(('id', [virtual_qubit], 0.0, 's'))
            
            durations_list.append(('barrier', [virtual_qubit], 0.0, 's'))

        # Return the InstructionDurations object with system dt
        return InstructionDurations(durations_list, dt=self.dt)
    
    def apply_delays(self) -> None:
        """
        Injects feedback latency (via delay gates) before dynamic if_else instructions and
        schedules the circuit by padding all idle periods with standard delay instructions.
        
        Returns:
            None: This method modifies the instance's circuit attribute in-place.
        """
        # Local variable aliasing
        feedback_latency = self.feedback_latency

        # Inject classical feedback latency
        if feedback_latency > 0 and 'if_else' in self.circuit.count_ops():
            def _recursive_insertion(circuit_segment: QuantumCircuit) -> QuantumCircuit:
                latent_circuit = circuit_segment.copy_empty_like()
                
                for instruction in circuit_segment.data:
                    instruction_name = instruction.name
                    operation = instruction.operation
                    qubits = instruction.qubits
                    clbits = instruction.clbits
                    
                    if instruction_name == 'if_else':
                        latent_circuit.delay(feedback_latency, qubits, unit='s')
                        
                        true_body = _recursive_insertion(operation.params[0])
                        false_body = _recursive_insertion(operation.params[1]) if operation.params[1] else None
                        
                        if_else = IfElseOp(operation.condition, true_body, false_body)
                        latent_circuit.append(if_else, qubits, clbits)
                    else:
                        latent_circuit.append(instruction)
                
                return latent_circuit

            self.circuit = _recursive_insertion(self.circuit)

        # Build optimized instruction durations
        durations = self._build_instruction_durations()

        # Apply the scheduling pass manager
        pass_manager = PassManager([
            ALAPScheduleAnalysis(durations=durations), 
            PadDelay(durations=durations)
        ])

        # Execute scheduling in-place
        self.circuit = pass_manager.run(self.circuit)

    def reset(self) -> None:
        """
        Reverts the circuit to its original state (e.g., removes applied latency).

        Returns:
            None: This method modifies the instance's circuit attribute in-place.
        """
        # We must use .copy() here to avoid binding the original to the working version
        self.circuit = self._original_circuit.copy()


    # --- Thermal Relaxation Channel ---
    @staticmethod
    def _scale_thermal_times(t1: float, t2: float, thermal_factor: float) -> tuple[float, float]:
        """
        Scales T1 and T2 times according to the given thermal relaxation factor,
        enforcing the physical boundary constraint (T2 <= 2 * T1).
        
        Args:
            t1 (float): Original T1 relaxation time.
            t2 (float): Original T2 dephasing time.
            thermal_factor (float): Scaling factor (must be > 0).
            
        Returns:
            tuple[float, float]: A tuple containing the scaled (t1_scaled, t2_scaled).
        """
        t1_scaled = t1 / thermal_factor if t1 else 0
        t2_scaled = min(t2 / thermal_factor, 2 * t1_scaled) if t2 else 0
        return t1_scaled, t2_scaled
    
    def build_relaxation_pass(self, thermal_factor: float = 1.0) -> RelaxationNoisePass | None:
        r"""
        Constructs a RelaxationNoisePass tailored to the circuit's layout and scaled thermal times.

        This pass automatically injects correctly calibrated thermal relaxation errors into all 
        delay instructions within the circuit, accounting for the physical-to-virtual qubit mapping.

        Args:
            thermal_factor (float): Scaling factor for T1 and T2 times. Defaults to 1.0.
                                    - 1.0 = Default backend noise.
                                    - \>1.0 = Increased noise (shorter coherence times).
                                    - <1.0 = Reduced noise (longer coherence times).
                                    - 0.0 = Thermal relaxation disabled.

        Returns:
            RelaxationNoisePass | None: The configured transpiler pass, or None if thermal factor is <= 0.
        """
        if thermal_factor <= 0:
            return None

        # Local variable aliasing
        layout = self.layout
        t1s = self.properties['t1s']
        t2s = self.properties['t2s']

        t1s_scaled = [0.0] * len(layout)
        t2s_scaled = [0.0] * len(layout)

        # Map physical T1/T2 properties to the contiguous virtual circuit indices.
        for virtual_qubit, physical_qubit in layout.items():
            t1_scaled, t2_scaled = self._scale_thermal_times(
                t1s[physical_qubit], 
                t2s[physical_qubit], 
                thermal_factor
            )
            t1s_scaled[virtual_qubit] = t1_scaled
            t2s_scaled[virtual_qubit] = t2_scaled

        # Construct the transpiler pass targeting only delay instructions
        relaxation_pass = RelaxationNoisePass(
            t1s=t1s_scaled,
            t2s=t2s_scaled,
            dt=self.dt,
            op_types=Delay 
        )

        return relaxation_pass

    # --- Scalable Noise Model Construction ---
    def build_noise_model(self,
                          gate_1q_factor: float = 1.0,
                          gate_2q_factor: float = 1.0,
                          readout_factor: float = 1.0,
                          thermal_factor: float = 1.0) -> NoiseModel:
        r"""
        Constructs a custom noise model based on extracted backend properties with scalable error factors.

        This function extracts gate lengths, error rates, and thermal relaxation times (T1, T2)
        from the provided backend properties. It allows for independent scaling of different
        noise components (gate, readout, thermal) to facilitate component analysis.

        Args:
            gate_1q_factor (float): Scaling factor for 1-qubit gate errors. Defaults to 1.0.
            gate_2q_factor (float): Scaling factor for 2-qubit gate errors. Defaults to 1.0.
            readout_factor (float): Scaling factor for readout errors. Defaults to 1.0.
            thermal_factor (float): Scaling factor for T1 and T2 times (thermal relaxation errors). Defaults to 1.0.
                                    - 1.0 = Default backend noise.
                                    - \>1.0 = Increased noise (shorter coherence times).
                                    - <1.0 = Reduced noise (longer coherence times).
                                    - 0.0 = Thermal relaxation disabled.

        Returns:
            NoiseModel: A Qiskit NoiseModel object tailored to the mapped qubits and scaled parameters.
        """
        # Local variable aliasing
        layout = self.layout
        inverse_layout = self.inverse_layout
        reset_lengths = self.reset_lengths

        gate_errors = self.properties['gate_errors']
        gate_lengths = self.properties['gate_lengths']
        prob_meas0_prep1 = self.properties['probs_meas0_prep1']
        prob_meas1_prep0 = self.properties['probs_meas1_prep0']

        t1s = self.properties['t1s']
        t2s = self.properties['t2s']
        
        noise_model = NoiseModel()
        
        # Crucial for IonQ: Instruct Aer Simulator to look inside unitary
        # instructions and apply noise based on their assigned labels (gpi, ms, etc.)
        if self.provider == 'ionq':
            noise_model.add_basis_gates(['unitary'])

        # 1-qubit errors (readout, reset, 1Q gates)
        # Optimization: Skip construction entirely if 1Q gate, readout and thermal relaxation error factors are zero
        if gate_1q_factor > 0 or readout_factor > 0 or thermal_factor > 0:
            for virtual_qubit, physical_qubit in layout.items():
                
                # Readout errors (SPAM)
                if readout_factor > 0:
                    prob_01_scaled = min(prob_meas0_prep1[physical_qubit] * readout_factor, 1.0)
                    prob_10_scaled = min(prob_meas1_prep0[physical_qubit] * readout_factor, 1.0)

                    if prob_01_scaled > 0 or prob_10_scaled > 0:
                        readout_error = ReadoutError([
                            [1.0 - prob_10_scaled, prob_10_scaled], 
                            [prob_01_scaled, 1.0 - prob_01_scaled]
                        ])
                        noise_model.add_readout_error(readout_error, [virtual_qubit])

                # Thermal relaxation for reset
                if thermal_factor > 0:
                    t1_scaled, t2_scaled = self._scale_thermal_times(t1s[physical_qubit], t2s[physical_qubit], thermal_factor)
                    
                    if t1_scaled > 0 and t2_scaled > 0:                        
                        # Reset instruction (uses dynamically calculated active reset lengths)
                        thermal_error = thermal_relaxation_error(t1_scaled, t2_scaled, reset_lengths[physical_qubit])
                        noise_model.add_quantum_error(thermal_error, 'reset', [virtual_qubit])

                # Active 1-qubit gates
                physical_qubit_key = str([physical_qubit])
                
                for gate_name, gate_error_values in gate_errors.items():
                    # Skip 2Q gates
                    if physical_qubit_key not in gate_error_values:
                        continue

                    gate_error = gate_error_values[physical_qubit_key]
                    gate_length = gate_lengths[gate_name][physical_qubit_key]

                    depol_error = None
                    thermal_error = None
                    final_error = None

                    if gate_1q_factor > 0:
                        gate_error_scaled = min(gate_error * gate_1q_factor, 1.0)
                        
                        if gate_error_scaled > 0:
                            depol_error = depolarizing_error(gate_error_scaled, 1)

                    if thermal_factor > 0:
                        t1_scaled, t2_scaled = self._scale_thermal_times(t1s[physical_qubit], t2s[physical_qubit], thermal_factor)
                        
                        if t1_scaled > 0 and t2_scaled > 0:
                            thermal_error = thermal_relaxation_error(t1_scaled, t2_scaled, gate_length)

                    if depol_error and thermal_error:
                        final_error = depol_error.compose(thermal_error)
                    else:
                        final_error = depol_error or thermal_error

                    if final_error:
                        # Note: Aer correctly maps this to IonQ's unitarized gates using the label
                        noise_model.add_quantum_error(final_error, gate_name, [virtual_qubit])

        # 2-qubit errors (active 2Q gates)
        # Optimization: Skip construction entirely if 2Q gate and thermal relaxation error factors are zero
        if gate_2q_factor > 0 or thermal_factor > 0:
            for edge in self.active_physical_edges:
                physical_qubits_key = str(edge)
                physical_qubit0 = edge[0]
                physical_qubit1 = edge[1]
                virtual_qubit0 = inverse_layout[physical_qubit0]
                virtual_qubit1 = inverse_layout[physical_qubit1]
                
                for gate_name, gate_error_values in gate_errors.items():
                    if physical_qubits_key not in gate_error_values:
                        continue

                    gate_error = gate_error_values[physical_qubits_key]
                    gate_length = gate_lengths[gate_name][physical_qubits_key]

                    depol_error = None
                    thermal_error = None
                    final_error = None

                    if gate_2q_factor > 0:
                        gate_error_scaled = min(gate_error * gate_2q_factor, 1.0)
                        
                        if gate_error_scaled > 0:
                            depol_error = depolarizing_error(gate_error_scaled, 2)

                    if thermal_factor > 0:
                        t1_qubit0_scaled, t2_qubit0_scaled = self._scale_thermal_times(t1s[physical_qubit0], t2s[physical_qubit0], thermal_factor)
                        t1_qubit1_scaled, t2_qubit1_scaled = self._scale_thermal_times(t1s[physical_qubit1], t2s[physical_qubit1], thermal_factor)

                        if t1_qubit0_scaled > 0 and t2_qubit0_scaled > 0 and t1_qubit1_scaled > 0 and t2_qubit1_scaled > 0:
                            thermal_error_qubit0 = thermal_relaxation_error(t1_qubit0_scaled, t2_qubit0_scaled, gate_length)
                            thermal_error_qubit1 = thermal_relaxation_error(t1_qubit1_scaled, t2_qubit1_scaled, gate_length)
                            thermal_error = thermal_error_qubit0.expand(thermal_error_qubit1)

                    if depol_error and thermal_error:
                        final_error = depol_error.compose(thermal_error)
                    else:
                        final_error = depol_error or thermal_error

                    if final_error:
                        # Note: Aer correctly maps this to IonQ's unitarized gates using the label
                        noise_model.add_quantum_error(final_error, gate_name, [virtual_qubit0, virtual_qubit1])

        return noise_model