from __future__ import annotations

import json
from pathlib import Path

from benchmarks.thermal_duty_cycle_sim import simulate_24h_cycle


def test_tier1_registry_manifest_integrity() -> None:
    manifest = json.loads(Path("configs/tier1_local_registry.json").read_text(encoding="utf-8"))
    assert manifest["enclosure_spec"]["r_theta_j_pcm_max_c_per_w"] <= 0.67
    assert manifest["enclosure_spec"]["pcm_freeze_reset_min_hours_24h"] >= 2.0

    names = {a["name"]: a for a in manifest["artifacts"]}
    assert set(names) == {"LingSante-Pulse-1.0", "OmniEVIE-4B", "Inkling-2-Mini"}
    assert names["LingSante-Pulse-1.0"]["diagnostic_heads_included"] is False
    assert names["LingSante-Pulse-1.0"]["channel_quarantine"] == "CHANNEL_A_FEATURE_ONLY"


def test_shaded_earth_sink_stays_approved_all_24_hours() -> None:
    steps = simulate_24h_cycle(profile="shaded_earth_sink", operator_reachable=True)
    assert len(steps) == 24
    assert all(s.decision == "APPROVED" for s in steps)
    assert max(s.junction_temp_c for s in steps) <= 85.0
    assert max(s.pcm_melt_fraction for s in steps) <= 0.85


def test_unshielded_desert_ratchet_triggers_veto_and_tier0_failsafe() -> None:
    online = simulate_24h_cycle(profile="unshielded_desert_ratchet", operator_reachable=True)
    assert any(s.decision == "THERMODYNAMIC_VETO" for s in online)
    assert any(
        any("PCM_FREEZE_RESET_UNMET" in r for r in s.reasons)
        for s in online
    )

    offline = simulate_24h_cycle(profile="unshielded_desert_ratchet", operator_reachable=False)
    assert any(s.decision == "TIER0_FAILSAFE" for s in offline)
