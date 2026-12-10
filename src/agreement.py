#!/usr/bin/env python3
"""
agreement.py - Stage 3 inter-coder agreement on the team's 14-column schema.

Retargeted from the v1 template schema (kept in backups/v1_template_schema/).

  python3 agreement.py derive   --sheet dc.xlsx --coder-column
  python3 agreement.py compare  --first select_24.xlsx --second dc.xlsx \
                                --first-coder Julio --second-coder Ernesto
  python3 agreement.py compare  --sheet dc.xlsx --coder-column      # both coders in one tab

The schema records prose, and kappa is defined over categories, so agreement is
computed on categories DERIVED from each coder's text by the published rules in
schema14.py. Every derived value is printed with the substring that produced it,
so the derivation is auditable rather than taken on trust.

Metrics by field:
  services        set-valued  -> Jaccard per incident, mean across incidents
  effect          single      -> raw agreement + Cohen's kappa
  workaround      single      -> raw agreement + Cohen's kappa
  recovery date   date        -> exact, and within a tolerance in days

The script will not print a kappa it cannot compute. When both coders use a
single category throughout, kappa is mathematically undefined (expected
agreement = 1), and saying so is the correct result - not 0.0, and not 1.0.

Stdlib only (openpyxl only to read .xlsx).
"""
import argparse, sys, os, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import schema14 as S
from datetime import date

UNCLEAR = "UNCLEAR"

# --------------------------------------------------------------- utilities ---
def cohen_kappa(pairs):
    """pairs = [(a_label, b_label), ...]. Returns (kappa, po, pe, note)."""
    n = len(pairs)
    if n == 0:
        return None, None, None, "no comparable items"
    labels = sorted({l for p in pairs for l in p})
    po = sum(1 for a, b in pairs if a == b) / n
    pe = 0.0
    for l in labels:
        pa = sum(1 for a, _ in pairs if a == l) / n
        pb = sum(1 for _, b in pairs if b == l) / n
        pe += pa * pb
    if abs(1.0 - pe) < 1e-12:
        return None, po, pe, ("kappa undefined: both coders used a single category "
                              "throughout, so expected agreement is 1.0")
    return (po - pe) / (1.0 - pe), po, pe, ""

def jaccard(a, b):
    if not a and not b:
        return None            # neither coder recorded a service - not agreement
    u = a | b
    return len(a & b) / len(u) if u else None

def days_apart(d1, d2):
    try:
        y1, m1, dd1 = (int(x) for x in d1.split("-"))
        y2, m2, dd2 = (int(x) for x in d2.split("-"))
        return abs((date(y1, m1, dd1) - date(y2, m2, dd2)).days)
    except Exception:
        return None

def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None

# ------------------------------------------------------------------ loading --
def load_by_coder(paths_and_names, coder_column):
    """Returns {coder: {key: row}} and {key: label}."""
    by_coder, labels = {}, {}
    for path, forced_name in paths_and_names:
        for row in S.read_sheet(path):
            if all(S.is_blank(row.get(c, "")) for c in S.COLUMNS):
                continue
            who = S.norm(row.get(S.CODER, "")) if coder_column else ""
            who = who or forced_name or os.path.basename(path)
            k = S.key_of(row)
            if not k or k == ":":
                continue
            by_coder.setdefault(who, {})[k] = row
            labels[k] = S.label_of(row)
    return by_coder, labels

# ------------------------------------------------------------------ derive ---
def cmd_derive(a):
    rows = S.read_sheet(a.sheet)
    print(f"\nDerived judgments - {os.path.basename(a.sheet)}\n")
    for row in rows:
        if all(S.is_blank(row.get(c, "")) for c in S.COLUMNS):
            continue
        who = S.norm(row.get(S.CODER, "")) if a.coder_column else ""
        d = S.derive_row(row)
        head = f"{S.label_of(row)}" + (f"  [{who}]" if who else "")
        print(head)
        svc = ", ".join(f"{k} <- \"{v}\"" for k, v in sorted(d["services_evidence"].items())) or "(none derived)"
        print(f"    services      {svc}")
        print(f"    effect        {d['effect']}" + (f" <- \"{d['effect_evidence']}\"" if d["effect_evidence"] else ""))
        print(f"    workaround    {d['workaround']}" + (f" <- \"{d['workaround_evidence']}\"" if d["workaround_evidence"] else ""))
        print(f"    recovery date {d['recovery_date'] or '(none found)'}" + (f" <- \"{d['recovery_evidence']}\"" if d["recovery_evidence"] else ""))
        print()
    return 0

# ----------------------------------------------------------------- compare ---
def cmd_compare(a):
    srcs = []
    if a.sheet:
        srcs.append((a.sheet, None))
    if a.first:
        srcs.append((a.first, a.first_coder))
    if a.second:
        srcs.append((a.second, a.second_coder))
    if not srcs:
        print("give --sheet, or --first and --second", file=sys.stderr); return 2

    by_coder, labels = load_by_coder(srcs, a.coder_column or bool(a.sheet))
    names = sorted(by_coder)
    if len(names) < 2:
        print(f"\nonly one coder found ({names or 'none'}) - nothing to compare.")
        print("the second read has to exist before agreement can be computed.\n")
        return 1
    if len(names) > 2:
        print(f"note: {len(names)} coders found {names}; comparing the first two", file=sys.stderr)
    A, B = names[0], names[1]
    shared = sorted(set(by_coder[A]) & set(by_coder[B]), key=lambda k: labels.get(k, k))

    print(f"\nInter-coder agreement: {A} vs {B}")
    print(f"double-coded incidents in common: {len(shared)}\n")
    if not shared:
        print("no incident was coded by both - check that the hashes match.\n")
        return 1

    jac, eff_pairs, wrk_pairs, dates = [], [], [], []
    unclear = []
    print("per-incident:\n")
    for k in shared:
        ra, rb = by_coder[A][k], by_coder[B][k]
        da, db = S.derive_row(ra), S.derive_row(rb)
        lab = labels.get(k, k)
        j = jaccard(da["services"], db["services"]); jac.append(j)
        agree_eff = da["effect"] == db["effect"]
        agree_wrk = da["workaround"] == db["workaround"]
        if UNCLEAR in (da["effect"], db["effect"]):
            unclear.append((lab, "effect"))
        else:
            eff_pairs.append((da["effect"], db["effect"]))
        if UNCLEAR in (da["workaround"], db["workaround"]):
            unclear.append((lab, "workaround"))
        else:
            wrk_pairs.append((da["workaround"], db["workaround"]))
        gap = None
        if da["recovery_date"] and db["recovery_date"]:
            gap = days_apart(da["recovery_date"], db["recovery_date"])
            dates.append(gap)

        print(f"  {lab}")
        print(f"    services    {A}: {sorted(da['services']) or '-'}")
        print(f"                {B}: {sorted(db['services']) or '-'}"
              f"   Jaccard {('%.2f' % j) if j is not None else 'n/a'}")
        print(f"    effect      {da['effect']} / {db['effect']}   {'agree' if agree_eff else 'DISAGREE'}")
        print(f"    workaround  {da['workaround']} / {db['workaround']}   {'agree' if agree_wrk else 'DISAGREE'}")
        rd = f"{da['recovery_date'] or '-'} / {db['recovery_date'] or '-'}"
        print(f"    recovery    {rd}" + (f"   {gap} day(s) apart" if gap is not None else "   not comparable"))
        print()

    print("summary:\n")
    mj = mean(jac)
    print(f"  services      mean Jaccard {('%.3f' % mj) if mj is not None else 'n/a'}"
          f"  ({sum(1 for x in jac if x is not None)} comparable)")
    for nm, pairs in (("effect", eff_pairs), ("workaround", wrk_pairs)):
        k, po, pe, note = cohen_kappa(pairs)
        if po is None:
            print(f"  {nm:13} no comparable items")
            continue
        line = f"  {nm:13} raw agreement {po:.3f} ({sum(1 for x,y in pairs if x==y)}/{len(pairs)})"
        if k is None:
            print(line); print(f"                {note}")
        else:
            print(line + f"   kappa {k:.3f}   (expected {pe:.3f})")
    if dates:
        exact = sum(1 for d in dates if d == 0)
        within = sum(1 for d in dates if d is not None and d <= a.date_tolerance)
        print(f"  recovery date {exact}/{len(dates)} exact, {within}/{len(dates)} within {a.date_tolerance} day(s)")
    else:
        print("  recovery date no incident had a date from both coders")

    if unclear:
        print(f"\n  excluded as UNCLEAR (prose supported no category):")
        for lab, field in unclear:
            print(f"    {lab} - {field}")

    n = len(shared)
    print()
    if n < 6:
        print(f"  CAUTION: n={n}. Cohen's kappa is unstable below roughly 6-10 items and")
        print(f"  a single disagreement moves it a long way. Report the raw counts")
        print(f"  alongside any coefficient, and state n in the report.")
    print()

    if a.json_out:
        out = {
            "coders": [A, B], "n": n,
            "services_mean_jaccard": mj,
            "effect": dict(zip(("kappa","po","pe","note"), cohen_kappa(eff_pairs))),
            "workaround": dict(zip(("kappa","po","pe","note"), cohen_kappa(wrk_pairs))),
            "recovery_date_gaps_days": dates,
            "unclear": unclear,
        }
        with open(a.json_out, "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=2)
        print(f"  wrote {a.json_out}\n")
    return 0

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("derive", help="show the derived categories and their evidence")
    d.add_argument("--sheet", required=True)
    d.add_argument("--coder-column", action="store_true")
    d.set_defaults(fn=cmd_derive)

    c = sub.add_parser("compare", help="compute agreement between two coders")
    c.add_argument("--sheet", help="one tab containing both coders, with a CODER column")
    c.add_argument("--first"); c.add_argument("--second")
    c.add_argument("--first-coder"); c.add_argument("--second-coder")
    c.add_argument("--coder-column", action="store_true")
    c.add_argument("--date-tolerance", type=int, default=3)
    c.add_argument("--json-out")
    c.set_defaults(fn=cmd_compare)

    a = ap.parse_args()
    return a.fn(a)

if __name__ == "__main__":
    sys.exit(main())
