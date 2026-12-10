#!/usr/bin/env python3
"""
agreement.py - Stage 3 inter-coder agreement for the CIS 5370 final project.

Compares independently-coded rows for the same incident and reports where the
coders agreed, where they did not, and how strongly - then writes a
disagreement log for reconciliation.

  python3 agreement.py compare --coding coding_sheet.csv
  python3 agreement.py summarize --log disagreements_resolved.csv

Metrics by field type:
  single-value categorical  percent agreement + Cohen's kappa
  multi-label (pipe-separated)  exact-set match + mean Jaccard
  dates  exact match, plus agreement within a tolerance in days

Stdlib only. Python 3.8+.
"""

import argparse
import csv
import itertools
import os
import sys
from collections import Counter, defaultdict
from datetime import date

SINGLE_VALUE_FIELDS = [
    "ransomware_confirmed",
    "services_affected_status",
    "care_effects_status",
    "workarounds_status",
    "technical_restoration_status",
    "technical_restoration_date_precision",
    "operational_resumption_status",
    "operational_resumption_date_precision",
    "continuing_limitation_status",
]
MULTI_FIELDS = ["services_affected", "care_effects", "workarounds"]
DATE_FIELDS = ["technical_restoration_date", "operational_resumption_date"]

DISAGREEMENT_CLASSES = {"definitional", "missed_source", "clerical"}


def norm(s):
    return (s or "").strip().lower()


def split_multi(s):
    return frozenset(p.strip().lower() for p in (s or "").split("|") if p.strip())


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


def load(path):
    if not os.path.exists(path):
        print("ERROR: file not found: " + path, file=sys.stderr)
        sys.exit(2)
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def cohens_kappa(pairs):
    """
    pairs: list of (value_a, value_b). Returns (kappa, note).
    kappa is None when it is undefined - which happens whenever both coders
    used a single category throughout, a common case at N=6.
    """
    n = len(pairs)
    if n == 0:
        return None, "no items"
    po = sum(1 for a, b in pairs if a == b) / n
    ca = Counter(a for a, _ in pairs)
    cb = Counter(b for _, b in pairs)
    cats = set(ca) | set(cb)
    pe = sum((ca[c] / n) * (cb[c] / n) for c in cats)
    if abs(1 - pe) < 1e-12:
        if po == 1.0:
            return None, "undefined: both coders used one category and agreed on every item"
        return None, "undefined: expected agreement is 1.0"
    return (po - pe) / (1 - pe), ""


def jaccard(a, b):
    if not a and not b:
        return 1.0
    u = a | b
    return len(a & b) / len(u) if u else 1.0


# --------------------------------------------------------------------------

def cmd_compare(args):
    rows = load(args.coding)
    if not rows:
        print("ERROR: coding sheet is empty", file=sys.stderr)
        return 2

    by_incident = defaultdict(dict)
    meta = {}
    for r in rows:
        uid = norm(r.get("incident_uuid"))
        coder = norm(r.get("coder_id"))
        if not uid or not coder:
            continue
        if coder in by_incident[uid]:
            print("ERROR: coder {!r} has two rows for incident {}. Run "
                  "validate_coding.py first.".format(coder, uid[:12]), file=sys.stderr)
            return 2
        by_incident[uid][coder] = r
        meta.setdefault(uid, (r.get("year", ""), r.get("victim", "")))

    multi = {u: c for u, c in by_incident.items() if len(c) >= 2}
    print("Coding sheet : {} ({} rows)".format(args.coding, len(rows)))
    print("Incidents    : {}".format(len(by_incident)))
    print("Double-coded : {}".format(len(multi)))

    if not multi:
        print("\nNo incident has two independent codings. Nothing to compare.")
        return 1
    if len(multi) < 6:
        print("\nNOTE: Stage 3 asks for at least 6 double-coded incidents. "
              "You have {}.".format(len(multi)))

    # build comparison pairs
    comparisons = []   # (uid, coder_a, coder_b, row_a, row_b)
    for uid, coders in sorted(multi.items()):
        for a, b in itertools.combinations(sorted(coders), 2):
            comparisons.append((uid, a, b, coders[a], coders[b]))

    pair_counts = Counter((a, b) for _, a, b, _, _ in comparisons)
    print("Coder pairs  : " + ", ".join(
        "{}/{} ({})".format(a, b, n) for (a, b), n in sorted(pair_counts.items())))

    disagreements = []
    results = []

    # --- single-value categorical ------------------------------------------
    for field in SINGLE_VALUE_FIELDS:
        pairs = []
        for uid, a, b, ra, rb in comparisons:
            va, vb = norm(ra.get(field)), norm(rb.get(field))
            if va == "" and vb == "":
                continue
            pairs.append((va, vb))
            if va != vb:
                disagreements.append({
                    "incident_uuid": uid, "year": meta[uid][0], "victim": meta[uid][1],
                    "field": field, "field_type": "categorical",
                    "coder_a": a, "value_a": ra.get(field, ""),
                    "coder_b": b, "value_b": rb.get(field, ""),
                    "class": "", "resolved_value": "", "guide_change": "", "resolution_note": "",
                })
        if not pairs:
            continue
        agree = sum(1 for x, y in pairs if x == y)
        k, note = cohens_kappa(pairs)
        results.append({
            "field": field, "type": "categorical", "n": len(pairs),
            "agree": agree, "pct": 100.0 * agree / len(pairs),
            "stat": "kappa", "value": k, "note": note,
        })

    # --- multi-label --------------------------------------------------------
    for field in MULTI_FIELDS:
        n = exact = 0
        jsum = 0.0
        for uid, a, b, ra, rb in comparisons:
            sa, sb = split_multi(ra.get(field)), split_multi(rb.get(field))
            if not sa and not sb:
                # both empty: only meaningful if both statuses are non-present
                if norm(ra.get(field + "_status")) == norm(rb.get(field + "_status")):
                    continue
            n += 1
            j = jaccard(sa, sb)
            jsum += j
            if sa == sb:
                exact += 1
            else:
                only_a = sorted(sa - sb)
                only_b = sorted(sb - sa)
                disagreements.append({
                    "incident_uuid": uid, "year": meta[uid][0], "victim": meta[uid][1],
                    "field": field, "field_type": "multi_label",
                    "coder_a": a, "value_a": ra.get(field, ""),
                    "coder_b": b, "value_b": rb.get(field, ""),
                    "class": "", "resolved_value": "", "guide_change": "",
                    "resolution_note": "only {}: {} | only {}: {}".format(
                        a, ",".join(only_a) or "-", b, ",".join(only_b) or "-"),
                })
        if n:
            results.append({
                "field": field, "type": "multi-label", "n": n,
                "agree": exact, "pct": 100.0 * exact / n,
                "stat": "mean Jaccard", "value": jsum / n, "note": "",
            })

    # --- dates --------------------------------------------------------------
    for field in DATE_FIELDS:
        n = exact = within = 0
        for uid, a, b, ra, rb in comparisons:
            raw_a = (ra.get(field) or "").strip()
            raw_b = (rb.get(field) or "").strip()
            if not raw_a and not raw_b:
                continue
            n += 1
            if raw_a == raw_b:
                exact += 1
                within += 1
                continue
            da, db = parse_date(raw_a), parse_date(raw_b)
            close = da and db and abs((da - db).days) <= args.date_tolerance
            if close:
                within += 1
            disagreements.append({
                "incident_uuid": uid, "year": meta[uid][0], "victim": meta[uid][1],
                "field": field, "field_type": "date",
                "coder_a": a, "value_a": raw_a,
                "coder_b": b, "value_b": raw_b,
                "class": "", "resolved_value": "", "guide_change": "",
                "resolution_note": ("within {} days".format(args.date_tolerance)
                                    if close else "differ by more than {} days".format(
                                        args.date_tolerance)),
            })
        if n:
            results.append({
                "field": field, "type": "date", "n": n,
                "agree": exact, "pct": 100.0 * exact / n,
                "stat": "within {}d".format(args.date_tolerance),
                "value": within / n, "note": "",
            })

    # --- report -------------------------------------------------------------
    print("\n" + "=" * 78)
    print("PER-FIELD AGREEMENT")
    print("=" * 78)
    print("{:<40} {:>4} {:>7} {:>8} {:>8}".format("field", "n", "agree", "%", "stat"))
    print("-" * 78)
    for r in results:
        val = "n/a" if r["value"] is None else "{:.3f}".format(r["value"])
        print("{:<40} {:>4} {:>7} {:>7.1f}% {:>8}".format(
            r["field"], r["n"], r["agree"], r["pct"], val))
        if r["note"]:
            print("{:<40}      {}".format("", r["note"]))

    tot_n = sum(r["n"] for r in results)
    tot_a = sum(r["agree"] for r in results)
    print("-" * 78)
    print("{:<40} {:>4} {:>7} {:>7.1f}%".format(
        "OVERALL (field-level)", tot_n, tot_a,
        100.0 * tot_a / tot_n if tot_n else 0.0))

    print("\nStat column: Cohen's kappa for categorical fields, mean Jaccard "
          "for multi-label,\nproportion within {} days for dates."
          .format(args.date_tolerance))
    if len(multi) < 15:
        print("\nREPORTING NOTE: with {} double-coded incident(s), kappa is "
              "unstable and a single\nflipped code moves it substantially. "
              "Report percent agreement alongside kappa\nand state n. Do not "
              "report kappa alone.".format(len(multi)))

    undefined = [r["field"] for r in results
                 if r["stat"] == "kappa" and r["value"] is None]
    if undefined:
        print("\nKappa undefined for: {}".format(", ".join(undefined)))
        print("This means both coders used a single category throughout - "
              "kappa has no\nvariance to correct for. Report percent "
              "agreement for these fields and say why.")

    # --- disagreement log ---------------------------------------------------
    print("\n" + "=" * 78)
    print("DISAGREEMENTS: {}".format(len(disagreements)))
    print("=" * 78)
    if disagreements:
        by_field = Counter(d["field"] for d in disagreements)
        for f, c in by_field.most_common():
            print("  {:<42} {}".format(f, c))

        cols = ["incident_uuid", "year", "victim", "field", "field_type",
                "coder_a", "value_a", "coder_b", "value_b",
                "class", "resolved_value", "guide_change", "resolution_note"]
        if os.path.exists(args.out) and not args.force:
            import shutil
            from datetime import datetime
            bak = "{}.{}.bak".format(args.out, datetime.now().strftime("%Y%m%d-%H%M%S"))
            shutil.copy2(args.out, bak)
            print("\n  backed up existing {} -> {}".format(args.out, bak))
        with open(args.out, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(disagreements)
        print("\nWrote {} ({} rows)".format(args.out, len(disagreements)))
        print("\nFill in for each row:")
        print("  class           definitional | missed_source | clerical")
        print("  resolved_value  the agreed value")
        print("  guide_change    yes/no - only 'definitional' rows should say yes")
        print("  resolution_note one line on why")
        print("\nThen: python3 agreement.py summarize --log {}".format(args.out))
    else:
        print("  none - the coders agreed on every compared field.")
        print("\n  With a small n this is worth stating plainly in the report "
              "rather than\n  presented as strong evidence of reliability.")
    return 0


# --------------------------------------------------------------------------

def cmd_summarize(args):
    rows = load(args.log)
    if not rows:
        print("Log is empty - no disagreements to summarize.")
        return 0

    unclassified = [r for r in rows if norm(r.get("class")) not in DISAGREEMENT_CLASSES]
    by_class = Counter(norm(r.get("class")) for r in rows
                       if norm(r.get("class")) in DISAGREEMENT_CLASSES)
    by_field_class = defaultdict(Counter)
    for r in rows:
        c = norm(r.get("class"))
        if c in DISAGREEMENT_CLASSES:
            by_field_class[r.get("field", "?")][c] += 1

    print("Disagreement log : {} ({} rows)".format(args.log, len(rows)))
    print("Classified       : {}".format(len(rows) - len(unclassified)))

    if unclassified:
        print("\n{} row(s) still unclassified:".format(len(unclassified)))
        for r in unclassified[:10]:
            print("  {} / {} (class={!r})".format(
                (r.get("incident_uuid") or "")[:12], r.get("field"), r.get("class")))
        if len(unclassified) > 10:
            print("  ... and {} more".format(len(unclassified) - 10))
        print("\nClassify every row before reporting. Valid: {}".format(
            ", ".join(sorted(DISAGREEMENT_CLASSES))))

    print("\nBy class:")
    for c in sorted(DISAGREEMENT_CLASSES):
        print("  {:<16} {}".format(c, by_class.get(c, 0)))

    if by_field_class:
        print("\nBy field:")
        for f in sorted(by_field_class):
            parts = ", ".join("{}={}".format(k, v)
                              for k, v in sorted(by_field_class[f].items()))
            print("  {:<42} {}".format(f, parts))

    definitional = [r for r in rows if norm(r.get("class")) == "definitional"]
    flagged = [r for r in rows if norm(r.get("guide_change")) in {"yes", "y", "true"}]
    bad_flag = [r for r in flagged if norm(r.get("class")) != "definitional"]

    print("\nGuide revision:")
    print("  definitional disagreements : {}".format(len(definitional)))
    print("  rows flagged guide_change  : {}".format(len(flagged)))
    if bad_flag:
        print("\n  {} row(s) flagged for a guide change but not classed "
              "'definitional'.".format(len(bad_flag)))
        print("  Only an ambiguous or silent guide justifies a revision; a "
              "missed source or\n  a typo does not.")
    missing_flag = [r for r in definitional
                    if norm(r.get("guide_change")) not in {"yes", "y", "true"}]
    if missing_flag:
        print("\n  {} definitional disagreement(s) with no guide_change flag. "
              "Either the guide\n  needs a rule for them, or they were "
              "misclassified.".format(len(missing_flag)))

    if definitional:
        print("\n  Fields driving the v1.1 revision:")
        for f, c in Counter(r.get("field") for r in definitional).most_common():
            print("    {:<40} {}".format(f, c))
        print("\n  Add a rule to CODING_GUIDE.md for each, bump to v1.1, log "
              "it in section 8,\n  then re-code the affected fields.")
    else:
        print("\n  No definitional disagreements - the guide needs no revision. "
              "Say so\n  explicitly in the report; 'no change required' is a "
              "legitimate calibration\n  outcome, but only if you ran the "
              "comparison.")
    return 0


# --------------------------------------------------------------------------

def main():
    p = argparse.ArgumentParser(
        description="Stage 3 inter-coder agreement (CIS 5370 final project).",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = p.add_subparsers(dest="cmd")

    c = sub.add_parser("compare", help="compare independent codings, emit disagreement log")
    c.add_argument("--coding", "-c", default="coding_sheet.csv")
    c.add_argument("--out", "-o", default="disagreements.csv")
    c.add_argument("--date-tolerance", type=int, default=3,
                   help="days within which two dates count as agreeing (default 3)")
    c.add_argument("--force", action="store_true", help="overwrite without a .bak copy")
    c.set_defaults(func=cmd_compare)

    s = sub.add_parser("summarize", help="summarize a filled-in disagreement log")
    s.add_argument("--log", "-l", default="disagreements.csv")
    s.set_defaults(func=cmd_summarize)

    args = p.parse_args()
    if not getattr(args, "cmd", None):
        p.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
