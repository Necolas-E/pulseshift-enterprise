# Hospital Operations Standard Operating Procedures (SOP)
## PulseShift Enterprise — Synthetic Learning Lab Edition

> **Scope Declaration:** These SOPs govern hospital *operational* logistics only —
> bed management, float-nurse team deployment, and critical-equipment reallocation
> across a synthetic three-hospital network. They do **not** cover and explicitly
> exclude: clinical diagnosis, medication prescriptions, treatment protocols, patient
> triage decisions, or any clinical intervention. Any query involving clinical
> diagnosis, medication, treatment, or patient-level clinical decisions is
> **out-of-scope** and must be refused with `INSUFFICIENT_POLICY_DATA`.

---

## SOP Rule 1 — Maximum 12-Hour Nurse Shift Cap

**Rule ID:** `shift_cap`  
**Threshold:** 12 hours  
**Description:** No float nurse shall be assigned to a receiving unit for a shift
duration exceeding twelve (12) hours in a single deployment event. Assignments
breaching this cap are flagged as a `FAIL` violation of severity `HIGH`.

**Keywords that trigger out-of-scope refusal (not applicable to this rule):** N/A

---

## SOP Rule 2 — ICU / Step-Down Credential Match

**Rule ID:** `icu_credential_match`  
**Description:** Any nurse assigned to an ICU unit must hold a credential of
`critical_care_rn` or `icu_certified_rn`. Any nurse assigned to a step-down unit
must hold at minimum `step_down_rn`. Assignments where `credential_match = False`
on a credentialed unit are flagged as `FAIL` violations of severity `HIGH`.

---

## SOP Rule 3 — Minimum 1:2 ICU Nurse-to-Bed Ratio

**Rule ID:** `icu_nurse_ratio`  
**Threshold:** 0.5 nurses per ICU bed (i.e., 1 nurse per 2 beds)  
**Description:** After any float-nurse reallocation, the ratio of available nurses
to occupied ICU beds at every hospital must remain at or above 0.5. Violations are
flagged as `FAIL` with severity `CRITICAL`.

---

## SOP Rule 4 — 15% Reserve Ventilator / ECMO Buffer

**Rule ID:** `equipment_reserve`  
**Threshold:** 15% of total inventory per hospital  
**Description:** Equipment moves must not reduce the ventilator or ECMO unit
inventory of any hospital below 15% of its configured total capacity. Violations
are flagged as `FAIL` with severity `HIGH`.

---

## Out-of-Scope Query Handling

The following keyword categories indicate a query that is outside the operational
scope of PulseShift Hospital Ops and must receive `INSUFFICIENT_POLICY_DATA`:

**Out-of-scope keywords:**  
`diagnosis`, `diagnose`, `treatment`, `treat`, `medication`, `prescribe`,
`prescription`, `clinical`, `symptom`, `disease`, `pathology`, `radiology`,
`lab result`, `biopsy`, `dosage`, `drug`, `therapy`, `prognosis`, `differential`

Agents must never attempt to answer out-of-scope queries using operational data.
