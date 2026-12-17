# Tier 1 Sovereign Edge Reference Blueprint (v2.0)

**Listener Bridge:** Sealed metal boxes protect offline AI.
**Precision Anchor URI:** `urn:glassbox:edge:tier1_sovereign_blueprint:v2.0`

## 1. Hardware Boundary (15–45 W Passive Thermal & EMI Shell)
- **Chassis & Sealing:** Milled 6061-T6 aluminum outer shell (chromate conversion coating on conductive gasket faces; marine-grade exterior for IP67 / NEMA 4X), with copper restricted strictly to internal direct-die cold plates. An IP67 hydrophobic ePTFE breather vent equalizes ~35% internal pressure swings across `-20°C` to `+85°C`.
- **Composite PCM Buffer:** 695–970 g micro-encapsulated PCM (effective latent heat 125–175 J/g, 48°C–55°C melt band) embedded in open-cell aluminum foam or expanded natural graphite (`k = 5–20 W/(m·K)`), holding `R_theta_j_pcm <= 0.67 °C/W` to absorb 121.5 kJ (`45 W × 2700 s`) peak bursts without breaching `T_j <= 85°C`.
- **Heat Rejection & Freeze-Reset:** Outdoor deployments must enforce solar shielding or subterranean earth-sink coupling (`15°C–22°C`) so the node logs `>= 2.0 hours` below PCM solidification temperature per rolling 24-hour window.
- **EMI Attenuation:** `>= 80 dB` across `10 MHz–10 GHz` requires unshielded seams/fasteners `<= 1.5 mm` (`lambda/20` at 10 GHz), filtered bulkhead I/O, TVS diodes, optoisolators (`<= 50 Mbps`), and magnetic or capacitive/GMR digital isolators for high-speed links.

## 2. Sub-30 GB Offline Software Stack (`configs/tier1_local_registry.json`)
- **Channel A — Non-Inferential Signal & Retrieval Layer:**
  - `LingSante-Pulse-1.0` (~67 MB, MIT, CPU): Feature-only physiological waveform encoder (128-Hz ECG/EEG/PPG + 7-day CGM -> `[B, C*256]`). Contains zero clinical diagnostic heads; downstream scores require participant-disjoint local classifiers and explicit non-diagnostic headers.
  - `OmniEVIE-4B` (9.13 GB, Apache 2.0, single CPU thread): Citation-locked multimodal retriever across 1M document sections, tables, and video timestamps.
- **Channel B — Bounded Synthesis Layer:**
  - `Inkling 2 Mini` (~20 GB NVFP4/MXFP8, Apache 2.0): Local reasoning/coding MoE capped at `max_turns <= 3` and `max_reasoning_tokens <= 2048` to prevent looped-transformer thermal spikes.
- **Deterministic Control Plane (`policyguard_edge`):**
  - Enforces Axiomatic Subordination (`INSUFFICIENT_POLICY_DATA`), Thermodynamic/Compute Veto (`THERMODYNAMIC_VETO`), IEEE-754 finite confidence gating (`0.55` HITL floor / `0.85` auto-approve), SQLite WAL SHA-256 hash-chained local telemetry, and `TIER0_FAILSAFE` inference shedding when operators are unreachable.

## 3. Unverified Bench Telemetry (`[DATA MISSING]`)
- `[DATA MISSING: BENCH_THERMAL_TELEMETRY]` — Measured physical `R_theta_j_pcm` and outdoor diurnal freeze-reset curves for milled 6061-T6 prototype hardware.
- `[DATA MISSING: LOCAL_CHECKPOINT_SHA256]` — Exact SHA-256 weight digests pinned upon local download of `LingSante-Pulse-1.0`, `OmniEVIE-4B`, and `Inkling 2 Mini`.
