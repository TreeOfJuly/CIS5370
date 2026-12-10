#!/usr/bin/env python3
"""
select_incidents.py - reproducible incident selection for CIS 5370 final project.

Stage 1 of the pipeline: deterministic selection of 6 healthcare-delivery
ransomware incidents per year (2020-2023) from Ransomware Decade v1.0.0.

Selection rule (fixed by the assignment):
  1. Filter to sector = Healthcare and incident-date year in 2020-2023.
  2. Within each year, sort eligible records by the SHA-256 hash of uuid.
  3. Walk that order top-to-bottom and keep the first 6 eligible incidents.
  4. Replace an ineligible or duplicate record with the NEXT record in that
     year's order, documenting the reason.

Because the rule is positional, the input must be the COMPLETE dataset.
Any row missing from the input shifts rank_in_year and changes the result.
This script therefore does its own sector/year filtering from the raw
incidents.csv and refuses to run quietly on a suspicious input.

Subcommands
-----------
  rank      raw incidents.csv        -> candidates_to_review.csv (+ manifest)
  finalize  candidates_reviewed.csv  -> selected_24.csv + exclusion_log.csv
  diff      old vs new candidates    -> which rows moved or vanished

Stdlib only: no pandas, no network. Python 3.8+.
"""

import argparse
import csv
import hashlib
import json
import os
import platform
import re
import shutil
import sys
from datetime import datetime, timezone

TOOL_VERSION = "1.0.0"
TARGET_YEARS = (2020, 2021, 2022, 2023)
PER_YEAR = 6

REVIEW_COLS = [
    "year",
    "sha256_uuid",
    "rank_in_year",
    "decision",
    "exclusion_reason",
    "verification_url",
    "notes",
]

VALID_DECISIONS = {"select", "exclude"}

VALID_EXCLUSION_REASONS = {
    "insurer",
    "tech_vendor",
    "pharma_or_device",
    "other_non_delivery",
    "no_ransomware_evidence",
    "duplicate",
    "dead_or_unverifiable_source",
    "wrong_year",
}

COLUMN_CANDIDATES = {
    "uuid": ["uuid", "incident_uuid", "incident-id", "incident_id", "id"],
    "date": ["incident-date", "incident_date", "date", "attack-date", "attack_date"],
    "sector": ["sector", "sectors", "victim-sector", "victim_sector", "industry"],
    "victim": ["victim", "victim-name", "victim_name", "organization",
               "organisation", "name", "company", "entity"],
}

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def die(msg):
    print("ERROR: " + msg, file=sys.stderr)
    sys.exit(1)


def warn(msg):
    print("WARNING: " + msg, file=sys.stderr)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_uuid(uid):
    return hashlib.sha256(uid.encode("utf-8")).hexdigest()


def backup_if_exists(path):
    """Never silently clobber a previous version."""
    if not os.path.exists(path):
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    bak = "{}.{}.bak".format(path, stamp)
    shutil.copy2(path, bak)
    print("  backed up existing {} -> {}".format(path, bak))
    return bak


def norm(s):
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def find_column(fieldnames, kind, override=None):
    if override:
        if override not in fieldnames:
            die("--{}-col {!r} is not a column in the input. Columns: {}"
                .format(kind, override, ", ".join(fieldnames)))
        return override
    lowered = {norm(f): f for f in fieldnames}
    for cand in COLUMN_CANDIDATES[kind]:
        if cand in lowered:
            return lowered[cand]
    return None


def extract_year(date_val):
    """Year from '2021-05-14', '05/14/2021', '14/05/2021', '2021', 'May 2021'."""
    if not date_val:
        return None
    s = str(date_val).strip()
    if not s:
        return None
    if re.fullmatch(r"\d{4}", s):
        return int(s)
    m = re.match(r"^(\d{4})[-/.]", s)
    if m:
        return int(m.group(1))
    m = re.search(r"[-/.](\d{4})$", s)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(19\d{2}|20\d{2})\b", s)
    return int(m.group(1)) if m else None


def sector_matches(raw, mode):
    """
    Healthcare test. 'exact' reproduces a == comparison; 'contains' (default)
    also keeps compound values like 'Healthcare, Education' or 'Health Care'.
    """
    v = norm(raw)
    if not v:
        return False
    if mode == "exact":
        return v == "healthcare"
    if "healthcare" in v or "health care" in v:
        return True
    tokens = [t.strip() for t in re.split(r"[;,|/]", v)]
    return any(t in ("health", "healthcare", "health care") for t in tokens)


def read_rows(path):
    if not os.path.exists(path):
        die("input file not found: " + path)
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or [])
        if not fields:
            die("input file has no header row: " + path)
        rows = list(reader)
    return fields, rows


def write_rows(path, fieldnames, rows, force=False):
    if not force:
        backup_if_exists(path)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


# --------------------------------------------------------------------------
# rank
# --------------------------------------------------------------------------

def cmd_rank(args):
    fields, rows = read_rows(args.input)
    print("Input : {}".format(args.input))
    print("  sha256 : {}".format(sha256_file(args.input)))
    print("  bytes  : {:,}".format(os.path.getsize(args.input)))
    print("  rows   : {:,}".format(len(rows)))
    print("  columns: {}".format(len(fields)))

    uuid_col = find_column(fields, "uuid", args.uuid_col)
    date_col = find_column(fields, "date", args.date_col)
    sector_col = find_column(fields, "sector", args.sector_col)
    victim_col = find_column(fields, "victim", args.victim_col)

    if not uuid_col:
        die("could not find a uuid column. Pass --uuid-col. Columns: "
            + ", ".join(fields))
    if not date_col:
        die("could not find an incident-date column. Pass --date-col. Columns: "
            + ", ".join(fields))
    if not sector_col:
        die("could not find a sector column. Pass --sector-col. Columns: "
            + ", ".join(fields))

    print("Columns used: uuid={!r} date={!r} sector={!r} victim={!r}".format(
        uuid_col, date_col, sector_col, victim_col or "(none)"))

    # --- sector filter, reported both ways so the count is defensible -------
    n_exact = sum(1 for r in rows if sector_matches(r.get(sector_col), "exact"))
    n_contains = sum(1 for r in rows if sector_matches(r.get(sector_col), "contains"))
    print("\nSector filter:")
    print("  exact  == 'healthcare' : {:,} rows".format(n_exact))
    print("  normalized contains    : {:,} rows".format(n_contains))
    if n_contains != n_exact:
        extra = n_contains - n_exact
        print("  -> {:,} row(s) differ. Using mode '{}'.".format(extra, args.sector_mode))
        print("     Document this choice in the report; an exact match would")
        print("     drop those rows and shift rank_in_year.")
    hc = [r for r in rows if sector_matches(r.get(sector_col), args.sector_mode)]
    print("  selected pool          : {:,} rows".format(len(hc)))

    if not hc:
        die("no rows matched the healthcare sector filter. Check --sector-col "
            "and the values in that column.")

    # --- year filter --------------------------------------------------------
    kept, no_uuid, bad_date, out_of_range = [], 0, 0, 0
    seen_uuids = set()
    dup_uuids = 0

    for r in hc:
        uid = (r.get(uuid_col) or "").strip()
        if not uid:
            no_uuid += 1
            continue
        if uid in seen_uuids:
            dup_uuids += 1
            continue
        seen_uuids.add(uid)

        yr = extract_year(r.get(date_col))
        if yr is None:
            bad_date += 1
            continue
        if yr not in TARGET_YEARS:
            out_of_range += 1
            continue

        rec = dict(r)
        rec["year"] = str(yr)
        rec["sha256_uuid"] = sha256_uuid(uid)
        kept.append(rec)

    print("\nYear filter ({}-{}):".format(TARGET_YEARS[0], TARGET_YEARS[-1]))
    print("  rows missing uuid        : {:,}".format(no_uuid))
    print("  duplicate uuid rows      : {:,}".format(dup_uuids))
    print("  unparseable date         : {:,}".format(bad_date))
    print("  healthcare, other years  : {:,}".format(out_of_range))
    print("  ELIGIBLE POOL            : {:,}".format(len(kept)))

    if bad_date:
        warn("{} healthcare row(s) had an unparseable date and were dropped. "
             "Inspect them before trusting the ranking.".format(bad_date))

    # --- deterministic order ------------------------------------------------
    kept.sort(key=lambda r: (int(r["year"]), r["sha256_uuid"],
                             (r.get(uuid_col) or "").strip()))

    per_year = {y: 0 for y in TARGET_YEARS}
    for rec in kept:
        y = int(rec["year"])
        per_year[y] += 1
        rec["rank_in_year"] = str(per_year[y])
        rec["decision"] = ""
        rec["exclusion_reason"] = ""
        rec["verification_url"] = ""
        rec["notes"] = ""

    print("\nPool size per year:")
    for y in TARGET_YEARS:
        flag = ""
        if per_year[y] < PER_YEAR:
            flag = "  <-- FEWER THAN {} ROWS".format(PER_YEAR)
        elif per_year[y] < args.min_pool:
            flag = "  <-- suspiciously small"
        print("  {} : {:,}{}".format(y, per_year[y], flag))

    # --- truncation gates ---------------------------------------------------
    short = [y for y in TARGET_YEARS if per_year[y] < PER_YEAR]
    if short:
        die("year(s) {} have fewer than {} eligible rows. The input is "
            "incomplete - you cannot select {} incidents from it. Re-run on "
            "the full incidents.csv from the Zenodo artifact."
            .format(", ".join(str(y) for y in short), PER_YEAR, PER_YEAR * 4))

    thin = [y for y in TARGET_YEARS if per_year[y] < args.min_pool]
    if thin and not args.allow_thin:
        die("year(s) {} have fewer than --min-pool={} eligible rows. This is "
            "the signature of a truncated input (e.g. an online interpreter "
            "that silently cut the file). Re-run on the complete dataset, or "
            "pass --allow-thin if you have verified the input is complete."
            .format(", ".join(str(y) for y in thin), args.min_pool))

    if args.expect_total is not None and len(kept) != args.expect_total:
        die("eligible pool is {:,} rows but --expect-total={:,}. The input "
            "does not match the dataset you expected."
            .format(len(kept), args.expect_total))

    # --- write --------------------------------------------------------------
    out_fields = fields + [c for c in REVIEW_COLS if c not in fields]
    print("")
    write_rows(args.output, out_fields, kept, force=args.force)
    print("Wrote {} ({:,} rows)".format(args.output, len(kept)))

    manifest = {
        "tool": "select_incidents.py",
        "tool_version": TOOL_VERSION,
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "input": {
            "path": os.path.abspath(args.input),
            "sha256": sha256_file(args.input),
            "bytes": os.path.getsize(args.input),
            "rows": len(rows),
        },
        "columns_used": {
            "uuid": uuid_col, "date": date_col,
            "sector": sector_col, "victim": victim_col,
        },
        "sector_mode": args.sector_mode,
        "sector_match_counts": {"exact": n_exact, "contains": n_contains},
        "target_years": list(TARGET_YEARS),
        "per_year_target": PER_YEAR,
        "dropped": {
            "missing_uuid": no_uuid,
            "duplicate_uuid": dup_uuids,
            "unparseable_date": bad_date,
            "healthcare_other_years": out_of_range,
        },
        "eligible_pool_total": len(kept),
        "eligible_pool_per_year": {str(y): per_year[y] for y in TARGET_YEARS},
        "output": os.path.abspath(args.output),
    }
    if not args.force:
        backup_if_exists(args.manifest)
    with open(args.manifest, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print("Wrote {}".format(args.manifest))

    print("\nNext: open {} and work strictly top-to-bottom within each year.".format(args.output))
    print("Label every row above your 6th 'select' as select or exclude, then run:")
    print("  python3 select_incidents.py finalize --reviewed <your_reviewed.csv>")
    return 0


# --------------------------------------------------------------------------
# finalize
# --------------------------------------------------------------------------

def cmd_finalize(args):
    fields, rows = read_rows(args.reviewed)
    for col in ("year", "rank_in_year", "decision"):
        if col not in fields:
            die("reviewed file is missing the {!r} column. Did you export the "
                "sheet produced by `rank`?".format(col))

    uuid_col = find_column(fields, "uuid", args.uuid_col) or "uuid"
    victim_col = find_column(fields, "victim", args.victim_col)

    print("Reviewed file: {}".format(args.reviewed))
    print("  sha256 : {}".format(sha256_file(args.reviewed)))
    print("  rows   : {:,}".format(len(rows)))

    by_year = {}
    for r in rows:
        try:
            y = int((r.get("year") or "").strip())
            rk = int((r.get("rank_in_year") or "").strip())
        except ValueError:
            die("row with uuid={!r} has a non-numeric year/rank_in_year. "
                "Spreadsheets sometimes store these as text - reformat as "
                "numbers.".format((r.get(uuid_col) or "")[:40]))
        r["_rank"] = rk
        by_year.setdefault(y, []).append(r)

    missing_years = [y for y in TARGET_YEARS if y not in by_year]
    if missing_years:
        die("no rows for year(s): {}".format(
            ", ".join(str(y) for y in missing_years)))

    errors, selected, excluded = [], [], []

    for y in TARGET_YEARS:
        yr_rows = sorted(by_year[y], key=lambda r: r["_rank"])
        ranks = [r["_rank"] for r in yr_rows]
        if len(set(ranks)) != len(ranks):
            errors.append("{}: duplicate rank_in_year values".format(y))
        if ranks and ranks != list(range(1, len(ranks) + 1)):
            errors.append("{}: rank_in_year is not a gapless 1..N sequence "
                          "(saw {}..{} across {} rows) - the sheet was sorted "
                          "or filtered destructively".format(
                              y, ranks[0], ranks[-1], len(ranks)))

        sel = [r for r in yr_rows if norm(r.get("decision")) == "select"]
        if len(sel) != PER_YEAR:
            errors.append("{}: {} row(s) marked select, need exactly {}".format(
                y, len(sel), PER_YEAR))

        cutoff = max((r["_rank"] for r in sel), default=0)

        for r in yr_rows:
            if r["_rank"] > cutoff:
                continue
            d = norm(r.get("decision"))
            uid = (r.get(uuid_col) or "").strip()
            label = uid[:16] or "(no uuid)"
            if d not in VALID_DECISIONS:
                errors.append(
                    "{} rank {}: decision is {!r} but this row is above the "
                    "6th select (rank {}) - every row above it must be "
                    "select or exclude [{}]".format(
                        y, r["_rank"], r.get("decision") or "", cutoff, label))
                continue
            if d == "exclude":
                reason = norm(r.get("exclusion_reason")).replace(" ", "_")
                if not reason:
                    errors.append("{} rank {}: excluded with no "
                                  "exclusion_reason [{}]".format(y, r["_rank"], label))
                elif reason not in VALID_EXCLUSION_REASONS and not args.allow_free_reasons:
                    errors.append(
                        "{} rank {}: exclusion_reason {!r} is not in the "
                        "controlled vocabulary [{}]".format(
                            y, r["_rank"], r.get("exclusion_reason"), label))
                excluded.append(r)
            else:
                if not (r.get("verification_url") or "").strip() and not args.allow_missing_urls:
                    errors.append("{} rank {}: selected with no "
                                  "verification_url [{}]".format(y, r["_rank"], label))
                selected.append(r)

    # duplicate victims across the whole selection
    if victim_col:
        seen = {}
        for r in selected:
            v = norm(r.get(victim_col))
            if not v:
                continue
            if v in seen:
                errors.append("victim {!r} selected twice ({} and {}) - one of "
                              "them should be exclusion_reason=duplicate"
                              .format(r.get(victim_col), seen[v], r.get("year")))
            else:
                seen[v] = r.get("year")

    if errors:
        print("\nVALIDATION FAILED ({} problem(s)):\n".format(len(errors)))
        for e in errors:
            print("  - " + e)
        print("\nNothing written. Fix the sheet and re-run.")
        return 1

    print("\nValidation passed.")
    print("  selected : {} ({} per year)".format(len(selected), PER_YEAR))
    print("  excluded : {}".format(len(excluded)))

    out_fields = [f for f in fields if f != "_rank"]
    print("")
    write_rows(args.selected_out, out_fields, selected, force=args.force)
    print("Wrote {} ({} rows)".format(args.selected_out, len(selected)))

    log_fields = ["year", "rank_in_year", uuid_col]
    if victim_col:
        log_fields.append(victim_col)
    log_fields += ["exclusion_reason", "verification_url", "notes"]
    log_rows = [{k: r.get(k, "") for k in log_fields} for r in excluded]
    write_rows(args.exclusion_out, log_fields, log_rows, force=args.force)
    print("Wrote {} ({} rows)".format(args.exclusion_out, len(log_rows)))

    ids = [(r.get("year"), (r.get(uuid_col) or "").strip()) for r in selected]
    ids.sort()
    print("\nThe 24 selected incident IDs:")
    for y, uid in ids:
        print("  {}  {}".format(y, uid))

    by_reason = {}
    for r in excluded:
        k = norm(r.get("exclusion_reason")).replace(" ", "_")
        by_reason[k] = by_reason.get(k, 0) + 1
    if by_reason:
        print("\nExclusions by reason (for the report):")
        for k in sorted(by_reason, key=lambda x: -by_reason[x]):
            print("  {:<28} {}".format(k, by_reason[k]))
    return 0


# --------------------------------------------------------------------------
# diff
# --------------------------------------------------------------------------

def cmd_diff(args):
    fa, ra = read_rows(args.old)
    fb, rb = read_rows(args.new)
    uuid_a = find_column(fa, "uuid", args.uuid_col) or "uuid"
    uuid_b = find_column(fb, "uuid", args.uuid_col) or "uuid"

    def index(rows, ucol):
        d = {}
        for r in rows:
            uid = (r.get(ucol) or "").strip()
            if uid:
                d[uid] = r
        return d

    A, B = index(ra, uuid_a), index(rb, uuid_b)
    print("old: {}  ({:,} rows, {:,} unique uuids)".format(args.old, len(ra), len(A)))
    print("new: {}  ({:,} rows, {:,} unique uuids)".format(args.new, len(rb), len(B)))

    only_old = sorted(set(A) - set(B))
    only_new = sorted(set(B) - set(A))
    both = sorted(set(A) & set(B))

    print("\nPresent in both      : {:,}".format(len(both)))
    print("Only in old          : {:,}".format(len(only_old)))
    print("Only in new (MISSING FROM OLD): {:,}".format(len(only_new)))

    if only_new:
        print("\nRows the old file was missing - these are what truncation cost you:")
        byyear = {}
        for uid in only_new:
            byyear.setdefault(B[uid].get("year", "?"), []).append(uid)
        for y in sorted(byyear):
            print("  {} : {} row(s)".format(y, len(byyear[y])))
            for uid in byyear[y][:args.show]:
                print("      {}".format(uid))
            if len(byyear[y]) > args.show:
                print("      ... and {} more".format(len(byyear[y]) - args.show))

    moved = []
    for uid in both:
        ka = (A[uid].get("year"), A[uid].get("rank_in_year"))
        kb = (B[uid].get("year"), B[uid].get("rank_in_year"))
        if ka != kb:
            moved.append((uid, ka, kb))

    print("\nRows whose year/rank changed: {:,}".format(len(moved)))
    if moved:
        print("Any of these inside the top rows of a year invalidates review "
              "work done on the old sheet:")
        for uid, ka, kb in moved[:args.show * 4]:
            print("  {}  {} rank {}  ->  {} rank {}".format(
                uid[:36], ka[0], ka[1], kb[0], kb[1]))
        if len(moved) > args.show * 4:
            print("  ... and {} more".format(len(moved) - args.show * 4))

    affected_years = sorted({kb[0] for _, _, kb in moved} |
                            {B[u].get("year", "?") for u in only_new})
    if affected_years:
        print("\nYears requiring re-review: {}".format(", ".join(affected_years)))
    else:
        print("\nNo ranking changes. Review work on the old sheet is still valid.")
    return 0


# --------------------------------------------------------------------------

def main():
    p = argparse.ArgumentParser(
        description="Reproducible healthcare ransomware incident selection "
                    "(CIS 5370 final project, Stage 1).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__)
    sub = p.add_subparsers(dest="cmd")

    common = dict(uuid_col=None, date_col=None, sector_col=None, victim_col=None)

    r = sub.add_parser("rank", help="raw incidents.csv -> candidates_to_review.csv")
    r.add_argument("--input", "-i", default="incidents.csv",
                   help="raw incidents.csv from Ransomware Decade v1.0.0")
    r.add_argument("--output", "-o", default="candidates_to_review.csv")
    r.add_argument("--manifest", default="selection_manifest.json")
    r.add_argument("--sector-mode", choices=["contains", "exact"], default="contains",
                   help="how to match the healthcare sector (default: contains)")
    r.add_argument("--min-pool", type=int, default=20,
                   help="abort if any year has fewer than this many eligible "
                        "rows; catches truncated inputs (default: 20)")
    r.add_argument("--allow-thin", action="store_true",
                   help="proceed despite a small per-year pool")
    r.add_argument("--expect-total", type=int, default=None,
                   help="abort unless the eligible pool is exactly this many rows")
    r.add_argument("--force", action="store_true",
                   help="overwrite outputs without making a .bak copy")
    for k in common:
        r.add_argument("--" + k.replace("_", "-"), dest=k, default=None)
    r.set_defaults(func=cmd_rank)

    f = sub.add_parser("finalize", help="reviewed sheet -> selected_24 + exclusion_log")
    f.add_argument("--reviewed", "-r", default="candidates_reviewed.csv")
    f.add_argument("--selected-out", default="selected_24.csv")
    f.add_argument("--exclusion-out", default="exclusion_log.csv")
    f.add_argument("--allow-missing-urls", action="store_true",
                   help="permit selected rows with no verification_url")
    f.add_argument("--allow-free-reasons", action="store_true",
                   help="permit exclusion_reason values outside the vocabulary")
    f.add_argument("--force", action="store_true")
    for k in common:
        f.add_argument("--" + k.replace("_", "-"), dest=k, default=None)
    f.set_defaults(func=cmd_finalize)

    d = sub.add_parser("diff", help="compare two candidate sheets (truncation check)")
    d.add_argument("--old", required=True, help="the suspect/earlier sheet")
    d.add_argument("--new", required=True, help="the freshly generated sheet")
    d.add_argument("--show", type=int, default=5, help="rows to print per group")
    for k in common:
        d.add_argument("--" + k.replace("_", "-"), dest=k, default=None)
    d.set_defaults(func=cmd_diff)

    args = p.parse_args()
    if not getattr(args, "cmd", None):
        p.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
