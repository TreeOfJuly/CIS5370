#!/usr/bin/env python3
"""
validate_coding.py - schema and consistency checks for the CIS 5370 coding sheets.

Run this before reconciliation and before analysis. It catches the errors that
otherwise surface as fake disagreements: off-vocabulary codes, a status/date
mismatch, or a coded claim with no evidence row behind it.

  python3 validate_coding.py --coding coding_sheet.csv --evidence evidence.csv

Exit code 0 = clean, 1 = problems found. Stdlib only.
"""

import argparse
import csv
import os
import re
import sys
from collections import defaultdict

STATUSES = {"reported_present", "reported_absent", "not_reported"}
PRECISIONS = {"exact", "month", "relative", "unknown", "n/a"}

SERVICES = {
    "ehr_emr", "imaging_pacs_radiology", "laboratory", "pharmacy",
    "scheduling_registration", "telephony_communications", "patient_portal",
    "billing_revenue_cycle", "network_infrastructure", "other",
}
CARE_EFFECTS = {
    "ambulance_diversion", "ed_closure_or_limits", "appointment_cancellation",
    "procedure_postponement", "patient_transfer", "delayed_diagnostics",
    "extended_wait_times", "service_line_closure", "other",
}
WORKAROUNDS = {
    "paper_charting", "downtime_procedures", "manual_courier", "phone_or_fax",
    "external_referral", "additional_staffing", "other",
}
SOURCE_TYPES = {
    "org_statement", "regulator_notice", "legal_filing", "news_local",
    "news_major", "trade_press", "security_vendor", "actor_leak_site",
}
# Not admissible as evidence for disruption/recovery claims (guide 5).
WEAK_SOURCES = {"actor_leak_site"}

MULTI_FIELDS = {
    "services_affected": SERVICES,
    "care_effects": CARE_EFFECTS,
    "workarounds": WORKAROUNDS,
}
RECOVERY_FIELDS = ["technical_restoration", "operational_resumption"]

EVIDENCE_REQUIRED_FOR = (
    list(MULTI_FIELDS) + RECOVERY_FIELDS + ["continuing_limitation"]
)

DATE_EXACT = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DATE_MONTH = re.compile(r"^\d{4}-\d{2}$")


def norm(s):
    return (s or "").strip().lower()


def split_multi(s):
    return [p.strip().lower() for p in (s or "").split("|") if p.strip()]


def load(path, label):
    if not os.path.exists(path):
        print("ERROR: {} file not found: {}".format(label, path), file=sys.stderr)
        sys.exit(2)
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--coding", "-c", default="coding_sheet.csv")
    p.add_argument("--evidence", "-e", default="evidence.csv")
    p.add_argument("--expect-incidents", type=int, default=None,
                   help="abort unless this many distinct incidents are coded")
    args = p.parse_args()

    coding = load(args.coding, "coding")
    evidence = load(args.evidence, "evidence")

    problems = []
    warnings = []

    # evidence index: (uuid, coder, field) -> rows
    ev = defaultdict(list)
    for i, r in enumerate(evidence, start=2):
        key = (norm(r.get("incident_uuid")), norm(r.get("coder_id")),
               norm(r.get("field")))
        ev[key].append((i, r))

        st = norm(r.get("source_type"))
        if st and st not in SOURCE_TYPES:
            problems.append("evidence row {}: source_type {!r} not in vocabulary"
                            .format(i, r.get("source_type")))
        url = (r.get("source_url") or "").strip()
        if not url:
            problems.append("evidence row {}: no source_url".format(i))
        elif not url.lower().startswith(("http://", "https://")):
            warnings.append("evidence row {}: source_url is not a URL ({!r})"
                            .format(i, url[:60]))
        if not (r.get("quote") or "").strip():
            problems.append("evidence row {}: no supporting quote".format(i))

    seen = set()
    coders = set()

    for i, r in enumerate(coding, start=2):
        uid = norm(r.get("incident_uuid"))
        coder = norm(r.get("coder_id"))
        tag = "row {} [{}/{}]".format(i, uid[:12] or "?", coder or "?")

        if not uid:
            problems.append("{}: no incident_uuid".format(tag))
            continue
        if not coder:
            problems.append("{}: no coder_id".format(tag))
            continue
        coders.add(coder)

        if (uid, coder) in seen:
            problems.append("{}: this coder already has a row for this incident"
                            .format(tag))
        seen.add((uid, coder))

        if norm(r.get("ransomware_confirmed")) not in {"yes", "no", "true", "false", "y", "n"}:
            problems.append("{}: ransomware_confirmed must be yes/no (got {!r})"
                            .format(tag, r.get("ransomware_confirmed")))
        elif norm(r.get("ransomware_confirmed")) in {"no", "false", "n"}:
            problems.append("{}: ransomware_confirmed=no - this incident fails the "
                            "selection criterion and must go back through "
                            "selection (guide 5)".format(tag))

        # multi-valued fields
        for field, vocab in MULTI_FIELDS.items():
            status = norm(r.get(field + "_status"))
            vals = split_multi(r.get(field))
            if status not in STATUSES:
                problems.append("{}: {}_status must be one of {} (got {!r})"
                                .format(tag, field, "/".join(sorted(STATUSES)),
                                        r.get(field + "_status")))
                continue
            bad = [v for v in vals if v not in vocab]
            if bad:
                problems.append("{}: {} has off-vocabulary code(s): {}"
                                .format(tag, field, ", ".join(bad)))
            if status == "reported_present" and not vals:
                problems.append("{}: {}_status is reported_present but {} is empty"
                                .format(tag, field, field))
            if status in {"not_reported", "reported_absent"} and vals:
                problems.append("{}: {}_status is {} but {} lists values"
                                .format(tag, field, status, field))
            if "other" in vals and not (r.get("coder_notes") or "").strip():
                problems.append("{}: {} uses 'other' with no coder_notes "
                                "explanation".format(tag, field))

        # recovery fields
        for field in RECOVERY_FIELDS:
            status = norm(r.get(field + "_status"))
            date = (r.get(field + "_date") or "").strip()
            prec = norm(r.get(field + "_date_precision"))
            if status not in STATUSES:
                problems.append("{}: {}_status must be one of {} (got {!r})"
                                .format(tag, field, "/".join(sorted(STATUSES)),
                                        r.get(field + "_status")))
                continue
            if prec not in PRECISIONS:
                problems.append("{}: {}_date_precision must be one of {} (got {!r})"
                                .format(tag, field, "/".join(sorted(PRECISIONS)),
                                        r.get(field + "_date_precision")))
                continue
            if status != "reported_present":
                if prec != "n/a":
                    problems.append("{}: {}_status is {} so _date_precision must "
                                    "be n/a (got {!r})".format(tag, field, status, prec))
                if date:
                    problems.append("{}: {}_status is {} but a date is given"
                                    .format(tag, field, status))
                continue
            if prec == "exact" and not DATE_EXACT.match(date):
                problems.append("{}: {}_date_precision=exact needs YYYY-MM-DD "
                                "(got {!r})".format(tag, field, date))
            elif prec == "month" and not DATE_MONTH.match(date):
                problems.append("{}: {}_date_precision=month needs YYYY-MM "
                                "(got {!r})".format(tag, field, date))
            elif prec in {"relative", "unknown"} and date:
                problems.append("{}: {}_date_precision={} but a date is given - "
                                "put the anchor in coder_notes"
                                .format(tag, field, prec))
            if prec == "relative" and "relative" not in norm(r.get("coder_notes")) \
                    and not (r.get("coder_notes") or "").strip():
                warnings.append("{}: {} uses relative timing with no anchor in "
                                "coder_notes".format(tag, field))

        # continuing_limitation
        cl_status = norm(r.get("continuing_limitation_status"))
        cl_desc = (r.get("continuing_limitation_desc") or "").strip()
        if cl_status not in STATUSES:
            problems.append("{}: continuing_limitation_status must be one of {} "
                            "(got {!r})".format(tag, "/".join(sorted(STATUSES)),
                                                r.get("continuing_limitation_status")))
        elif cl_status == "reported_present" and not cl_desc:
            problems.append("{}: continuing_limitation is reported_present with "
                            "no description".format(tag))
        elif cl_status != "reported_present" and cl_desc:
            problems.append("{}: continuing_limitation_status is {} but a "
                            "description is given".format(tag, cl_status))

        # guide 4.4: a bare restoration claim must not imply resumption
        if norm(r.get("technical_restoration_status")) == "reported_present" \
                and norm(r.get("operational_resumption_status")) == "reported_present":
            k = (uid, coder, "operational_resumption")
            if k not in ev:
                problems.append("{}: operational_resumption is reported_present "
                                "with no evidence row - a source saying 'systems "
                                "restored' does not support this (guide 4.4)"
                                .format(tag))

        # search effort floor
        if not (r.get("sources_checked") or "").strip():
            any_nr = any(norm(r.get(f + "_status")) == "not_reported"
                         for f in list(MULTI_FIELDS) + RECOVERY_FIELDS
                         + ["continuing_limitation"])
            if any_nr:
                problems.append("{}: has not_reported codes but sources_checked "
                                "is empty - a not_reported code needs a search "
                                "record (guide 3)".format(tag))

        # evidence coverage
        for field in EVIDENCE_REQUIRED_FOR:
            status = norm(r.get(field + "_status"))
            if status in {"reported_present", "reported_absent"}:
                rows = ev.get((uid, coder, field), [])
                if not rows:
                    problems.append("{}: {} is {} but has no evidence row"
                                    .format(tag, field, status))
                else:
                    strong = [x for x in rows
                              if norm(x[1].get("source_type")) not in WEAK_SOURCES]
                    if not strong:
                        problems.append(
                            "{}: {} rests only on a leak-site source - not "
                            "admissible for disruption or recovery claims; code "
                            "not_reported (guide 5)".format(tag, field))

    # orphan evidence
    coded_keys = {(u, c) for (u, c) in seen}
    for (uid, coder, field), rows in ev.items():
        if (uid, coder) not in coded_keys:
            problems.append("evidence row {}: no coding row for incident {} / "
                            "coder {}".format(rows[0][0], uid[:12], coder))

    incidents = {u for u, _ in seen}
    print("Coding sheet : {} ({} rows)".format(args.coding, len(coding)))
    print("Evidence     : {} ({} rows)".format(args.evidence, len(evidence)))
    print("Coders       : {}".format(", ".join(sorted(coders)) or "(none)"))
    print("Incidents    : {}".format(len(incidents)))

    doubles = defaultdict(set)
    for u, c in seen:
        doubles[u].add(c)
    dbl = sorted(u for u, cs in doubles.items() if len(cs) > 1)
    print("Double-coded : {}".format(len(dbl)))
    if dbl and len(dbl) < 6:
        warnings.append("only {} incident(s) double-coded - Stage 3 requires at "
                        "least 6".format(len(dbl)))

    if args.expect_incidents is not None and len(incidents) != args.expect_incidents:
        problems.append("expected {} distinct incidents, found {}"
                        .format(args.expect_incidents, len(incidents)))

    if warnings:
        print("\nWarnings ({}):".format(len(warnings)))
        for w in warnings:
            print("  - " + w)

    if problems:
        print("\nPROBLEMS ({}):".format(len(problems)))
        for pr in problems:
            print("  - " + pr)
        print("\nFix these before reconciliation - they produce fake "
              "disagreements that waste calibration time.")
        return 1

    print("\nClean. No schema or consistency problems found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
