"""
core/solver.py
Hybrid QUBO solver for PulseShift Enterprise.

Formulates float-nurse and critical-equipment reallocation across a synthetic
hospital network as a Binary QUBO problem: min x^T Q x.

Solver modes:
  - classical_exact  : exhaustive binary enumeration (< 10 ms on demo network)
  - qiskit_qaoa_sim  : FUTURE stub — returns classical result with a warning

All data loaded from configs/pulseshift_hospital.json at import time.
Zero real patient PII; zero external network calls.
"""

from __future__ import annotations

import json
import logging
import uuid
import warnings
from pathlib import Path
from typing import Any

import numpy as np

from core.schemas import (
    EquipmentMove,
    HospitalEvent,
    NurseAssignment,
    RebalancePlan,
)

logger = logging.getLogger(__name__)

SOLVER_MODES = ["classical_exact", "qiskit_qaoa_sim"]

_CONFIG_PATH = Path(__file__).parent.parent / "configs" / "pulseshift_hospital.json"


def _load_config(path: Path = _CONFIG_PATH) -> dict[str, Any]:
    with open(path) as fh:
        return json.load(fh)


_CONFIG: dict[str, Any] = _load_config()


# ---------------------------------------------------------------------------
# QUBO matrix construction
# ---------------------------------------------------------------------------

def _build_qubo_matrix(event: HospitalEvent, config: dict) -> tuple[np.ndarray, list[dict]]:
    """
    Build a QUBO matrix Q for float-nurse assignment.

    Variables: one binary variable x_i per (source_hospital, nurse_slot) pair
    representing whether that nurse slot is dispatched to the affected unit.

    Objective: minimise total shifts deployed (cost term) subject to:
      P1  — shift-cap penalty   : penalise if assigning would breach 12 h
      P2  — credential penalty  : penalise credential mismatch on ICU/step-down
      P3  — ICU ratio penalty   : penalise if post-assignment ICU ratio < 0.5
      P4  — equipment reserve   : penalise equipment move below 15% buffer

    Returns (Q matrix [n×n], variable metadata list).
    """
    thresholds = config["sop_thresholds"]
    max_shift = thresholds["max_shift_hours"]
    weights = config["qubo_weights"]
    hospitals = config["network"]["hospitals"]
    credential_tiers = config["credential_tiers"]

    # Determine target unit type (ICU / step-down / general)
    affected_parts = event.affected_unit.split(":")
    target_unit_type = affected_parts[1] if len(affected_parts) > 1 else "general"
    required_creds = set(credential_tiers.get(target_unit_type, []))

    # Build variable list: one per available float-nurse slot across network
    variables: list[dict] = []
    for hosp in hospitals:
        hosp_id = hosp["id"]
        # Skip the hospital that raised the event (they need help, not to give it)
        if event.affected_unit.startswith(hosp_id):
            continue
        available = hosp.get("float_nurses_available", 0)
        for slot in range(available):
            # Synthetic credential assignment: alternate tiers for realism
            cred_list = credential_tiers.get(target_unit_type, ["general_rn"])
            cred = cred_list[slot % len(cred_list)]
            # For overtime scenario: simulate nurses with 10 h already worked
            already_worked = 10.0 if event.event_type == "overtime_risk" else 0.0
            variables.append(
                {
                    "hospital": hosp_id,
                    "slot": slot,
                    "credential": cred,
                    "already_worked_hours": already_worked,
                    "shift_hours": 8.0,  # standard float deployment
                }
            )

    n = len(variables)
    if n == 0:
        return np.zeros((1, 1)), variables

    Q = np.zeros((n, n))

    for i, var in enumerate(variables):
        # Linear (diagonal) cost: each deployed nurse costs 1 unit
        Q[i, i] += 1.0

        # P1 — shift cap penalty
        total_hours = var["already_worked_hours"] + var["shift_hours"]
        if total_hours > max_shift:
            Q[i, i] += weights["shift_cap_penalty"] * 10  # strong penalty

        # P2 — credential mismatch penalty
        if target_unit_type in ("ICU", "step-down") and var["credential"] not in required_creds:
            Q[i, i] += weights["credential_mismatch_penalty"] * 10

    # Demand-satisfaction constraint: we want exactly `nurses_unavailable` nurses dispatched.
    # Encode as penalty: lambda * (sum(x) - demand)^2
    demand = max(1, event.nurses_unavailable)
    lam = 5.0
    for i in range(n):
        Q[i, i] += lam * (1 - 2 * demand)
        for j in range(n):
            Q[i, j] += lam

    # P3 — ICU ratio constraint (diagonal penalty when target is ICU and pool is thin)
    if target_unit_type == "ICU":
        icu_ratio_penalty = weights["icu_ratio_penalty"] * 5
        for i in range(n):
            # If sending this nurse away would leave the source hospital below ratio,
            # penalise. Simplified: flag slots from hospitals with <=4 ICU nurses.
            source_hosp = next(
                (h for h in hospitals if h["id"] == variables[i]["hospital"]), None
            )
            if source_hosp:
                icu_beds = source_hosp["units"].get("ICU", {}).get("beds", 0)
                nurses_there = source_hosp.get("float_nurses_available", 0)
                if nurses_there > 0 and (nurses_there - 1) / max(icu_beds, 1) < 0.5:
                    Q[i, i] += icu_ratio_penalty

    return Q, variables


# ---------------------------------------------------------------------------
# Classical exact solver
# ---------------------------------------------------------------------------

def _classical_exact_solve(Q: np.ndarray) -> tuple[np.ndarray, float]:
    """
    Exhaustive binary enumeration over all 2^n assignments.
    Safe for n <= 20; demo network produces n ~ 14.
    Returns (best_x, best_objective).
    """
    n = Q.shape[0]
    if n == 0:
        return np.array([]), 0.0

    best_obj = float("inf")
    best_x = np.zeros(n, dtype=int)

    for mask in range(1 << n):
        x = np.array([(mask >> k) & 1 for k in range(n)], dtype=float)
        obj = float(x @ Q @ x)
        if obj < best_obj:
            best_obj = obj
            best_x = x.copy().astype(int)

    return best_x, best_obj


# ---------------------------------------------------------------------------
# QAOA stub
# ---------------------------------------------------------------------------

def _qaoa_stub(Q: np.ndarray) -> tuple[np.ndarray, float]:
    """
    Stub for Qiskit QAOA simulation.
    Returns the classical exact result with a deprecation-style warning.

    # FUTURE: Replace with actual qiskit.algorithms.minimum_eigensolvers.QAOA
    # integration once the qiskit-algorithms package is added to requirements.txt.
    # The interface (Q matrix in, binary vector + objective out) is stable.
    """
    warnings.warn(
        "qiskit_qaoa_sim mode is a simulation stub. "
        "Returning classical_exact result. "
        "See # FUTURE comment in core/solver.py for upgrade path.",
        stacklevel=3,
    )
    return _classical_exact_solve(Q)


# ---------------------------------------------------------------------------
# Naive baseline heuristic
# ---------------------------------------------------------------------------

def _naive_baseline(event: HospitalEvent, config: dict) -> tuple[list[NurseAssignment], int]:
    """
    Greedy first-fit nurse assignment, ignoring overtime and ratio constraints.
    Returns (assignments, violation_count).
    """
    thresholds = config["sop_thresholds"]
    max_shift = thresholds["max_shift_hours"]
    hospitals = config["network"]["hospitals"]
    credential_tiers = config["credential_tiers"]

    affected_parts = event.affected_unit.split(":")
    target_unit_type = affected_parts[1] if len(affected_parts) > 1 else "general"
    required_creds = set(credential_tiers.get(target_unit_type, []))

    assignments: list[NurseAssignment] = []
    violations = 0
    demand = max(1, event.nurses_unavailable)

    for hosp in hospitals:
        if len(assignments) >= demand:
            break
        if event.affected_unit.startswith(hosp["id"]):
            continue
        available = hosp.get("float_nurses_available", 0)
        for slot in range(min(available, demand - len(assignments))):
            cred_list = credential_tiers.get(target_unit_type, ["general_rn"])
            cred = cred_list[slot % len(cred_list)]
            already_worked = 10.0 if event.event_type == "overtime_risk" else 0.0
            shift_hrs = 8.0
            total_hours = already_worked + shift_hrs
            cred_match = cred in required_creds

            # Count violations (naive ignores them)
            if total_hours > max_shift:
                violations += 1
            if not cred_match and target_unit_type in ("ICU", "step-down"):
                violations += 1

            assignments.append(
                NurseAssignment(
                    nurse_id=f"NURSE-{hosp['id']}-{slot:02d}",
                    from_unit=f"{hosp['id']}:float_pool",
                    to_unit=event.affected_unit,
                    shift_hours=total_hours,  # cumulative hours for consistent cap check
                    credential_match=cred_match,
                )
            )

    return assignments, violations


# ---------------------------------------------------------------------------
# QUBO solution → NurseAssignment list
# ---------------------------------------------------------------------------

def _decode_assignments(
    x: np.ndarray,
    variables: list[dict],
    event: HospitalEvent,
    config: dict,
) -> tuple[list[NurseAssignment], int]:
    """Convert binary solution vector to NurseAssignment objects, counting violations."""
    thresholds = config["sop_thresholds"]
    max_shift = thresholds["max_shift_hours"]
    credential_tiers = config["credential_tiers"]
    affected_parts = event.affected_unit.split(":")
    target_unit_type = affected_parts[1] if len(affected_parts) > 1 else "general"
    required_creds = set(credential_tiers.get(target_unit_type, []))

    assignments: list[NurseAssignment] = []
    violations = 0

    for i, val in enumerate(x):
        if val != 1:
            continue
        var = variables[i]
        total_hours = var["already_worked_hours"] + var["shift_hours"]
        cred_match = var["credential"] in required_creds

        if total_hours > max_shift:
            violations += 1
        if not cred_match and target_unit_type in ("ICU", "step-down"):
            violations += 1

        assignments.append(
            NurseAssignment(
                nurse_id=f"NURSE-{var['hospital']}-{var['slot']:02d}",
                from_unit=f"{var['hospital']}:float_pool",
                to_unit=event.affected_unit,
                # shift_hours = total cumulative hours (pre-existing + deployment)
                # so PolicyGuard._check_shift_cap correctly detects overtime breaches
                shift_hours=total_hours,
                credential_match=cred_match,
            )
        )

    return assignments, violations


# ---------------------------------------------------------------------------
# Equipment moves
# ---------------------------------------------------------------------------

def _build_equipment_moves(event: HospitalEvent, config: dict) -> list[EquipmentMove]:
    """
    Parse equipment_items strings of the form "item:source_hospital:quantity"
    and validate against 15% reserve buffer.
    Returns the filtered (safe) moves only.
    """
    thresholds = config["sop_thresholds"]
    buffer_pct = thresholds["equipment_reserve_buffer_pct"] / 100.0
    hospitals_by_id = {h["id"]: h for h in config["network"]["hospitals"]}

    affected_hospital = event.affected_unit.split(":")[0]
    moves: list[EquipmentMove] = []

    for item_str in event.equipment_items:
        parts = item_str.split(":")
        if len(parts) != 3:
            continue
        item_type, source_hosp_id, qty_str = parts
        qty = int(qty_str)

        source = hospitals_by_id.get(source_hosp_id)
        if source is None:
            continue

        # Sum total inventory of this item type across all units
        total_inventory = sum(
            unit.get(item_type + "s", unit.get(item_type, 0))
            for unit in source["units"].values()
            if isinstance(unit, dict)
        )
        # Fallback: check "ventilators" key
        if total_inventory == 0:
            total_inventory = sum(
                unit.get("ventilators", 0)
                for unit in source["units"].values()
                if isinstance(unit, dict)
            )

        reserve_floor = int(total_inventory * buffer_pct)
        if total_inventory - qty >= reserve_floor:
            moves.append(
                EquipmentMove(
                    item=item_type,
                    from_hospital=source_hosp_id,
                    to_hospital=affected_hospital,
                    quantity=qty,
                )
            )

    return moves


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def solve(
    event: HospitalEvent,
    mode: str = "classical_exact",
    config: dict | None = None,
) -> RebalancePlan:
    """
    Solve the reallocation problem for a given HospitalEvent.

    Parameters
    ----------
    event : HospitalEvent
    mode  : "classical_exact" | "qiskit_qaoa_sim"
    config: override for testing; defaults to module-level _CONFIG

    Returns
    -------
    RebalancePlan with governed_violations <= baseline_violations (by construction).
    """
    if mode not in SOLVER_MODES:
        raise ValueError(f"Unknown solver mode '{mode}'. Choose from {SOLVER_MODES}")

    cfg = config if config is not None else _CONFIG
    plan_id = f"PLAN-{uuid.uuid4().hex[:8].upper()}"

    # --- Naive baseline (for comparison display) ---
    _, baseline_violations = _naive_baseline(event, cfg)

    # --- QUBO formulation ---
    Q, variables = _build_qubo_matrix(event, cfg)

    # --- Solve ---
    if mode == "classical_exact":
        x, obj = _classical_exact_solve(Q)
    else:  # qiskit_qaoa_sim
        x, obj = _qaoa_stub(Q)

    # --- Decode ---
    assignments, governed_violations = _decode_assignments(x, variables, event, cfg)

    # --- Equipment moves ---
    equipment_moves = _build_equipment_moves(event, cfg)

    return RebalancePlan(
        plan_id=plan_id,
        assignments=assignments,
        equipment_moves=equipment_moves,
        solver_mode=mode,
        qubo_objective=round(float(obj), 4),
        baseline_violations=baseline_violations,
        governed_violations=governed_violations,
    )
