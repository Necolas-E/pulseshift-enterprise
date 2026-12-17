from __future__ import annotations

import argparse
import csv
import json
import math
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from policyguard_edge.guard import PolicyGuard
from policyguard_edge.schemas import PolicyEvaluationRequest, ThermodynamicTelemetry


@dataclass
class BenchmarkRow:
    n_vars: int
    exact_ms: float | None
    exact_energy: float | None
    sa_ms: float
    sa_energy: float
    warm_start_ms: float
    qpu_gate_decision: str
    qpu_dispatch_allowed: bool
    crossover_note: str


def build_synthetic_qubo(n: int, seed: int = 42) -> np.ndarray:
    """Build a deterministic symmetric QUBO matrix representing surge-shift rebalancing."""
    rng = np.random.default_rng(seed + n)
    upper = rng.uniform(-1.5, 2.0, size=(n, n))
    q_mat = np.triu(upper, 1)
    q_mat = q_mat + q_mat.T
    np.fill_diagonal(q_mat, rng.uniform(-2.5, 1.0, size=n))
    return q_mat


def qubo_energy(x: np.ndarray, q_mat: np.ndarray) -> float:
    return float(x @ q_mat @ x)


def solve_classical_exact(q_mat: np.ndarray, max_exact_n: int = 18) -> tuple[float | None, float | None]:
    """Exhaustive 2^n enumeration; returns (None, None) past max_exact_n to avoid exponential hang."""
    n = q_mat.shape[0]
    if n > max_exact_n:
        return None, None

    t0 = time.perf_counter()
    best_e = math.inf
    # Vectorized chunked evaluation over all 2^n bitstrings
    total = 1 << n
    chunk = min(total, 16384)
    for start in range(0, total, chunk):
        end = min(start + chunk, total)
        idx = np.arange(start, end, dtype=np.uint32)[:, None]
        bits = ((idx >> np.arange(n, dtype=np.uint32)) & 1).astype(np.float64)
        energies = np.einsum("ij,jk,ik->i", bits, q_mat, bits)
        min_e = float(np.min(energies))
        if min_e < best_e:
            best_e = min_e
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return round(elapsed_ms, 3), round(best_e, 6)


def solve_simulated_annealing(
    q_mat: np.ndarray,
    steps: int = 1500,
    seed: int = 42,
) -> tuple[float, float]:
    """Fast classical metaheuristic baseline across all n = 6..30+."""
    n = q_mat.shape[0]
    rng = np.random.default_rng(seed + n)
    t0 = time.perf_counter()

    x = rng.integers(0, 2, size=n).astype(np.float64)
    cur_e = qubo_energy(x, q_mat)
    best_e = cur_e

    for step in range(steps):
        temp = max(0.01, 2.0 * (1.0 - step / steps))
        flip = int(rng.integers(0, n))
        x[flip] = 1.0 - x[flip]
        new_e = qubo_energy(x, q_mat)
        delta = new_e - cur_e
        if delta < 0.0 or rng.random() < math.exp(-delta / temp):
            cur_e = new_e
            if cur_e < best_e:
                best_e = cur_e
        else:
            x[flip] = 1.0 - x[flip]

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return round(elapsed_ms, 3), round(best_e, 6)


def compute_warm_start_relaxation(q_mat: np.ndarray) -> tuple[float, list[float]]:
    """
    Compute continuous [0, 1]^n spectral warm-start probabilities for
    qiskit-addon-opt-mapper / Warm-Start QAOA handoff.
    """
    t0 = time.perf_counter()
    eigvals, eigvecs = np.linalg.eigh(q_mat)
    v_min = eigvecs[:, int(np.argmin(eigvals))]
    # Map principal eigenvector smoothly into [0.1, 0.9] warm-start bias
    v_norm = (v_min - np.min(v_min)) / (np.ptp(v_min) + 1e-12)
    probs = (0.1 + 0.8 * v_norm).tolist()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return round(elapsed_ms, 3), probs


def run_scaling_sweep(
    sizes: list[int],
    qpu_minutes_remaining: float = 10.0,
    max_exact_n: int = 18,
    output_dir: str | Path | None = None,
) -> list[BenchmarkRow]:
    guard = PolicyGuard()
    rows: list[BenchmarkRow] = []

    for n in sizes:
        q_mat = build_synthetic_qubo(n)
        exact_ms, exact_e = solve_classical_exact(q_mat, max_exact_n=max_exact_n)
        sa_ms, sa_e = solve_simulated_annealing(q_mat)
        ws_ms, _ = compute_warm_start_relaxation(q_mat)

        # Gate QPU dispatch through PolicyGuard's Thermodynamic/Compute Veto
        req = PolicyEvaluationRequest(
            request_id=f"qubo-sweep-n{n}",
            in_scope=True,
            cited_policy_ids=["SOP-QPU-BUDGET"],
            known_policy_ids=["SOP-QPU-BUDGET"],
            confidence=0.95,
            operator_reachable=True,
            telemetry=ThermodynamicTelemetry(
                junction_temp_c=58.0,
                ambient_temp_c=26.0,
                power_draw_w=28.0,
                pcm_melt_fraction=0.20,
                hours_below_pcm_freeze_last_24h=8.0,
                qpu_minutes_remaining=qpu_minutes_remaining,
                reasoning_tokens_used=256,
                turn_count=1,
            ),
        )
        verdict = guard.evaluate(req)

        if n <= max_exact_n:
            note = "CLASSICAL_EXACT_OPTIMAL (<10ms-1s)"
        elif verdict.approved:
            note = "EXACT_WALL_EXCEEDED -> WARM_START_QAOA_ELIGIBLE"
        else:
            note = f"EXACT_WALL_EXCEEDED -> QPU_VETOED ({verdict.decision}), FALLBACK_SA"

        rows.append(
            BenchmarkRow(
                n_vars=n,
                exact_ms=exact_ms,
                exact_energy=exact_e,
                sa_ms=sa_ms,
                sa_energy=sa_e,
                warm_start_ms=ws_ms,
                qpu_gate_decision=verdict.decision,
                qpu_dispatch_allowed=verdict.approved and n > max_exact_n,
                crossover_note=note,
            )
        )

    if output_dir is not None:
        out_path = Path(output_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        json_file = out_path / "qubo_scaling_results.json"
        csv_file = out_path / "qubo_scaling_results.csv"

        payload: list[dict[str, Any]] = [asdict(r) for r in rows]
        json_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        with csv_file.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(payload[0].keys()))
            writer.writeheader()
            writer.writerows(payload)

    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run PolicyGuard-gated Classical vs. Warm-Start QAOA scaling sweep."
    )
    parser.add_argument(
        "--sizes",
        nargs="+",
        type=int,
        default=[6, 12, 18, 24, 30],
        help="Binary variable counts to benchmark (default: 6 12 18 24 30).",
    )
    parser.add_argument(
        "--qpu-minutes",
        type=float,
        default=10.0,
        help="Available IBM Quantum Open Plan QPU minutes (default: 10.0).",
    )
    parser.add_argument(
        "--output-dir",
        default="benchmarks/results",
        help="Directory to write CSV and JSON benchmark tables.",
    )
    args = parser.parse_args(argv)

    rows = run_scaling_sweep(
        sizes=args.sizes,
        qpu_minutes_remaining=args.qpu_minutes,
        output_dir=args.output_dir,
    )
    print(f"{'n':>4} | {'exact_ms':>10} | {'sa_ms':>8} | {'ws_ms':>8} | {'qpu_gate':<19} | note")
    print("-" * 92)
    for r in rows:
        ex = f"{r.exact_ms:.2f}" if r.exact_ms is not None else "SKIP(>18)"
        print(
            f"{r.n_vars:>4} | {ex:>10} | {r.sa_ms:>8.2f} | {r.warm_start_ms:>8.2f} | "
            f"{r.qpu_gate_decision:<19} | {r.crossover_note}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
