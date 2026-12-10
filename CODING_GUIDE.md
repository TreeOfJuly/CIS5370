# Coding Guide — v1.0

**CIS 5370 Final Project · Healthcare Ransomware Disruption and Recovery**

Status: **v1.0 — pre-calibration.** This version is used for the Stage 3
independent double-coding only. It is expected to change. Do not code all 24
incidents against v1.0; wait for v1.1, which is produced after the two coders
reconcile their disagreements.

---

## 1. What this document is for

Three people coding the same 24 incidents will disagree unless the rules are
written down first. This guide fixes the vocabularies, the decision rules, and
the evidence standard so that two coders working independently on the same
incident produce the same row — and so that where they *don't*, the
disagreement is informative rather than noise.

It is also the artifact Stage 3 asks you to revise: the version history in
§8 is the record of that revision.

---

## 2. The unit of analysis

One **incident** = one ransomware event affecting one healthcare delivery
organization, identified by its `uuid` in Ransomware Decade v1.0.0.

A multi-hospital health system hit in a single event is **one** incident, not
one per facility. If two dataset rows describe the same event, the second was
already excluded at selection time with `exclusion_reason = duplicate`.

---

## 3. The core distinction: `not_reported` vs `reported_absent`

Every status field takes one of three values. Getting this right is the
methodological point of the whole project.

| Value | Means | Test |
| --- | --- | --- |
| `reported_present` | A source states the thing happened | You can quote a source saying it |
| `reported_absent` | A source **explicitly** states it did **not** happen, was unaffected, or was not needed | You can quote a source denying it |
| `not_reported` | No source you found addresses it either way | You searched and found silence |

**`not_reported` is not a failure. It is a result.** The project reports
per-attribute `not_reported` rates as a finding about public disclosure.

The error to avoid: coding `reported_absent` because you didn't find anything.
Absence of evidence is `not_reported`. Only code `reported_absent` when a
source affirmatively says the service was unaffected, operations continued
normally, or no workaround was required.

### Worked examples

| Situation | Code |
| --- | --- |
| Hospital statement says the EHR was taken offline | `reported_present` |
| Hospital statement says "patient care was not affected" | `reported_absent` |
| Three news articles cover the attack, none mention imaging | `not_reported` |
| Article says "it is unclear whether lab systems were affected" | `not_reported` |
| Article says the ED stayed open while other services were down | `reported_absent` for ED effects, `reported_present` for the others |
| Statement says "systems were restored" but never mentions a backlog | `continuing_limitation = not_reported` |

Note the last row. A source saying recovery happened is **not** a source saying
limitations ended. Those are separate fields and separate evidence.

### Search effort floor

Before coding any field `not_reported`, you must have checked:

1. The organization's own website / newsroom / incident notice page
2. The HHS OCR breach portal and the relevant state AG breach listing
3. At least two independent news sources (one local outlet where available)
4. The `sources` and `ransomware.live-url` fields from the dataset row

Record which of these you checked in `coder_notes`. A `not_reported` code with
no search record is not reproducible and will be treated as a disagreement.

---

## 4. Controlled vocabularies

Use these exact strings. Multi-valued fields are pipe-separated with no spaces:
`ehr_emr|laboratory|scheduling_registration`.

If a case genuinely does not fit, code the nearest value, flag it in
`coder_notes`, and raise it at reconciliation. **Do not invent a new code
mid-coding** — that is exactly what the calibration step exists to catch.

### 4.1 `services_affected`

| Code | Covers |
| --- | --- |
| `ehr_emr` | Electronic health/medical records, clinical documentation |
| `imaging_pacs_radiology` | PACS, radiology, imaging modalities |
| `laboratory` | Lab information systems, results reporting, pathology |
| `pharmacy` | Pharmacy systems, e-prescribing, medication dispensing |
| `scheduling_registration` | Appointment scheduling, patient registration, admissions |
| `telephony_communications` | Phones, paging, internal messaging, email |
| `patient_portal` | Patient-facing portal, online results, online booking |
| `billing_revenue_cycle` | Billing, claims, payroll, revenue cycle |
| `network_infrastructure` | Whole-network shutdown, servers, no system named |
| `other` | Anything else — describe in `coder_notes` |

Use `network_infrastructure` only when the source describes a general
network/system outage **without** naming a clinical service. If a source says
"we took all systems offline including the EHR," code both.

### 4.2 `care_effects` — downstream effect on care delivery

| Code | Covers |
| --- | --- |
| `ambulance_diversion` | EMS diverted to other facilities |
| `ed_closure_or_limits` | Emergency department closed or limiting intake |
| `appointment_cancellation` | Appointments cancelled, postponed, rescheduled |
| `procedure_postponement` | Surgeries, procedures, treatments postponed |
| `patient_transfer` | Existing patients moved to another facility |
| `delayed_diagnostics` | Lab/imaging results delayed |
| `extended_wait_times` | Longer waits, slower throughput |
| `service_line_closure` | A named service line or clinic closed |
| `other` | Anything else — describe in `coder_notes` |

**Service failure ≠ care effect.** "The EHR was encrypted" is a
`services_affected` value. "Surgeries were postponed" is a `care_effects`
value. A source may report one without the other; code only what the source
actually says. Do not infer that an EHR outage caused cancellations unless a
source makes that link.

### 4.3 `workarounds`

| Code | Covers |
| --- | --- |
| `paper_charting` | Paper records, manual documentation |
| `downtime_procedures` | A formal downtime/contingency protocol invoked by name |
| `manual_courier` | Hand-carrying specimens, films, results |
| `phone_or_fax` | Reverting to phone/fax for orders or communication |
| `external_referral` | Sending patients/work to an unaffected facility |
| `additional_staffing` | Extra staff, overtime, redeployment to cover manual work |
| `other` | Anything else — describe in `coder_notes` |

### 4.4 Recovery — three separate constructs

This is where reports are vaguest, so each is coded on its own with its own
evidence. Never collapse them.

| Field | Definition | Trigger language |
| --- | --- | --- |
| `technical_restoration` | IT systems brought back online | "systems restored", "back online", "network restored", "EHR back up" |
| `operational_resumption` | Clinical services running normally again | "operations resumed", "normal operations", "diversion ended", "seeing patients normally" |
| `continuing_limitation` | Degraded state persisting *after* restoration | "backlog", "still working through", "some services remain", "continuing to use paper" |

Each has a `_status` (§3 values), a `_date`, and a `_date_precision`:

| `_date_precision` | Use when |
| --- | --- |
| `exact` | Source gives a specific date |
| `month` | Source gives only a month ("restored in June") |
| `relative` | Source gives an interval only ("three weeks later") — record the anchor in `coder_notes` |
| `unknown` | Event reported, no timing given |
| `n/a` | Status is `not_reported` or `reported_absent` |

Dates are ISO `YYYY-MM-DD`. For `month` precision use `YYYY-MM`. Leave blank
when precision is `unknown` or `n/a`.

**Rule for vague restoration claims.** A source saying only "systems are
restored" codes `technical_restoration = reported_present` and
`operational_resumption = not_reported`. It does not license an inference that
operations resumed. This rule exists because such phrasing is the single most
common ambiguity in this corpus.

---

## 5. Evidence standard

Every coded value that is `reported_present` or `reported_absent` needs a row
in `evidence_template.csv`: the incident, the field, the value, the source URL,
the source type, the source date, and a short verbatim excerpt supporting it.

Keep excerpts short — a sentence or a clause, enough to show the claim is
supported. Do not paste whole paragraphs.

### Source types, in descending precedence

| Code | What it is |
| --- | --- |
| `org_statement` | The organization's own notice, press release, or FAQ |
| `regulator_notice` | HHS OCR portal, state AG breach notice, other regulator filing |
| `legal_filing` | Court documents, litigation records |
| `news_local` | Local outlet covering the facility |
| `news_major` | National or wire outlet |
| `trade_press` | Healthcare IT / security trade publication |
| `security_vendor` | Vendor or researcher incident write-up |
| `actor_leak_site` | Ransomware group's own leak site |

`actor_leak_site` is admissible as evidence that ransomware occurred. It is
**not** admissible as evidence about service disruption, care effects, or
recovery — the actor has an incentive to overstate impact. If a disruption
claim rests only on a leak site, code the field `not_reported` and explain in
`coder_notes`.

### Conflicting sources

When two sources disagree on a fact or a date:

1. Code the value from the higher-precedence source in the table above.
2. Record **both** in the evidence file, one row each.
3. Describe the conflict in `conflict_note` on the incident row.

Conflicts are a reportable finding under the project's "what remains unclear"
question. Do not silently pick one and move on.

### Confirming ransomware

The incident must have public support for *ransomware specifically*: an explicit
ransomware mention, file/system encryption, a ransom demand or note, or
attribution to a named operation. "Cyberattack", "data breach", "security
incident", or "network outage" alone is not sufficient — such a record should
have been excluded at selection with `no_ransomware_evidence`. If you discover
during coding that a selected incident fails this test, **stop and flag it**;
it has to go back through selection so the next record in that year's SHA-256
order replaces it.

---

## 6. Coding procedure

1. Open your assigned incidents from `selected_24.csv`.
2. For each, run the §3 search effort floor **before** coding anything.
3. Fill one row in `coding_sheet_template.csv`, with your `coder_id`.
4. Fill one row per supported claim in `evidence_template.csv`.
5. Do not look at another coder's sheet during Stage 3 double-coding.

Fill every field. Leaving a cell empty is not the same as `not_reported` and
will be read as incomplete work.

---

## 7. Stage 3: calibration protocol

1. Two coders independently code the **same** ≥6 incidents, spanning multiple
   years and varying reporting depth. No discussion while coding.
2. Compare field by field. Record every disagreement.
3. Classify each disagreement:

| Class | Meaning | Action |
| --- | --- | --- |
| `definitional` | The guide is ambiguous or silent | **Revise the guide** — this is the only class that does |
| `missed_source` | One coder found a source the other didn't | Adopt the better-sourced value; tighten the §3 search floor if the miss was systematic |
| `clerical` | Typo, wrong column, mis-keyed code | Fix; no guide change |

4. Revise the guide, bump to v1.1, log the change in §8.
5. Re-code any affected fields in the calibration set under v1.1.
6. Only then code the remaining incidents.

Report both the raw disagreement count and the post-reconciliation agreement.
Report them per field — agreement is expected to be high on
`services_affected` and low on recovery fields, and that contrast is itself a
finding about how these incidents get reported.

---

## 8. Version history

| Version | Date | Change | Driven by |
| --- | --- | --- | --- |
| v1.0 | 2026-12-03 | Initial guide, pre-calibration | — |
| v1.1 | _pending_ | _to be filled after Stage 3 reconciliation_ | _disagreement log_ |

Every row after v1.0 must name the disagreement that caused the change. A
version bump with no disagreement behind it defeats the purpose of the exercise.
