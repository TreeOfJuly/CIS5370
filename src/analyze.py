#!/usr/bin/env python3
"""
analyze.py - Stage 4 comparative analysis on the team's 14-column schema.

Retargeted from the v1 template schema (kept in backups/v1_template_schema/).

  python3 analyze.py --coding select_24.xlsx --outdir out/

Builds the five tables the report and slides need, from categories derived by
schema14.py (the schema stores prose; see that module for the derivation rules):

  1. Service disruption frequency          which services failed, how often
  2. Service x effect matrix                services against care-delivery effect
  3. Workaround table                       what stood in, and after which service
  4. Recovery trajectory                    dates where stated, days where derivable
  5. Reporting gaps                         what the sources do NOT say, by field

Table 5 is the project's actual finding. A blank in this schema can mean the
source was silent or that the coder did not look; the two are different claims
and the table keeps them apart - 'not reported' written by a coder counts as a
finding, an empty cell counts as missing work.

Writes markdown to stdout and one CSV per table. Stdlib only (openpyxl to read .xlsx).
"""
import argparse, csv, sys, os
from collections import Counter, defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import schema14 as S
from datetime import date

INCLUDE = {"include", "select", "selected", "included"}

SERVICE_LABEL = {
    "ehr": "EHR / EMR", "imaging_pacs": "Imaging / PACS", "laboratory": "Laboratory",
    "pharmacy": "Pharmacy", "scheduling": "Scheduling / registration",
    "billing": "Billing / payroll", "network_mail": "Network / email / servers",
    "telephony": "Telephony / paging",
}
EFFECT_LABEL = {
    "diversion": "Ambulance diversion / transfer", "cancellation": "Cancellation / closure",
    "reduction": "Service reduction", "delay": "Delays", "degraded": "Degraded access only",
    "not_reported": "not reported", "UNCLEAR": "unclassifiable from prose",
}

def md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join("" if c is None else str(c) for c in r) + " |")
    return "\n".join(out)

def write_csv(path, headers, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh); w.writerow(headers); w.writerows(rows)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--coding", required=True)
    ap.add_argument("--outdir", default="analysis_out")
    ap.add_argument("--coder-column", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)

    rows = []
    for r in S.read_sheet(a.coding):
        if all(S.is_blank(r.get(c, "")) for c in S.COLUMNS):
            continue
        if S.norm(r.get(S.DEC, "")).lower() not in INCLUDE:
            continue
        rows.append(r)
    if not rows:
        print("no included rows found.", file=sys.stderr); return 1

    derived = [(r, S.derive_row(r)) for r in rows]
    n = len(derived)
    md = [f"# Stage 4 analysis\n", f"Included incidents analysed: **{n}**\n"]

    # ---- 1. service frequency ----
    cnt = Counter()
    for _, d in derived:
        for s_ in d["services"]:
            cnt[s_] += 1
    t1 = [[SERVICE_LABEL.get(k, k), v, f"{100.0*v/n:.0f}%"] for k, v in cnt.most_common()]
    none_svc = sum(1 for _, d in derived if not d["services"])
    if none_svc:
        t1.append(["(no service derivable from the prose)", none_svc, f"{100.0*none_svc/n:.0f}%"])

    # "network / email / servers" matches any disclosure that says "systems"
    # or "IT infrastructure", which most of them do. Counting it beside named
    # clinical services overstates it: a source saying only "our systems were
    # encrypted" has named no clinical service at all. That distinction is the
    # reporting-gap finding, so it gets its own line rather than being buried.
    INFRA = {"network_mail"}
    infra_only = sum(1 for _, d in derived if d["services"] and d["services"] <= INFRA)
    named_clin = sum(1 for _, d in derived if d["services"] - INFRA)
    t1.append(["-- of which: infrastructure named, no specific clinical service",
               infra_only, f"{100.0*infra_only/n:.0f}%"])
    t1.append(["-- named at least one specific clinical service",
               named_clin, f"{100.0*named_clin/n:.0f}%"])
    h1 = ["Affected service", "Incidents", "Share"]
    md += ["## 1. Service disruption frequency\n", md_table(h1, t1), ""]
    write_csv(os.path.join(a.outdir, "t1_service_frequency.csv"), h1, t1)

    # ---- 2. service x effect ----
    eff_keys = [k for k, _ in S.EFFECT_ORDER] + ["not_reported", "UNCLEAR"]
    mat = defaultdict(Counter)
    for _, d in derived:
        for s_ in (d["services"] or {"(none)"}):
            mat[s_][d["effect"]] += 1
    h2 = ["Service"] + [EFFECT_LABEL.get(k, k) for k in eff_keys]
    t2 = []
    for s_ in sorted(mat, key=lambda x: -cnt.get(x, 0)):
        t2.append([SERVICE_LABEL.get(s_, s_)] + [mat[s_].get(k, 0) or "" for k in eff_keys])
    md += ["## 2. Service x operational effect\n", md_table(h2, t2), ""]
    write_csv(os.path.join(a.outdir, "t2_service_effect_matrix.csv"), h2, t2)

    # ---- 3. workarounds ----
    wcnt = Counter(d["workaround"] for _, d in derived)
    h3 = ["Workaround status", "Incidents", "Share", "Evidence example"]
    t3 = []
    for k, v in wcnt.most_common():
        ex = next((d["workaround_evidence"] for _, d in derived
                   if d["workaround"] == k and d["workaround_evidence"]), "")
        t3.append([k, v, f"{100.0*v/n:.0f}%", ex])
    md += ["## 3. Workarounds\n", md_table(h3, t3), ""]
    write_csv(os.path.join(a.outdir, "t3_workarounds.csv"), h3, t3)

    # ---- 4. recovery trajectory ----
    h4 = ["Incident", "Year", "Services", "Effect", "Recovery date stated", "Evidence"]
    t4 = []
    with_date = 0
    for r, d in sorted(derived, key=lambda p: (S.norm(p[0].get(S.YEAR, "")), S.norm(p[0].get(S.RANK, "")))):
        if d["recovery_date"]:
            with_date += 1
        t4.append([S.label_of(r), S.norm(r.get(S.YEAR, "")),
                   ", ".join(sorted(SERVICE_LABEL.get(x, x) for x in d["services"])) or "-",
                   EFFECT_LABEL.get(d["effect"], d["effect"]),
                   d["recovery_date"] or "not stated", d["recovery_evidence"] or ""])
    md += ["## 4. Recovery trajectory\n",
           f"A recovery date was stated for **{with_date} of {n}** incidents "
           f"({100.0*with_date/n:.0f}%).\n", md_table(h4, t4), ""]
    write_csv(os.path.join(a.outdir, "t4_recovery.csv"), h4, t4)

    # ---- 5. reporting gaps: the finding ----
    h5 = ["Field", "Coder wrote 'not reported'", "Cell left empty", "Source cell has no URL"]
    t5 = []
    for claim, srccol in S.CLAIM_SOURCE_PAIRS:
        nr = sum(1 for r, _ in derived if S.NOT_REPORTED.search(S.norm(r.get(claim, ""))))
        empty = sum(1 for r, _ in derived if S.is_blank(r.get(claim, "")))
        nourl = sum(1 for r, _ in derived if not S.urls_in(r.get(srccol, "")))
        t5.append([claim, nr, empty, nourl])
    md += ["## 5. Reporting gaps\n",
           "'not reported' is a finding about the source. An empty cell is missing "
           "coding work. A source cell with no URL means the claim cannot be checked.\n",
           md_table(h5, t5), ""]
    write_csv(os.path.join(a.outdir, "t5_reporting_gaps.csv"), h5, t5)

    text = "\n".join(md)
    with open(os.path.join(a.outdir, "analysis.md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    print(text)
    print(f"\n[wrote {a.outdir}/analysis.md and 5 CSVs]")
    return 0

if __name__ == "__main__":
    sys.exit(main())
