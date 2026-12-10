# CIS 5370 Final Project — Analyzing Healthcare Ransomware Disruption and Recovery

Ernesto Cardoso, Julio Arboleda, Giovanny Ruiz · Prof. Ruimin Sun · FIU, Fall 2026

A source-backed analysis of 24 healthcare ransomware incidents (2020–2023),
drawn deterministically from Ransomware Decade v1.0.0. The question:

> What do public reports show about how ransomware disrupts healthcare
> services, how they recover, and what remains unclear?

The last clause is the contribution. The dataset already codes broad impact and
recovery attributes; what it does not do is separate **a source that says a
service was unaffected** from **a source that never mentions it**. This
pipeline keeps those apart at every stage, and the reporting-gap table is the
result.

## Requirements

Python 3.9+ and nothing else — every script is standard-library only.
`openpyxl` is optional, and only lets the scripts read `.xlsx` coding sheets
directly; export a tab to `.csv` and no install is needed.

## The dataset

`incidents.csv` is not committed — it is a published artifact that belongs to
its authors, and a committed copy becomes a second source of truth that can
drift. Download it from Ransomware Decade v1.0.0 (Zenodo record 15571866) and
verify before use:

    md5sum incidents.csv   # expected 0937ce926fae9da1b901ebb8f8b27c3c
    md5sum schema.json     # expected 4d85b5bf4cab1cc4c1025e3bb947c4fd

Every run records the input file's SHA-256 in the manifest, so any table in the
report traces back to the exact bytes it came from.

## Stage 1 — deterministic selection

```bash
python3 src/select_incidents.py rank \
        --input incidents.csv \
        --output candidates_to_review.csv \
        --manifest selection_manifest.json
```

Filters to `sector = Healthcare` and incident dates in 2020–2023, orders each
year by `sha256(uuid)`, and walks that order taking the first six eligible
incidents per year. An ineligible or duplicate record is replaced by the next
in order and the reason logged. No human judgment enters the ordering, so the
same input always yields the same 24:

```bash
python3 src/select_incidents.py rank --input incidents.csv --output again.csv
diff candidates_to_review.csv again.csv && echo identical
```

`rank` refuses to run on a suspiciously small pool (`--min-pool`,
`--expect-total`). That gate exists because a truncated export of the shared
sheet silently cost us a day of work early on.

```bash
# the reviewed sheet -> the final 24 + the exclusion log
python3 src/select_incidents.py finalize --reviewed candidates_reviewed.csv \
        --selected-out selected_24.csv --exclusion-out exclusion_log.csv

# compare two candidate sheets (truncation check)
python3 src/select_incidents.py diff --old suspect.csv --new fresh.csv
```

## Stage 2 — evidence verification

Each incident is coded on four fields — affected service, reported operational
effect, workaround, recovery milestone — and **each carries its own source
URL**. `validate_coding.py` enforces that mechanically rather than by eye:

```bash
python3 src/validate_coding.py --coding selected_24.csv \
        --candidates candidates_to_review.csv
python3 src/validate_coding.py --coding double_coded.csv --coder-column
```

It reports a header mismatch, a row that landed one column over, an empty claim
field, a source cell with no URL, a URL missing its `https://`, an article
title pasted where a link belongs, tracking parameters, duplicate SHA-256
values, an off-vocabulary exclusion reason, and a hash/year/rank disagreement
with the candidates file. Exit 1 means errors.

It encodes the project's central distinction rather than treating every blank
as the same thing: a claim field reading `not reported` needs **no** URL, since
it is a statement about the source. `reported absent` is the opposite — a
source positively asserting nothing happened is a claim, and must be citable.

Run against our own sheets it found a shifted row, seven source cells holding
headlines instead of links, and a URL missing its scheme.

## Stage 3 — independent double-coding

Two coders code the same incidents independently; disagreements are compared
and resolved, and the coding guide is revised from what they expose.

```bash
python3 src/agreement.py derive  --sheet stage3_input.csv
python3 src/agreement.py compare --sheet stage3_input.csv --json-out agreement.json
```

**Why there is a derivation step.** The coding sheet stores each field as prose.
Cohen's kappa is defined over categories, so it cannot be computed on
paragraphs: two coders describing one outage in different words are not
disagreeing, and two coders using the same word are not necessarily agreeing.
`schema14.py` derives categories from each coder's text using published,
mechanical rules applied identically to both, and reports every derived value
with the exact substring that produced it — so the derivation can be audited
instead of trusted. Where the prose supports no category the value is `UNCLEAR`
and is excluded from the statistic rather than counted either way.

Read `src/schema14.py` before quoting any coefficient. The vocabularies are a
design decision, and bugs in them have already changed results: a pattern that
missed the plural "networks", and the word "paper" read as evidence of paper
records when it appeared in the clause *"does not document whether paper
records were used"*. Both were caught only because the evidence substring is
printed next to the category.

Metrics: mean Jaccard for the service set (it is multi-label), raw agreement
and Cohen's kappa for effect and workaround, date proximity for recovery. The
script **will not print a kappa it cannot compute** — where both coders use a
single category throughout, kappa is mathematically undefined, and saying so is
the correct output rather than 0.0 or 1.0. It warns below n=6.

## Stage 4 — comparative analysis

```bash
python3 src/analyze.py --coding selected_24.csv --outdir stage4/
```

Writes `analysis.md` and five CSVs: service disruption frequency, the
service-to-workflow matrix, workarounds, recovery trajectory, and reporting
gaps. Table 5 is the finding, and it keeps apart three things a single blank
cell would conflate:

| Column | Means |
|---|---|
| Coder wrote `not reported` | a fact about the source |
| Cell left empty | missing coding work |
| Source cell has no URL | a claim that cannot be checked |

## Layout

```
src/schema14.py           columns + the derivation rules (read this first)
src/select_incidents.py   Stage 1  rank / finalize / diff
src/validate_coding.py    Stage 2  schema and evidence checks
src/agreement.py          Stage 3  derive / compare
src/analyze.py            Stage 4  five tables
CODING_GUIDE.md           controlled vocabularies, evidence standard, calibration
```

`schema14.py` is imported by the other three scripts; it is not optional.

## Scope

Public records only. No hospital systems, patient data, or malware were
accessed. The study reports what sources say about effects after an attack; it
does not reconstruct intrusion methods, estimate how often disruption occurs
across the sector, or infer patient harm from missing evidence. n = 24 supports
the workflow and reporting-gap analysis and nothing wider.

## Data

Ransomware Decade v1.0.0 — *The Ransomware Decade: The Creation of a
Fine-Grained Dataset and a Longitudinal Study*, USENIX Security 2025.
Zenodo record 15571866.
