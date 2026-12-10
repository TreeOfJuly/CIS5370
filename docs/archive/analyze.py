#!/usr/bin/env python3
"""
analyze.py - Stage 4 comparative analysis for the CIS 5370 final project.

Turns the reconciled coding sheet into the tables the report and slides need:

  1. Service disruption frequency            which services failed, how often
  2. Service-to-workflow disruption matrix   services x care-delivery effects
  3. Workaround table                        workarounds, and the services they follow
  4. Recovery trajectory                     technical restoration vs operational
                                             resumption vs continuing limitations,
                                             with days-to-restoration where dates allow
  5. Reporting gaps                          not_reported rate per attribute

Outputs markdown (paste into the ACM report) and one CSV per table.

  python3 analyze.py --coding coding_sheet.csv --selected selected_24.csv

Counts are over incidents, never over sources or coder-rows. Nothing is
imputed: a field no source addressed stays not_reported and is reported as
such. Stdlib only.
"""

import argparse
import csv
import os
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date

SERVICE_LABELS = {
    "ehr_emr": "EHR / EMR",
    "imaging_pacs_radiology": "Imaging / PACS",
    "laboratory": "Laboratory",
    "pharmacy": "Pharmacy",
    "scheduling_registration": "Scheduling / registration",
    "telephony_communications": "Telephony / comms",
    "patient_portal": "Patient portal",
    "billing_revenue_cycle": "Billing / revenue cycle",
    "network_infrastructure": "Network (unspecified)",
    "other": "Other",
}
EFFECT_LABELS = {
    "ambulance_diversion": "Ambulance diversion",
    "ed_closure_or_limits": "ED closure / limits",
    "appointment_cancellation": "Appointment cancellation",
    "procedure_postponement": "Procedure postponement",
    "patient_transfer": "Patient transfer",
    "delayed_diagnostics": "Delayed diagnostics",
    "extended_wait_times": "Extended wait times",
    "service_line_closure": "Service line closure",
    "other": "Other",
}
WORKAROUND_LABELS = {
    "paper_charting": "Paper charting",
    "downtime_procedures": "Downtime procedures",
    "manual_courier": "Manual courier",
    "phone_or_fax": "Phone / fax",
    "external_referral": "External referral",
    "additional_staffing": "Additional staffing",
    "other": "Other",
}

GAP_FIELDS = [
    ("services_affected_status", "Services affected"),
    ("care_effects_status", "Care-delivery effect"),
    ("workarounds_status", "Workaround"),
    ("technical_restoration_status", "Technical restoration"),
    ("operational_resumption_status", "Operational resumption"),
    ("continuing_limitation_status", "Continuing limitation"),
]

CONSENSUS_IDS = {"consensus", "final", "resolved", "agreed"}


def norm(s):
    return (s or "").strip().lower()


def split_multi(s):
    return [p.strip().lower() for p in (s or "").split("|") if p.strip()]


def parse_date(s):
    s = (s or "").strip()
    if not s:
        return None
    parts = s.split("-")
    try:
        if len(parts) == 3:
            return date(int(parts[0]), int(parts[1]), int(parts[2]))
        if len(parts) == 2:
            return date(int(parts[0]), int(parts[1]), 1)
    except ValueError:
        return None
    return None


def load(path, required=True):
    if not os.path.exists(path):
        if required:
            print("ERROR: file not found: " + path, file=sys.stderr)
            sys.exit(2)
        return []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |",
           "| " + " | ".join("---" for _ in headers) + " |"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(out)


def pct(n, d):
    return "{:.0f}%".format(100.0 * n / d) if d else "-"


def write_csv(path, headers, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def pick_rows(coding):
    """One row per incident: a consensus row if present, else the sole coder's."""
    by_incident = defaultdict(list)
    for r in coding:
        uid = norm(r.get("incident_uuid"))
        if uid:
            by_incident[uid].append(r)

    chosen, unreconciled = {}, []
    for uid, rows in by_incident.items():
        cons = [r for r in rows if norm(r.get("coder_id")) in CONSENSUS_IDS]
        if cons:
            chosen[uid] = cons[0]
        elif len(rows) == 1:
            chosen[uid] = rows[0]
        else:
            chosen[uid] = sorted(rows, key=lambda r: norm(r.get("coder_id")))[0]
            unreconciled.append((uid, sorted(norm(r.get("coder_id")) for r in rows)))
    return chosen, unreconciled


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--coding", "-c", default="coding_sheet.csv")
    p.add_argument("--selected", "-s", default="selected_24.csv",
                   help="selection output, used for incident dates")
    p.add_argument("--outdir", "-o", default="analysis")
    p.add_argument("--markdown", "-m", default="analysis/tables.md")
    args = p.parse_args()

    coding = load(args.coding)
    selected = load(args.selected, required=False)
    if not coding:
        print("ERROR: coding sheet is empty", file=sys.stderr)
        return 2

    os.makedirs(args.outdir, exist_ok=True)

    chosen, unreconciled = pick_rows(coding)
    N = len(chosen)

    # incident dates from the selection output, for duration analysis
    inc_date = {}
    if selected:
        ucol = next((c for c in ("uuid", "incident_uuid", "id")
                     if c in selected[0]), None)
        dcol = next((c for c in ("incident-date", "incident_date", "date")
                     if c in selected[0]), None)
        if ucol and dcol:
            for r in selected:
                d = parse_date(r.get(dcol))
                if d:
                    inc_date[norm(r.get(ucol))] = d

    md = ["# Stage 4 — Comparative Analysis",
          "",
          "Incidents analyzed: **{}**. Counts are over incidents, not over "
          "sources or coder rows.".format(N), ""]

    if unreconciled:
        msg = ("{} incident(s) still have two unreconciled codings; the "
               "alphabetically first coder's row was used. Reconcile them "
               "before using these numbers.".format(len(unreconciled)))
        print("WARNING: " + msg, file=sys.stderr)
        md += ["> **Warning:** " + msg, ""]

    # ---- 1. service disruption frequency ---------------------------------
    svc_counts = Counter()
    svc_status = Counter()
    for r in chosen.values():
        svc_status[norm(r.get("services_affected_status"))] += 1
        for s in split_multi(r.get("services_affected")):
            svc_counts[s] += 1

    rows = [[SERVICE_LABELS.get(s, s), c, pct(c, N)]
            for s, c in sorted(svc_counts.items(), key=lambda x: (-x[1], x[0]))]
    md += ["## 1. Service disruption frequency", "",
           md_table(["Service", "Incidents (n/{})".format(N), "Share"], rows), ""]
    write_csv(os.path.join(args.outdir, "service_frequency.csv"),
              ["service", "incidents", "total"],
              [[s, c, N] for s, c in sorted(svc_counts.items(), key=lambda x: -x[1])])

    # ---- 2. service-to-workflow matrix -----------------------------------
    matrix = defaultdict(Counter)
    for r in chosen.values():
        svcs = split_multi(r.get("services_affected"))
        effs = split_multi(r.get("care_effects"))
        for s in svcs:
            for e in effs:
                matrix[s][e] += 1

    eff_seen = sorted({e for row in matrix.values() for e in row})
    if eff_seen:
        headers = ["Service"] + [EFFECT_LABELS.get(e, e) for e in eff_seen] + ["Total"]
        rows = []
        for s in sorted(matrix, key=lambda x: -svc_counts[x]):
            cells = [matrix[s].get(e, 0) for e in eff_seen]
            rows.append([SERVICE_LABELS.get(s, s)] + cells + [sum(cells)])
        md += ["## 2. Service-to-workflow disruption matrix", "",
               "Cell = incidents where that service was disrupted **and** that "
               "care-delivery effect was reported. Co-occurrence within an "
               "incident; not a causal claim.", "",
               md_table(headers, rows), ""]
        write_csv(os.path.join(args.outdir, "service_effect_matrix.csv"),
                  ["service"] + eff_seen,
                  [[s] + [matrix[s].get(e, 0) for e in eff_seen]
                   for s in sorted(matrix)])
    else:
        md += ["## 2. Service-to-workflow disruption matrix", "",
               "No incident has both a service and a care effect coded "
               "`reported_present`. That is itself a reporting-gap finding.", ""]

    # ---- 3. workarounds ---------------------------------------------------
    wa_counts = Counter()
    wa_by_service = defaultdict(Counter)
    for r in chosen.values():
        was = split_multi(r.get("workarounds"))
        for w in was:
            wa_counts[w] += 1
            for s in split_multi(r.get("services_affected")):
                wa_by_service[w][s] += 1

    if wa_counts:
        rows = []
        for w, c in sorted(wa_counts.items(), key=lambda x: (-x[1], x[0])):
            top = wa_by_service[w].most_common(2)
            paired = ", ".join("{} ({})".format(SERVICE_LABELS.get(s, s), n)
                               for s, n in top) or "-"
            rows.append([WORKAROUND_LABELS.get(w, w), c, pct(c, N), paired])
        md += ["## 3. Workarounds", "",
               md_table(["Workaround", "Incidents (n/{})".format(N), "Share",
                         "Most often alongside"], rows), ""]
        write_csv(os.path.join(args.outdir, "workarounds.csv"),
                  ["workaround", "incidents", "total"],
                  [[w, c, N] for w, c in sorted(wa_counts.items(), key=lambda x: -x[1])])

    # ---- 4. recovery trajectory ------------------------------------------
    recov = {}
    for field in ("technical_restoration", "operational_resumption",
                  "continuing_limitation"):
        recov[field] = Counter(norm(r.get(field + "_status"))
                               for r in chosen.values())

    rows = []
    for field, label in (("technical_restoration", "Technical restoration"),
                         ("operational_resumption", "Operational resumption"),
                         ("continuing_limitation", "Continuing limitation")):
        c = recov[field]
        rows.append([label,
                     c.get("reported_present", 0),
                     c.get("reported_absent", 0),
                     c.get("not_reported", 0),
                     pct(c.get("not_reported", 0), N)])
    md += ["## 4. Recovery trajectory", "",
           md_table(["Milestone", "Reported present", "Reported absent",
                     "Not reported", "Gap rate"], rows), ""]
    write_csv(os.path.join(args.outdir, "recovery_trajectory.csv"),
              ["milestone", "reported_present", "reported_absent", "not_reported"],
              [[r[0], r[1], r[2], r[3]] for r in rows])

    # both milestones present = the restoration/resumption distinction is visible
    both = sum(1 for r in chosen.values()
               if norm(r.get("technical_restoration_status")) == "reported_present"
               and norm(r.get("operational_resumption_status")) == "reported_present")
    tech_only = sum(1 for r in chosen.values()
                    if norm(r.get("technical_restoration_status")) == "reported_present"
                    and norm(r.get("operational_resumption_status")) != "reported_present")
    md += ["Incidents reporting **both** technical restoration and operational "
           "resumption: **{}/{}**. Reporting technical restoration only: "
           "**{}/{}**.".format(both, N, tech_only, N), "",
           "Where only technical restoration is reported, no public source "
           "establishes when care delivery returned to normal. These are coded "
           "`not_reported`, never inferred from the restoration date.", ""]

    # duration, where both dates are available
    durations = []
    for uid, r in chosen.items():
        if norm(r.get("technical_restoration_status")) != "reported_present":
            continue
        if norm(r.get("technical_restoration_date_precision")) != "exact":
            continue
        d_rest = parse_date(r.get("technical_restoration_date"))
        d_inc = inc_date.get(uid)
        if d_rest and d_inc and d_rest >= d_inc:
            durations.append((d_rest - d_inc).days)

    md += ["### Days from incident to technical restoration", ""]
    if durations:
        durations.sort()
        md += [md_table(["Statistic", "Days"], [
            ["n (exact dates on both ends)", len(durations)],
            ["Minimum", durations[0]],
            ["Median", "{:.1f}".format(statistics.median(durations))],
            ["Maximum", durations[-1]],
        ]), "",
            "Computed only where the incident date and an `exact`-precision "
            "restoration date are both available ({} of {} incidents). Not a "
            "population estimate.".format(len(durations), N), ""]
        write_csv(os.path.join(args.outdir, "restoration_durations.csv"),
                  ["incident_uuid", "days"],
                  [[u, (parse_date(chosen[u].get("technical_restoration_date"))
                        - inc_date[u]).days]
                   for u in chosen
                   if u in inc_date
                   and norm(chosen[u].get("technical_restoration_date_precision")) == "exact"
                   and parse_date(chosen[u].get("technical_restoration_date"))
                   and parse_date(chosen[u].get("technical_restoration_date")) >= inc_date[u]])
    else:
        md += ["No incident has an exact-precision restoration date paired with "
               "a known incident date, so no duration can be computed. Report "
               "this as a finding about date reporting rather than omitting the "
               "section.", ""]

    # ---- 5. reporting gaps -------------------------------------------------
    rows = []
    for field, label in GAP_FIELDS:
        c = Counter(norm(r.get(field)) for r in chosen.values())
        nr = c.get("not_reported", 0)
        rows.append([label, c.get("reported_present", 0),
                     c.get("reported_absent", 0), nr, pct(nr, N)])
    md += ["## 5. Reporting gaps", "",
           "`not_reported` means no source addressed the attribute. "
           "`reported_absent` means a source stated it did not occur. The "
           "distinction is the project's central methodological commitment.", "",
           md_table(["Attribute", "Reported present", "Reported absent",
                     "Not reported", "Gap rate"], rows), ""]
    write_csv(os.path.join(args.outdir, "reporting_gaps.csv"),
              ["attribute", "reported_present", "reported_absent", "not_reported"],
              [[r[0], r[1], r[2], r[3]] for r in rows])

    worst = max(rows, key=lambda r: r[3])
    best = min(rows, key=lambda r: r[3])
    md += ["Least-reported attribute: **{}** — no source addressed it in {} of "
           "{} incidents. Best-reported: **{}**, unaddressed in {} of {}.".format(
               worst[0], worst[3], N, best[0], best[3], N), "",
           "---", "",
           "_Generated by `analyze.py`. Every figure traces to a coded row with "
           "a source URL and excerpt in the evidence file._", ""]

    text = "\n".join(md)
    os.makedirs(os.path.dirname(args.markdown) or ".", exist_ok=True)
    with open(args.markdown, "w", encoding="utf-8") as f:
        f.write(text)

    print(text)
    print("\n" + "=" * 70)
    print("Wrote {}".format(args.markdown))
    print("Wrote CSVs to {}/".format(args.outdir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
