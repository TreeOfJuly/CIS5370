#!/usr/bin/env python3
"""
schema14.py - the team's 14-column coding schema, plus the derivation layer
that makes agreement statistics possible on free-prose fields.

WHY A DERIVATION LAYER EXISTS
-----------------------------
The team's schema records each coding field as free prose. Cohen's kappa is
defined over categorical judgments, so it cannot be computed on paragraphs:
two coders describing the same outage in different words are not disagreeing,
and two coders using the same word are not necessarily agreeing.

So agreement is computed on categories DERIVED from each coder's prose by the
rules below. The rules are mechanical, identical for both coders, and every
derived value carries the substring that produced it, so a reader can audit
the derivation rather than trusting it. Where the prose supports no category,
the derived value is UNCLEAR - never a guess, and UNCLEAR rows are reported
separately rather than silently counted as agreement or disagreement.

Stdlib only.
"""
import csv, re, unicodedata

# ---------------------------------------------------------------- columns ----
CODER = "CODER"
HASH  = "SHA-256-uuid"
RANK  = "Rank in Year"
DEC   = "DECISION"
EXCL  = "EXCLUSION REASON"
YEAR  = "YEAR"
SVC   = "RECORD THE AFFECTED SERVICE"
SVC_U = "AFFECTED SERVICE SOURCE URL"
EFF   = "REPORTED OPERATIONAL EFFECT"
EFF_U = "OPERATIONAL EFFECT SOURCE URL"
WRK   = "WORKAROUND"
WRK_U = "WORKAROUND SOURCE URL"
REC   = "RECOVERY MILESTONE"
REC_U = "RECOVERY MILESTONE SOURCE URL"
SRC   = "SOURCES"

COLUMNS = [HASH, RANK, DEC, EXCL, YEAR, SVC, SVC_U, EFF, EFF_U,
           WRK, WRK_U, REC, REC_U, SRC]
COLUMNS_WITH_CODER = [CODER] + COLUMNS

# claim column -> the source column that must back it
CLAIM_SOURCE_PAIRS = [(SVC, SVC_U), (EFF, EFF_U), (WRK, WRK_U), (REC, REC_U)]

NOT_REPORTED = re.compile(r"\bnot[\s_]+reported\b", re.I)
REPORTED_ABSENT = re.compile(r"\breported[\s_]+absent\b", re.I)

# ------------------------------------------------------------ normalizing ----
def norm(s):
    """Collapse whitespace, strip wrapping quotes, NFKC-fold."""
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", str(s)).replace(" ", " ")
    s = s.strip()
    while len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        s = s[1:-1].strip()
    return re.sub(r"\s+", " ", s)

def is_blank(s):
    return norm(s) == ""

# The dataset's own `sources` field arrives as a Python list literal
# ("['https://a', 'https://b']"), and coders paste it in verbatim, so strip
# brackets and quotes before deciding whether a fragment is a URL.
_WRAP = " \t.,;'\"[]()"

def urls_in(cell):
    """Every http(s) URL in a cell, split on newline, semicolon or comma-space."""
    out = []
    for part in re.split(r"[\n;]+|,\s+", norm(cell)):
        p = part.strip(_WRAP)
        if p.lower().startswith("http"):
            out.append(p)
    return out

# A fragment that is plainly a URL but has no scheme: "databreaches.net/..."
BARE_URL = re.compile(r"^(?:www\.)?[a-z0-9][a-z0-9.-]*\.[a-z]{2,}/\S*$", re.I)

def bare_urls_in(cell):
    """Fragments that look like URLs but are missing http(s)://."""
    out = []
    for part in re.split(r"[\n;]+|,\s+", norm(cell)):
        p = part.strip(_WRAP)
        if p and not p.lower().startswith("http") and BARE_URL.match(p):
            out.append(p)
    return out

def non_url_text(cell):
    """Fragments in a source cell that are neither a URL nor a scheme-less
    URL - i.e. article titles pasted in where a link belongs."""
    out = []
    for part in re.split(r"[\n;]+", norm(cell)):
        p = part.strip(_WRAP)
        if p and not p.lower().startswith("http") and not BARE_URL.match(p):
            out.append(p)
    return out

# ------------------------------------------------- derivation: vocabularies --
# Each entry: canonical label -> patterns. Order does not imply precedence;
# a row may derive several service labels, which is why services are compared
# as a SET (Jaccard) and not as a single category (kappa).
SERVICE_VOCAB = {
    "ehr":          [r"\behr\b", r"\bemr\b", r"electronic (health|medical) record", r"\bepic\b", r"\bcerner\b", r"\bmeditech\b"],
    "imaging_pacs": [r"\bpacs\b", r"\bimaging\b", r"\bradiolog", r"\bmri\b", r"\bct scan", r"\bx-?ray"],
    "laboratory":   [r"\blabs?\b", r"\blaborator", r"\bpatholog", r"\bspecimen"],
    "pharmacy":     [r"\bpharmac", r"\bprescription", r"\bmedication dispens"],
    "scheduling":   [r"\bscheduling\b", r"\bappointment", r"\bregistration\b", r"\bpatient portal"],
    "billing":      [r"\bbilling\b", r"\bclaims\b", r"\brevenue cycle", r"\bpayroll\b", r"\bfinancial system"],
    "network_mail": [r"\be-?mails?\b", r"\bnetworks?\b", r"\bserver", r"\bdomain controller", r"\bactive directory",
                     r"\bit (system|infrastructure)", r"\binformation systems?\b", r"\bcomputer systems?\b"],
    "telephony":    [r"\bphone", r"\btelephon", r"\bswitchboard", r"\bpaging\b"],
}

# Operational effect: ordered worst-first. The FIRST match wins, so a row
# reporting both diversion and delays derives "diversion" - the more severe
# care-delivery consequence. This makes the effect field a single category,
# which is what kappa requires.
EFFECT_ORDER = [
    ("diversion",    [r"\bdivert", r"\bambulance", r"\btransferr?ed patients", r"\bturned away"]),
    ("cancellation", [r"\bcancel", r"\bpostpon", r"\brescheduled (surgeries|procedures|appointments)", r"\bsuspended operations", r"\bclosed\b"]),
    ("reduction",    [r"\breduc", r"\bcurtail", r"\bscaled back", r"\blimited (services|capacity)", r"\belective"]),
    ("delay",        [r"\bdelay", r"\blonger wait", r"\bslow"]),
    ("degraded",     [r"\bdisrupt", r"\bunavailable\b", r"\binaccessible\b", r"\bshutdown\b", r"\bshut down\b",
                     r"\boffline\b", r"\bwithout (access|electronic)", r"\bloss of\b", r"\blost access\b",
                     r"\bunable to access\b", r"\btaken down\b", r"\bencrypted\b"]),
]

# Workaround presence is a three-way judgment, not a description.
WORKAROUND_PRESENT = [r"\bpaper\b", r"\bpen and paper", r"\bmanual", r"\bdowntime procedure", r"\bby hand",
                      r"\bphone (orders|calls)\b", r"\bcourier", r"\bfax\b", r"\bdiverted to\b",
                      r"\bbackup (system|site)", r"\bcalled? the (clinic|office)", r"\bbook return appointment",
                      r"\bemergency procedure"]

# Coders write dates in whatever form the source used. Abbreviated months are
# the commonest form in these sheets ("Mar 1, 2021"), so a full-names-only
# pattern reported zero dates found across the entire corpus - which is how
# this bug was caught.
MONTHS = {
    "january": 1, "jan": 1,   "february": 2, "feb": 2,  "march": 3, "mar": 3,
    "april": 4,   "apr": 4,   "may": 5,                  "june": 6,  "jun": 6,
    "july": 7,    "jul": 7,   "august": 8,   "aug": 8,
    "september": 9, "sep": 9, "sept": 9,                 "october": 10, "oct": 10,
    "november": 11, "nov": 11,                           "december": 12, "dec": 12,
}
_MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))
_DASH = "[-\u2013\u2014]"

DATE_PATTERNS = [
    # Month D, YYYY | Month D-D, YYYY | Mar. 1 2021 | March 3rd, 2021
    (rf"\b({_MONTH_RE})\.?\s+(\d{{1,2}})(?:\s*{_DASH}\s*\d{{1,2}})?(?:st|nd|rd|th)?,?\s*(\d{{4}})\b", "mdy"),
    # D Month YYYY | 25th of February 2021
    (rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MONTH_RE})\.?,?\s*(\d{{4}})\b", "dmy"),
    # YYYY-MM-DD
    (r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", "iso"),
    # M/D/YYYY | M-D-YYYY
    (r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", "us"),
]

# A clause saying the source is SILENT about something must not be read as
# evidence that the thing happened. "does not document whether paper records
# were used" contains the word "paper" but reports its absence.
SILENCE = re.compile(
    r"\b(?:does|did|do)\s+not\s+(?:document|specify|disclose|state|say|report|indicate|mention)\b"
    r"|\bno\s+(?:information|mention|detail|indication|record)\b"
    r"|\b(?:is|was|were|are)\s+not\s+(?:documented|specified|disclosed|stated|reported|mentioned)\b"
    r"|\bunclear\s+whether\b|\bnot\s+known\s+whether\b",
    re.I)

def split_sentences(text):
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+", norm(text)) if x.strip()]

def partition_sentences(text):
    """(sentences that assert, sentences that report silence)."""
    asserting, silent = [], []
    for sent in split_sentences(text):
        (silent if SILENCE.search(sent) else asserting).append(sent)
    return asserting, silent

def _first_match(text, patterns):
    for p in patterns:
        m = re.search(p, text, re.I)
        if m:
            return m.group(0)
    return None

def _first_match_asserting(text, patterns):
    """Match only inside clauses that assert something, never inside a clause
    that reports the source being silent. Returns (match, had_silence)."""
    asserting, silent = partition_sentences(text)
    for sent in asserting:
        m = _first_match(sent, patterns)
        if m:
            return m, bool(silent)
    return None, bool(silent)

def derive_services(cell):
    """Set of service labels, each with the substring that triggered it."""
    t = norm(cell)
    if not t or NOT_REPORTED.search(t):
        return set(), {}
    hits, ev = set(), {}
    for label, pats in SERVICE_VOCAB.items():
        m, _ = _first_match_asserting(t, pats)
        if m:
            hits.add(label); ev[label] = m
    return hits, ev

def derive_effect(cell):
    """Single worst-first effect category, or NOT_REPORTED / UNCLEAR."""
    t = norm(cell)
    if not t:
        return "UNCLEAR", ""
    if NOT_REPORTED.search(t):
        return "not_reported", "not reported"
    for label, pats in EFFECT_ORDER:
        m, _ = _first_match_asserting(t, pats)
        if m:
            return label, m
    _, silent = partition_sentences(t)
    if silent:
        return "not_reported", "source silent"
    return "UNCLEAR", ""

def derive_workaround(cell):
    """present / reported_absent / not_reported / UNCLEAR."""
    t = norm(cell)
    if not t:
        return "UNCLEAR", ""
    if REPORTED_ABSENT.search(t):
        return "reported_absent", "reported absent"
    if NOT_REPORTED.search(t):
        return "not_reported", "not reported"
    m, had_silence = _first_match_asserting(t, WORKAROUND_PRESENT)
    if m:
        return "present", m
    if had_silence:
        return "not_reported", "source silent"
    return "UNCLEAR", ""

def derive_recovery_date(cell):
    """Earliest full date in the recovery prose, as (iso, evidence) or (None, '')."""
    t = norm(cell)
    if not t or NOT_REPORTED.search(t):
        return None, ""
    found = []
    for pat, kind in DATE_PATTERNS:
        for m in re.finditer(pat, t, re.I):
            try:
                if kind == "mdy":
                    mo = MONTHS[m.group(1).lower()]; d = int(m.group(2)); y = int(m.group(3))
                elif kind == "dmy":
                    d = int(m.group(1)); mo = MONTHS[m.group(2).lower()]; y = int(m.group(3))
                elif kind == "us":
                    mo = int(m.group(1)); d = int(m.group(2)); y = int(m.group(3))
                else:
                    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
                if 1 <= mo <= 12 and 1 <= d <= 31:
                    found.append((f"{y:04d}-{mo:02d}-{d:02d}", m.group(0)))
            except (ValueError, KeyError):
                continue
    if not found:
        return None, ""
    found.sort()
    return found[0]

def derive_row(row):
    """All derived judgments for one coding row, with evidence."""
    svc, svc_ev = derive_services(row.get(SVC, ""))
    eff, eff_ev = derive_effect(row.get(EFF, ""))
    wrk, wrk_ev = derive_workaround(row.get(WRK, ""))
    rec, rec_ev = derive_recovery_date(row.get(REC, ""))
    return {
        "services": svc, "services_evidence": svc_ev,
        "effect": eff, "effect_evidence": eff_ev,
        "workaround": wrk, "workaround_evidence": wrk_ev,
        "recovery_date": rec, "recovery_evidence": rec_ev,
    }

# ------------------------------------------------------------------ input ----
def read_sheet(path):
    """Read a coding sheet from .csv/.tsv or .xlsx. Returns list of dicts."""
    low = path.lower()
    if low.endswith((".xlsx", ".xlsm")):
        try:
            from openpyxl import load_workbook
        except ImportError:
            raise SystemExit("reading .xlsx needs openpyxl; or export the tab to .csv")
        wb = load_workbook(path, data_only=True)
        ws = wb[wb.sheetnames[0]]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        hdr = [norm(h) for h in rows[0]]
        out = []
        for r in rows[1:]:
            rec = {hdr[i]: r[i] for i in range(min(len(hdr), len(r))) if hdr[i]}
            if any(not is_blank(v) for v in rec.values()):
                out.append(rec)
        return out
    delim = "\t" if low.endswith((".tsv", ".txt")) else ","
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rdr = csv.DictReader(fh, delimiter=delim)
        return [r for r in rdr if any(not is_blank(v) for v in r.values())]

def key_of(row):
    """Join key: prefer the hash, fall back to year+rank."""
    h = norm(row.get(HASH, ""))
    if h:
        return h
    return f"{norm(row.get(YEAR,''))}:{norm(row.get(RANK,''))}"

def label_of(row):
    """Human reference the user asked for: rank-in-year."""
    return f"{norm(row.get(YEAR,'?'))} rank {norm(row.get(RANK,'?'))}"
