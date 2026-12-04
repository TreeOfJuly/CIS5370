import csv
import hashlib
import re

INPUT_FILE = "filtered_670.csv"  # Change to match your uploaded filename in OnlineGDB
OUTPUT_FILE = "candidates_to_review.csv"


def extract_year(date_val: str):
    """Extract a 4-digit year from formats like '2021-05-14', '05/14/2021', or '2021'."""
    if not date_val:
        return None
    s = date_val.strip()
    if re.fullmatch(r"\d{4}", s):
        return int(s)
    m4_start = re.match(r"^(\d{4})[-/]", s)
    if m4_start:
        return int(m4_start.group(1))
    m4_end = re.search(r"[-/](\d{4})$", s)
    if m4_end:
        return int(m4_end.group(1))
    m_any = re.search(r"\b(20\d{2})\b", s)
    return int(m_any.group(1)) if m_any else None


with open(INPUT_FILE, mode="r", encoding="utf-8-sig", newline="") as f:
    reader = csv.DictReader(f)
    raw_fieldnames = list(reader.fieldnames or [])
    rows = list(reader)

print(f"Loaded {len(rows)} rows from {INPUT_FILE}")
print("First 8 columns:", raw_fieldnames[:8])

# Optional filter guard in case INPUT_FILE is the full dataset rather than pre-filtered 670 rows:
# Only filters if 'sector' exists and rows aren't already Healthcare-only
if "sector" in raw_fieldnames:
    hc_rows = [r for r in rows if (r.get("sector") or "").strip().lower() == "healthcare"]
    if 0 < len(hc_rows) < len(rows):
        rows = hc_rows
        print(f"Filtered to sector == Healthcare: {len(rows)} rows")

matched_rows = []
unparsed_dates = 0

for row in rows:
    uid = (row.get("uuid") or "").strip()
    if not uid:
        continue

    yr = extract_year(row.get("incident-date", ""))
    if yr is None:
        unparsed_dates += 1
        continue

    if yr in (2020, 2021, 2022, 2023):
        row_copy = dict(row)
        row_copy["year"] = str(yr)
        row_copy["sha256_uuid"] = hashlib.sha256(uid.encode("utf-8")).hexdigest()
        matched_rows.append(row_copy)

print(f"Unparseable incident-date rows skipped: {unparsed_dates}")
print(f"Total rows in 2020-2023: {len(matched_rows)}")

# Deterministic sort within each year by SHA-256 of uuid, then uuid
matched_rows.sort(key=lambda r: (int(r["year"]), r["sha256_uuid"], (r.get("uuid") or "").strip()))

year_counts = {2020: 0, 2021: 0, 2022: 0, 2023: 0}
for row in matched_rows:
    y = int(row["year"])
    year_counts[y] += 1
    row["rank_in_year"] = str(year_counts[y])
    row["decision"] = ""          # Fill in spreadsheet: 'select' or 'exclude'
    row["exclusion_reason"] = ""  # Fill in spreadsheet: insurer, vendor, pharma, no_ransomware, duplicate
    row["notes"] = ""

review_cols = ["year", "sha256_uuid", "rank_in_year", "decision", "exclusion_reason", "notes"]
out_fields = raw_fieldnames + [c for c in review_cols if c not in raw_fieldnames]

with open(OUTPUT_FILE, mode="w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=out_fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(matched_rows)

print("Counts per year (2020-2023):", year_counts)
print(f"Wrote {len(matched_rows)} sorted rows to {OUTPUT_FILE}")
