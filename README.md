# qec-noise-framework

Modular Python framework for calibrated, circuit-level noise simulations and quantum error correction (QEC) benchmarking across contemporary quantum hardware architectures (**IBM Boston**, **IQM Emerald**, and **IonQ Forte Enterprise 1**).

Developed as part of the Master's thesis *"Quantum error correction on contemporary quantum computers"* at the Faculty of Informatics, Masaryk University (2026).

---

## Features

- **Unified Hardware Calibration Harvesting:** Normalises per-qubit and per-edge calibration data ($T_1$, $T_2$, gate durations and error rates, asymmetric readout probabilities) from IBM Quantum, IQM Resonance, and IonQ APIs into a unified JSON/QPY snapshot format alongside raw provider backups (`*_data_raw.json`).
- **Benchmark & QEC Circuit Synthesis:** Generates unprotected baselines ($\ket{\mathrm{GHZ}_3}$ and quantum teleportation), QEC-protected variants (three-qubit bit-flip and phase-flip repetition codes, and the nine-qubit Shor $[[9, 1, 3]]$ code) with reusable ancillas and dynamic `if_test` feed-forward, as well as elementary gate primitives ($I$, $X$, $\mathrm{CNOT}$ under bit-flip and Shor encodings, plus an uncorrected $3\times\mathrm{CNOT}$ ablation baseline).
- **Deterministic Zero-Ancilla Layout Selection:** Performs $N = 500$ stochastic routing attempts on constrained topologies (heavy-hex and square lattice) to eliminate routing ancillas and selects the optimal physical mapping ranked lexicographically by two-qubit gate count, multiplicative error score, and circuit depth.
- **Parameterised Noise Construction:** Independently scales depolarising gate errors ($\lambda_{1\mathrm{Q}}$, $\lambda_{2\mathrm{Q}}$), asymmetric readout errors ($\lambda_{\mathrm{RO}}$), and thermal relaxation ($\lambda_{\mathrm{thm}}$) alongside configurable classical feed-forward latency ($\tau_{\mathrm{lat}}$).
- **HPC Batch Execution:** Parallelises Qiskit Aer Matrix Product State (MPS) simulations (with optional bond-dimension truncation) across multi-core CPU nodes, aggregates worker outputs, and evaluates strict code-word fidelity ($F$) and majority-vote logical fidelity ($F_{\mathrm{log}}$).

## Repository Structure

```text
qec-noise-framework/
├── src/                          # Core framework library
│   ├── base_circuits.py          # Unprotected GHZ_3 and teleportation generators
│   ├── qec_circuits.py           # Bit-flip, phase-flip, and Shor [[9,1,3]] QEC circuits
│   ├── circuit_processing.py     # Best-of-N routing, pruning, Haar sampling, IonQ unitarisation
│   ├── offline_transpilation.py  # Offline Qiskit Target reconstruction and IQM QA validation
│   ├── noise_modeling.py         # NoiseExperiment class (ALAP scheduling, delay padding, noise scaling)
│   ├── ibm_harvester.py          # IBM Quantum calibration extractor
│   ├── iqm_harvester.py          # IQM Resonance calibration extractor
│   └── ionq_harvester.py         # IonQ API calibration extractor
├── notebooks/
│   ├── harvests/                 # Online API harvesters and offline re-transpilation
│   ├── tests/                    # Ideal circuit verification, noise pipeline tests, and primitives
│   └── analysis/                 # Publication plots and statistical pseudo-threshold summaries
├── data/
│   ├── harvests/                 # Frozen calibration snapshots (*_data.json, *_data_raw.json) and QPY circuits
│   ├── variance/                 # Stochastic transpilation variance datasets (CSV)
│   └── experiments/              # Aggregated simulation outputs (JSON)
├── figures/                      # Exported PDF/PNG circuit diagrams and analytical figures
├── main.py                       # CLI entry point for single Aer MPS simulations
├── merge_results.py              # Aggregates parallel batch worker outputs
├── run_experiment.sh             # Multi-process HPC execution wrapper
├── batch_suite.sh                # Full experimental sweep orchestrator
├── requirements.txt              # Python package dependencies
└── LICENSE                       # BSD 3-Clause Licence
```

## Installation

1. Clone the repository and create a Python virtual environment (**Python 3.10+** is recommended):
   ```bash
   git clone https://github.com/marekgottwald/qec-noise-framework.git
   cd qec-noise-framework
   python -m venv .venv
   source .venv/bin/activate
   ```

2. Install the required dependencies:
   ```bash
   pip install -r requirements.txt
   ```
   > *Note:* If `pip` reports a dependency resolver conflict during installation, install the core simulation and analysis stack (`qiskit`, `qiskit-aer`, `numpy`, `pandas`, `matplotlib`, `seaborn`, `jupyter`) first and add the cloud provider packages (`qiskit-ibm-runtime`, `qiskit-ionq`, and `iqm-client`) afterwards.

> **Note on API Credentials:** Reproducing simulations, offline transpilation, and data analysis **does not require any cloud API keys**, as frozen calibration snapshots (`data/harvests/`) are included in the repository. Live provider credentials (`QiskitRuntimeService` account, `IONQ_API_KEY`, or `IQM_TOKEN`) are only needed if re-running the online harvesting notebooks (`notebooks/harvests/harvest_{ibm,ionq,iqm}.ipynb`).

## Usage

### 1. Single Simulation Run (`main.py`)
Run a single noise configuration using Qiskit Aer MPS:
```bash
python main.py \
    --target-prefix ibm_boston \
    --circuit-name teleportation_shor \
    --gate-1q-factor 1.0 \
    --gate-2q-factor 1.0 \
    --readout-factor 1.0 \
    --thermal-factor 1.0 \
    --feedback-latency 160e-9 \
    --shots 512 \
    --threads 8 \
    --name ibm_teleportation_shor_example
```

### 2. Parallel Multi-Process Execution (`run_experiment.sh`)
Ensure the shell scripts are executable (`chmod +x run_experiment.sh batch_suite.sh`), then run a single experiment distributed across parallel CPU workers (default: 16 workers $\times$ 8 threads):
```bash
SHOTS_OVERRIDE=512 ./run_experiment.sh \
    ibm_boston \
    ghz_shor \
    ibm_boston_ghz_shor_example \
    1.0 1.0 1.0 1.0 0.0
```

### 3. Full Experimental Sweep (`batch_suite.sh`)
Run the entire configured matrix of noise scenarios, hardware targets, and circuits (automatically skipping completed runs):
```bash
./batch_suite.sh
```

> **Note on Compute Requirements:** The default execution settings (`16` parallel workers $\times$ `8` OpenMP threads) are configured for a 128-core HPC compute node. When running locally on a standard workstation or laptop, override `JOBS_OVERRIDE` and `THREADS_OVERRIDE` to match your available CPU cores. For the 29-qubit `ghz_shor` circuit under non-zero thermal relaxation ($\lambda_{\mathrm{thm}} > 0$), `batch_suite.sh` automatically caps the MPS bond dimension at $\chi_{\max} = 64$ to keep memory and runtime tractable.

### 4. Analysis and Visualisation
Open the Jupyter notebooks in `notebooks/analysis/` to regenerate publication figures (PDF) and plain-text statistical summaries (`.txt`):
- `analyze_backends.ipynb` — Hardware calibration distributions and summary statistics.
- `analyze_variance.ipynb` — Stochastic transpilation overhead and zero-ancilla success rates.
- `analyze_pseudothresholds.ipynb` — Fidelity scaling curves and $2\sigma$ break-even reports.
- `analyze_correlations.ipynb` — Primitive $\mathrm{CNOT}$ ablation and output bitstring distributions.

## Licence

This project is licensed under the **BSD 3-Clause Licence** — see the [LICENSE](LICENSE) file for details.