from __future__ import annotations

from benchmarks.qubo_scaling import run_scaling_sweep


def test_qubo_scaling_sweep_nominal_qpu_reserve(tmp_path) -> None:
    rows = run_scaling_sweep(
        sizes=[6, 12, 24],
        qpu_minutes_remaining=8.0,
        max_exact_n=12,
        output_dir=tmp_path,
    )
    assert len(rows) == 3

    # Small n solved exactly; QPU dispatch not needed
    assert rows[0].exact_ms is not None
    assert rows[0].qpu_dispatch_allowed is False

    # Large n skips exhaustive exact enumeration and unlocks Warm-Start QAOA handoff
    assert rows[2].exact_ms is None
    assert rows[2].qpu_gate_decision == "APPROVED"
    assert rows[2].qpu_dispatch_allowed is True
    assert (tmp_path / "qubo_scaling_results.json").exists()
    assert (tmp_path / "qubo_scaling_results.csv").exists()


def test_qubo_scaling_sweep_vetoes_low_qpu_reserve() -> None:
    rows = run_scaling_sweep(
        sizes=[24],
        qpu_minutes_remaining=0.5,
        max_exact_n=12,
    )
    assert rows[0].qpu_gate_decision == "THERMODYNAMIC_VETO"
    assert rows[0].qpu_dispatch_allowed is False
    assert "QPU_VETOED" in rows[0].crossover_note
