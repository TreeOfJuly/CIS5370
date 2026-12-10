#!/usr/bin/env python3
"""
fetch_sources.py - pull the source articles for candidate rows and build a
per-row research brief, so vetting is reading instead of hunting.

This automates the FETCHING, not the judgment. It downloads each row's source
URLs, strips the text, and highlights the sentences that bear on the four
eligibility tests. You still read the brief and decide.

  python3 fetch_sources.py --input candidates_to_review.csv --year 2023 --ranks 1-12

Writes research/<year>/rank-NN-<slug>/ containing:
  brief.md          what matters, per source, with the keyword hits in context
  source-N.txt      the stripped article text, for quoting
  source-N.url      the original URL

Run it on your own machine - it needs normal internet access.
Stdlib only: no pip install.
"""

import argparse
import ast
import csv
import os
import re
import sys
import time
import urllib.error
import urllib.request
from html import unescape

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0 Safari/537.36")

# Keyword groups mapped to the eligibility test each one bears on.
SIGNALS = {
    "Q2 vendor / third-party": [
        r"\bthird[- ]party\b", r"\bvendor\b", r"\bsupplier\b", r"\bbusiness associate\b",
        r"\bservice provider\b", r"\bKronos\b", r"\bUKG\b", r"\bparent company\b",
    ],
    "Q2 organization type": [
        r"\binsurer\b", r"\bhealth plan\b", r"\bpayer\b", r"\bpharmaceutical\b",
        r"\bmanufactur\w+\b", r"\bdevice maker\b", r"\bsoftware\b",
        r"\bhospital\b", r"\bclinic\b", r"\bhealth system\b", r"\bmedical center\b",
        r"\bpractice\b", r"\bambulance\b", r"\bEMS\b",
    ],
    "Q3 ransomware evidence": [
        r"\bransomware\b", r"\bransom\b", r"\bencrypt\w*\b", r"\bdecrypt\w*\b",
        r"\bLockBit\b", r"\bBlackCat\b", r"\bALPHV\b", r"\bConti\b", r"\bRyuk\b",
        r"\bHive\b", r"\bVice Society\b", r"\bBianLian\b", r"\bAvosLocker\b",
        r"\bDaixin\b", r"\bNoEscape\b", r"\bleak site\b",
    ],
    "Q3 hedged language (look for a later article)": [
        r"\bIT security issue\b", r"\bsecurity incident\b", r"\bcyber ?attack\b",
        r"\bsuspected\b", r"\bunconfirmed\b", r"\balleged\w*\b", r"\bpossible\b",
    ],
    "Stage 2 service disruption": [
        r"\bEHR\b", r"\bEMR\b", r"\belectronic (health|medical) record", r"\bimaging\b",
        r"\bradiolog\w+\b", r"\bPACS\b", r"\blab\w*\b", r"\bpharmac\w+\b",
        r"\bschedul\w+\b", r"\bregistration\b", r"\bphone\w*\b", r"\bportal\b",
        r"\bpayroll\b", r"\bnetwork\b", r"\bsystems? offline\b",
    ],
    "Stage 2 care effect": [
        r"\bdivert\w*\b", r"\bcancel\w*\b", r"\breschedul\w*\b", r"\bpostpon\w*\b",
        r"\btransfer\w*\b", r"\bdelay\w*\b", r"\bsurger\w+\b", r"\bprocedure\w*\b",
        r"\bappointment\w*\b", r"\bemergency (department|room)\b", r"\bambulance\b",
    ],
    "Stage 2 workaround": [
        r"\bpaper\b", r"\bmanual\w*\b", r"\bdowntime\b", r"\bfax\b", r"\bcourier\b",
        r"\bby hand\b", r"\bpen and paper\b",
    ],
    "Stage 2 recovery": [
        r"\brestor\w+\b", r"\bresum\w+\b", r"\bback online\b", r"\brecover\w+\b",
        r"\bbacklog\b", r"\bfully functional\b", r"\bnormal operations\b",
    ],
}

COMPILED = {k: [re.compile(p, re.I) for p in v] for k, v in SIGNALS.items()}


def slug(s, n=40):
    s = re.sub(r"[^A-Za-z0-9]+", "-", (s or "").strip()).strip("-").lower()
    return (s[:n] or "unknown")


def strip_html(html):
    html = re.sub(r"(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?is)<!--.*?-->", " ", html)
    html = re.sub(r"(?i)</(p|div|br|li|h[1-6]|tr)\s*>", "\n", html)
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    text = unescape(text)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def sentences(text):
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])", text)
    return [p.strip() for p in parts if 25 <= len(p.strip()) <= 400]


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(4_000_000)
        enc = r.headers.get_content_charset() or "utf-8"
    return raw.decode(enc, errors="replace")


def parse_list(v):
    v = (v or "").strip()
    if not v:
        return []
    try:
        out = ast.literal_eval(v)
        return list(out) if isinstance(out, (list, tuple)) else [str(out)]
    except Exception:
        return [p.strip() for p in v.split(",") if p.strip().startswith("http")]


def parse_ranks(spec):
    want = set()
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            want.update(range(int(a), int(b) + 1))
        elif part:
            want.add(int(part))
    return want


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", "-i", default="candidates_to_review.csv")
    p.add_argument("--year", "-y", required=True)
    p.add_argument("--ranks", "-r", default="1-12",
                   help="e.g. 1-12 or 1,3,5-8 (default 1-12)")
    p.add_argument("--outdir", "-o", default="research")
    p.add_argument("--delay", type=float, default=1.5,
                   help="seconds between requests (default 1.5 - be polite)")
    args = p.parse_args()

    if not os.path.exists(args.input):
        print("ERROR: file not found: " + args.input, file=sys.stderr)
        return 2
    with open(args.input, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    want = parse_ranks(args.ranks)
    sel = [r for r in rows
           if (r.get("year") or "").strip() == str(args.year)
           and (r.get("rank_in_year") or "").strip().isdigit()
           and int(r["rank_in_year"]) in want]
    sel.sort(key=lambda r: int(r["rank_in_year"]))

    if not sel:
        print("No rows matched year={} ranks={}".format(args.year, args.ranks))
        return 1

    print("Fetching sources for {} row(s), year {}\n".format(len(sel), args.year))
    ok = dead = 0

    for r in sel:
        rank = int(r["rank_in_year"])
        victim = (r.get("victim") or "").strip()
        d = os.path.join(args.outdir, str(args.year),
                         "rank-{:02d}-{}".format(rank, slug(victim)))
        os.makedirs(d, exist_ok=True)

        urls = parse_list(r.get("sources"))
        leak = (r.get("ransomware.live-url") or "").strip()
        attacker = parse_list(r.get("attacker"))

        md = ["# {} - {} (rank {})".format(args.year, victim, rank), "",
              "- uuid: `{}`".format((r.get("uuid") or "").strip()),
              "- incident-date: {}".format((r.get("incident-date") or "").strip()),
              "- attacker (dataset): {}".format(", ".join(attacker) or "none listed"),
              "- leak site: {}".format(leak or "none"), ""]
        if leak:
            md += ["> Leak-site entry supports Q3 (ransomware occurred). It is NOT",
                   "> admissible for disruption or recovery claims.", ""]
        md += ["## Eligibility", "",
               "- [ ] Q1 duplicate of a row already selected?",
               "- [ ] Q2 does this organization itself deliver patient care?",
               "- [ ] Q3 does a source support ransomware specifically?",
               "- [ ] Q4 does the incident date belong to {}?".format(args.year),
               "", "decision: ", "exclusion_reason: ", "verification_url: ",
               "notes: ", ""]

        print("rank {:>3}  {}".format(rank, victim[:50]))
        for i, u in enumerate(urls, 1):
            with open(os.path.join(d, "source-{}.url".format(i)), "w",
                      encoding="utf-8") as f:
                f.write(u + "\n")
            md += ["## Source {}", ""]
            md[-2] = "## Source {}\n\n{}".format(i, u)
            try:
                html = fetch(u)
                text = strip_html(html)
                with open(os.path.join(d, "source-{}.txt".format(i)), "w",
                          encoding="utf-8") as f:
                    f.write(text)
                sents = sentences(text)
                print("         [ok]   {} ({:,} chars)".format(u[:66], len(text)))
                ok += 1
                md += ["", "_{:,} characters saved to source-{}.txt_".format(len(text), i), ""]
                for label, pats in COMPILED.items():
                    hits = []
                    for s in sents:
                        if any(p.search(s) for p in pats):
                            hits.append(s)
                        if len(hits) >= 4:
                            break
                    if hits:
                        md += ["**{}**".format(label), ""]
                        md += ["- " + h.replace("\n", " ") for h in hits]
                        md += [""]
            except urllib.error.HTTPError as e:
                dead += 1
                print("         [HTTP {}] {}".format(e.code, u[:60]))
                md += ["", "**FETCH FAILED - HTTP {}.** Open it in a browser; if it is "
                       "gone, try web.archive.org and record the archived URL.".format(e.code), ""]
            except Exception as e:
                dead += 1
                print("         [fail] {} ({})".format(u[:56], type(e).__name__))
                md += ["", "**FETCH FAILED ({}).** Open it in a browser; if it is gone, "
                       "try web.archive.org.".format(type(e).__name__), ""]
            time.sleep(args.delay)

        if not urls:
            print("         (no source URLs in the dataset for this row)")
            md += ["## No sources in the dataset", "",
                   "Search: `\"{}\" ransomware` and check "
                   "ocrportal.hhs.gov/ocr/breach".format(victim), ""]

        md += ["---", "",
               "Search patterns if a source hedges:", "",
               "- `\"{}\" ransomware confirmed`".format(victim),
               "- `site:databreaches.net {}`".format(victim),
               "- HHS OCR breach portal: https://ocrportal.hhs.gov/ocr/breach", ""]

        with open(os.path.join(d, "brief.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(md))

    print("\nFetched {} source(s); {} failed.".format(ok, dead))
    print("Briefs under {}/{}/".format(args.outdir, args.year))
    print("\nA failed fetch is not a dead source - paywalls and bot blocking are")
    print("common. Open those in a browser before writing dead_or_unverifiable_source.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
