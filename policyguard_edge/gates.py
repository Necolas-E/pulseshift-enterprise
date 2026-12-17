from __future__ import annotations

import math
from pydantic import BaseModel, ConfigDict, Field

from policyguard_edge.schemas import ThermodynamicTelemetry


class ThermodynamicLimits(BaseModel):
    """Hard physical and compute-budget ceilings (Spec v2.0 Sec. III & V)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    min_junction_temp_c: float = -20.0
    max_junction_temp_c: float = 85.0
    max_continuous_power_w: float = 45.0
    max_pcm_melt_fraction: float = 0.85
    min_pcm_reset_hours_24h: float = 2.0
    min_qpu_minutes_reserve: float = 1.0
    max_turns: int = Field(default=3, ge=1)
    max_reasoning_tokens: int = Field(default=2048, ge=128)


def evaluate_thermodynamic_veto(
    telemetry: ThermodynamicTelemetry,
    limits: ThermodynamicLimits | None = None,
) -> tuple[bool, list[str]]:
    """Return (vetoed, reasons) for thermal, PCM recovery, and compute limits."""
    cfg = limits or ThermodynamicLimits()
    reasons: list[str] = []

    if telemetry.junction_temp_c < cfg.min_junction_temp_c:
        reasons.append(
            f"JUNCTION_TEMP_LOW: {telemetry.junction_temp_c:.1f}C < {cfg.min_junction_temp_c:.1f}C"
        )
    if telemetry.junction_temp_c > cfg.max_junction_temp_c:
        reasons.append(
            f"JUNCTION_TEMP_HIGH: {telemetry.junction_temp_c:.1f}C > {cfg.max_junction_temp_c:.1f}C"
        )
    if telemetry.power_draw_w > cfg.max_continuous_power_w:
        reasons.append(
            f"POWER_CAP_EXCEEDED: {telemetry.power_draw_w:.1f}W > {cfg.max_continuous_power_w:.1f}W"
        )
    if telemetry.pcm_melt_fraction > cfg.max_pcm_melt_fraction:
        reasons.append(
            f"PCM_BUFFER_DEPLETED: melt={telemetry.pcm_melt_fraction:.2f} > {cfg.max_pcm_melt_fraction:.2f}"
        )
    if telemetry.hours_below_pcm_freeze_last_24h < cfg.min_pcm_reset_hours_24h:
        reasons.append(
            "PCM_FREEZE_RESET_UNMET: "
            f"{telemetry.hours_below_pcm_freeze_last_24h:.2f}h < {cfg.min_pcm_reset_hours_24h:.2f}h"
        )
    if (
        telemetry.qpu_minutes_remaining is not None
        and telemetry.qpu_minutes_remaining < cfg.min_qpu_minutes_reserve
    ):
        reasons.append(
            "QPU_RESERVE_BREACHED: "
            f"{telemetry.qpu_minutes_remaining:.2f}m < {cfg.min_qpu_minutes_reserve:.2f}m"
        )
    if telemetry.turn_count > cfg.max_turns:
        reasons.append(f"TURN_CAP_EXCEEDED: {telemetry.turn_count} > {cfg.max_turns}")
    if telemetry.reasoning_tokens_used > cfg.max_reasoning_tokens:
        reasons.append(
            f"REASONING_TOKEN_CAP_EXCEEDED: {telemetry.reasoning_tokens_used} > {cfg.max_reasoning_tokens}"
        )

    return (len(reasons) > 0, reasons)


def evaluate_confidence_gate(
    confidence: float,
    hitl_floor: float = 0.55,
    auto_approve_threshold: float = 0.85,
) -> tuple[bool, str]:
    """
    IEEE-754 fail-closed confidence gate.
    Prevents NaN, +inf, -inf, or out-of-range values from silently bypassing < 0.55 checks.
    """
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not math.isfinite(confidence)
        or confidence < 0.0
        or confidence > 1.0
    ):
        return False, "NON_FINITE_OR_OUT_OF_BOUNDS_CONFIDENCE"

    if confidence < hitl_floor:
        return False, f"CONFIDENCE_BELOW_HITL_FLOOR ({confidence:.6f} < {hitl_floor:.2f})"

    if confidence < auto_approve_threshold:
        return False, (
            f"CONFIDENCE_BELOW_AUTO_APPROVE ({confidence:.6f} < {auto_approve_threshold:.2f})"
        )

    return True, "CONFIDENCE_VERIFIED"
