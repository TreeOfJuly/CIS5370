#!/usr/bin/env python3
"""
validate_coding.py - schema and evidence checks for the team's 14-column sheet.

Retargeted from the v1 template schema (kept in backups/v1_template_schema/).

  python3 validate_coding.py --coding select_24.xlsx
  python3 validate_coding.py --coding select_24.csv --candidates run/candidates_to_review.csv
  python3 validate_coding.py --coding dc.xlsx --coder-column   # Double Coded tab

Checks, in the order a grader would notice them:
  1. header matches the 14 columns (or 15 with CODER)
  2. column-shift detection - a row whose fields landed one column over
  3. every included row has all four claim fields non-empty
  4. every claim field has a source cell containing at least one http URL
  5. source cells holding titles instead of links
  6. tracking parameters (utm_source=chatgpt.com and friends)
  7. duplicate or malformed SHA-256 values
  8. decision vocabulary, and exclusion reason present iff excluded
  9. hash/year/rank join against the candidates file, when given

Exit 0 = clean, 1 = problems. Stdlib only (openpyxl only to read .xlsx).
"""
import argparse, re, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import schema14 as S

TRACKING = re.compile(r"[?&](utm_[a-z]+|fbclid|gclid|si|ref)=", re.I)
HASH_RE  = re.compile(r"^[0-9a-f]{64}$")
INCLUDE  = {"include", "select", "selected", "included"}
EXCLUDE  = {"exclude", "excluded", "drop", "dropped"}
VALID_EXCL = {"insurer","tech_vendor","pharma_or_device","other_non_delivery",
              "no_ransomware_evidence","duplicate","dead_or_unverifiable_source","wrong_year"}

class Report:
    def __init__(self):
        self.items = []
    def add(self, sev, where, msg):
        self.items.append((sev, where, msg))
    def dump(self):
        order = {"ERROR": 0, "WARN": 1, "NOTE": 2}
        self.items.sort(key=lambda t: (order.get(t[0], 3), t[1]))
        width = max((len(i[1]) for i in self.items), default=0)
        for sev, where, msg in self.items:
            print(f"  [{sev:5}] {where.ljust(width)}  {msg}")
        errs = sum(1 for i in self.items if i[0] == "ERROR")
        warns = sum(1 for i in self.items if i[0] == "WARN")
        return errs, warns

def check_header(rows, with_coder, rep):
    if not rows:
        rep.add("ERROR", "(sheet)", "no data rows")
        return
    present = [c for c in rows[0].keys() if c]
    want = S.COLUMNS_WITH_CODER if with_coder else S.COLUMNS
    # A double-coding tab holds second reads of already-included incidents, so
    # EXCLUSION REASON carries no information there and is often left off.
    optional = {S.EXCL} if with_coder else set()
    missing = [c for c in want if c not in present and c not in optional]
    extra = [c for c in present if c not in want]
    if missing:
        rep.add("ERROR", "(header)", f"missing column(s): {missing}")
    if extra:
        rep.add("WARN", "(header)", f"unexpected column(s): {extra} - a shifted row can create these")

def looks_like_url_cell(v):
    return bool(S.urls_in(v))

def check_shift(row, where, rep):
    """A prose paragraph sitting in a URL column, or a URL sitting in a prose
    column, is the signature of a row that landed one column over."""
    for claim, srccol in S.CLAIM_SOURCE_PAIRS:
        claim_v, src_v = row.get(claim, ""), row.get(srccol, "")
        claim_is_url = looks_like_url_cell(claim_v) and not S.non_url_text(claim_v)
        src_is_prose = (not looks_like_url_cell(src_v)) and len(S.norm(src_v)) > 120
        if claim_is_url and src_is_prose:
            rep.add("ERROR", where,
                    f"'{claim}' holds URLs and '{srccol}' holds prose - row is shifted one column")
            return True
    svc = S.norm(row.get(S.SVC, ""))
    if svc in {'"', "'", '""'}:
        rep.add("ERROR", where, f"'{S.SVC}' holds only a quote mark - stray cell, row is shifted")
        return True
    return False

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--coding", required=True)
    ap.add_argument("--candidates", help="candidates_to_review.csv, to verify the hash/year/rank join")
    ap.add_argument("--coder-column", action="store_true", help="sheet has a leading CODER column")
    a = ap.parse_args()

    rows = S.read_sheet(a.coding)
    rep = Report()
    print(f"\n{os.path.basename(a.coding)}: {len(rows)} data row(s)\n")
    check_header(rows, a.coder_column, rep)

    seen_hash = {}
    coded = 0
    for row in rows:
        where = S.label_of(row)
        if a.coder_column:
            who = S.norm(row.get(S.CODER, ""))
            if not who:
                continue                      # blank row
            if all(S.is_blank(row.get(c, "")) for c in S.COLUMNS):
                rep.add("NOTE", who, "stub row - second read not done yet")
                continue
            where = f"{who} / {where}"
        elif all(S.is_blank(row.get(c, "")) for c in (S.SVC, S.EFF, S.WRK, S.REC)):
            continue

        if check_shift(row, where, rep):
            continue                          # other checks would be noise

        h = S.norm(row.get(S.HASH, "")).lower()
        if not h:
            rep.add("ERROR", where, "no SHA-256 value")
        elif not HASH_RE.match(h):
            rep.add("ERROR", where, f"SHA-256 malformed ({len(h)} chars)")
        else:
            if h in seen_hash:
                rep.add("ERROR", where, f"SHA-256 duplicates {seen_hash[h]} - fill-down artifact?")
            else:
                seen_hash[h] = where

        dec = S.norm(row.get(S.DEC, "")).lower()
        excl = S.norm(row.get(S.EXCL, ""))
        if dec in INCLUDE:
            coded += 1
            if excl:
                rep.add("WARN", where, f"included but carries an exclusion reason ({excl})")
            for claim, srccol in S.CLAIM_SOURCE_PAIRS:
                cv, sv = row.get(claim, ""), row.get(srccol, "")
                if S.is_blank(cv):
                    rep.add("ERROR", where, f"'{claim}' empty")
                    continue
                # 'not reported' is a statement about the SOURCE, not a claim
                # about the incident, so it needs no URL behind it. 'reported
                # absent' is the opposite: a source positively asserting that
                # nothing happened is a claim, and must be citable.
                if S.NOT_REPORTED.search(S.norm(cv)) and not S.REPORTED_ABSENT.search(S.norm(cv)):
                    continue
                urls = S.urls_in(sv)
                titles = S.non_url_text(sv)
                bare = S.bare_urls_in(sv)
                if not urls:
                    if bare:
                        rep.add("ERROR", where,
                                f"'{srccol}' is missing the https:// prefix: {bare[0][:60]}")
                    elif titles:
                        rep.add("ERROR", where,
                                f"'{srccol}' has no URL, only text: \"{titles[0][:60]}\"")
                    else:
                        rep.add("ERROR", where, f"'{srccol}' empty while '{claim}' makes a claim")
                elif titles:
                    rep.add("WARN", where,
                            f"'{srccol}' mixes {len(urls)} URL(s) with text: \"{titles[0][:50]}\"")
                for u in urls:
                    if TRACKING.search(u):
                        rep.add("WARN", where, f"tracking parameter in {srccol}: {u[:70]}")
            all_nr = all(S.NOT_REPORTED.search(S.norm(row.get(c, "")))
                         for c, _ in S.CLAIM_SOURCE_PAIRS)
            if not S.urls_in(row.get(S.SRC, "")) and not all_nr:
                rep.add("WARN", where, f"'{S.SRC}' holds no URL")
        elif dec in EXCLUDE:
            if not excl:
                rep.add("ERROR", where, "excluded with no exclusion reason")
            elif excl.lower() not in VALID_EXCL:
                rep.add("WARN", where, f"exclusion reason off-vocabulary: {excl}")
        elif dec:
            rep.add("WARN", where, f"DECISION not recognised: '{dec}'")
        else:
            rep.add("ERROR", where, "DECISION empty")

    if a.candidates and os.path.exists(a.candidates):
        cand = {}
        for r in S.read_sheet(a.candidates):
            h = S.norm(r.get("sha256_uuid") or r.get(S.HASH, "")).lower()
            if h:
                cand[h] = (S.norm(r.get("year", "")), S.norm(r.get("rank_in_year", "")))
        for h, where in seen_hash.items():
            if h not in cand:
                rep.add("ERROR", where, "SHA-256 not found in the candidates file")
        for row in rows:
            h = S.norm(row.get(S.HASH, "")).lower()
            if h in cand:
                cy, cr = cand[h]
                ry, rr = S.norm(row.get(S.YEAR, "")), S.norm(row.get(S.RANK, ""))
                if cy and ry and cy != ry:
                    rep.add("ERROR", S.label_of(row), f"year {ry} but candidates says {cy}")
                if cr and rr and cr != rr:
                    rep.add("ERROR", S.label_of(row), f"rank {rr} but candidates says {cr}")

    if rep.items:
        errs, warns = rep.dump()
    else:
        errs = warns = 0
    print(f"\n{coded} coded row(s) checked - {errs} error(s), {warns} warning(s)")
    if errs == 0 and warns == 0:
        print("clean.\n")
    print()
    return 1 if errs else 0

if __name__ == "__main__":
    sys.exit(main())
