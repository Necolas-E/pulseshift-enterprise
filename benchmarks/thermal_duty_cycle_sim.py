from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from policyguard_edge.guard import PolicyGuard
from policyguard_edge.schemas import PolicyEvaluationRequest, ThermodynamicTelemetry


@dataclass
class HourlyThermalStep:
    hour: int
    ambient_temp_c: float
    power_draw_w: float
    case_temp_c: float
    junction_temp_c: float
    pcm_melt_fraction: float
    hours_below_freeze_24h: float
    decision: str
    reasons: list[str]


def simulate_24h_cycle(
    *,
    profile: str,
    operator_reachable: bool = True,
    pcm_mass_kg: float = 0.85,
    latent_heat_kj_per_kg: float = 150.0,
    r_theta_j_pcm: float = 0.62,
    pcm_freeze_c: float = 48.0,
    pcm_melt_ceiling_c: float = 55.0,
) -> list[HourlyThermalStep]:
    """
    Deterministic 24-hour diurnal enclosure thermal + PCM freeze-reset simulation
    wired directly into PolicyGuard.
    """
    guard = PolicyGuard()
    latent_capacity_kj = pcm_mass_kg * latent_heat_kj_per_kg
    melt_fraction = 0.0
    below_freeze_window: list[bool] = []
    results: list[HourlyThermalStep] = []

    for hour in range(24):
        diurnal = math.sin(2.0 * math.pi * (hour - 8) / 24.0)

        if profile == "shaded_earth_sink":
            ambient_c = 20.0 + 5.0 * diurnal  # 15C - 25C earth-coupled / shaded
            power_w = 38.0 if hour in (12, 13, 14) else 18.0
            g_ext = 1.6  # W/C effective external rejection conductance
            # Pre-seed prior 24h recovery as healthy overnight cool-down
            if hour == 0:
                below_freeze_window = [True] * 18
        elif profile == "unshielded_desert_ratchet":
            ambient_c = 43.0 + 4.0 * diurnal  # 39C - 47C unshielded hot ambient
            power_w = 44.0  # Below 45W wattage ceiling, isolating thermal ratcheting
            g_ext = 1.0  # Degraded rejection under high solar load
            if hour == 0:
                below_freeze_window = [False] * 23
        else:
            raise ValueError(f"Unknown thermal profile: {profile!r}")

        steady_case_c = ambient_c + (power_w / g_ext)

        if steady_case_c <= pcm_freeze_c and melt_fraction == 0.0:
            case_temp_c = steady_case_c
        else:
            # Heat exchange against the PCM phase-change reservoir
            ref_temp_c = pcm_melt_ceiling_c if steady_case_c > pcm_freeze_c else pcm_freeze_c
            p_rejected_w = max(0.0, g_ext * (ref_temp_c - ambient_c))
            p_net_w = power_w - p_rejected_w
            delta_e_kj = p_net_w * 3.6  # 1 hour = 3600 s -> 3.6 kJ per W

            unclamped_melt = melt_fraction + (delta_e_kj / latent_capacity_kj)
            if unclamped_melt <= 0.0:
                melt_fraction = 0.0
                case_temp_c = min(pcm_freeze_c - 0.5, steady_case_c)
            elif unclamped_melt < 1.0:
                melt_fraction = unclamped_melt
                case_temp_c = pcm_freeze_c + melt_fraction * (
                    pcm_melt_ceiling_c - pcm_freeze_c
                )
            else:
                # PCM fully liquefied: excess sensible heating drives case temp toward steady state
                excess_frac = unclamped_melt - 1.0
                melt_fraction = 1.0
                case_temp_c = min(steady_case_c, pcm_melt_ceiling_c + 20.0 * excess_frac)

        junction_temp_c = case_temp_c + (power_w * r_theta_j_pcm)
        below_freeze_window.append(case_temp_c < pcm_freeze_c)
        if len(below_freeze_window) > 24:
            below_freeze_window = below_freeze_window[-24:]
        hours_below_freeze = float(sum(1 for flag in below_freeze_window if flag))

        req = PolicyEvaluationRequest(
            request_id=f"thermal-{profile}-h{hour:02d}",
            in_scope=True,
            cited_policy_ids=["SOP-EDGE-THERMAL"],
            known_policy_ids=["SOP-EDGE-THERMAL"],
            confidence=0.95,
            operator_reachable=operator_reachable,
            telemetry=ThermodynamicTelemetry(
                junction_temp_c=round(junction_temp_c, 2),
                ambient_temp_c=round(ambient_c, 2),
                power_draw_w=round(power_w, 2),
                pcm_melt_fraction=round(melt_fraction, 4),
                hours_below_pcm_freeze_last_24h=round(hours_below_freeze, 2),
                qpu_minutes_remaining=None,
                reasoning_tokens_used=512,
                turn_count=1,
            ),
        )
        verdict = guard.evaluate(req)
        results.append(
            HourlyThermalStep(
                hour=hour,
                ambient_temp_c=round(ambient_c, 2),
                power_draw_w=round(power_w, 2),
                case_temp_c=round(case_temp_c, 2),
                junction_temp_c=round(junction_temp_c, 2),
                pcm_melt_fraction=round(melt_fraction, 4),
                hours_below_freeze_24h=round(hours_below_freeze, 2),
                decision=verdict.decision,
                reasons=verdict.reasons,
            )
        )

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Simulate 24-hour Tier 1 Sovereign Edge PCM duty cycles under PolicyGuard."
    )
    parser.add_argument(
        "--output",
        default="benchmarks/results/thermal_duty_cycle_results.json",
        help="Destination JSON report path.",
    )
    args = parser.parse_args(argv)

    nominal = simulate_24h_cycle(profile="shaded_earth_sink", operator_reachable=True)
    ratchet_online = simulate_24h_cycle(
        profile="unshielded_desert_ratchet", operator_reachable=True
    )
    ratchet_offline = simulate_24h_cycle(
        profile="unshielded_desert_ratchet", operator_reachable=False
    )

    summary: dict[str, Any] = {
        "shaded_earth_sink": {
            "approved_hours": sum(1 for s in nominal if s.decision == "APPROVED"),
            "max_junction_temp_c": max(s.junction_temp_c for s in nominal),
            "max_pcm_melt_fraction": max(s.pcm_melt_fraction for s in nominal),
            "steps": [asdict(s) for s in nominal],
        },
        "unshielded_desert_ratchet_online": {
            "veto_hours": sum(1 for s in ratchet_online if s.decision == "THERMODYNAMIC_VETO"),
            "max_junction_temp_c": max(s.junction_temp_c for s in ratchet_online),
            "max_pcm_melt_fraction": max(s.pcm_melt_fraction for s in ratchet_online),
            "steps": [asdict(s) for s in ratchet_online],
        },
        "unshielded_desert_ratchet_offline": {
            "failsafe_hours": sum(1 for s in ratchet_offline if s.decision == "TIER0_FAILSAFE"),
            "max_junction_temp_c": max(s.junction_temp_c for s in ratchet_offline),
            "steps": [asdict(s) for s in ratchet_offline],
        },
    }

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(
        f"shaded_earth_sink: {summary['shaded_earth_sink']['approved_hours']}/24 APPROVED "
        f"(max Tj={summary['shaded_earth_sink']['max_junction_temp_c']}C)"
    )
    print(
        f"unshielded_desert_ratchet (online): {summary['unshielded_desert_ratchet_online']['veto_hours']}/24 THERMODYNAMIC_VETO "
        f"(max Tj={summary['unshielded_desert_ratchet_online']['max_junction_temp_c']}C)"
    )
    print(
        f"unshielded_desert_ratchet (offline): {summary['unshielded_desert_ratchet_offline']['failsafe_hours']}/24 TIER0_FAILSAFE"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
