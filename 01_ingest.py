"""
01_ingest.py — Load your business CSV into the database (SQLite or Azure SQL).

Usage:
    python db.py                      # once, creates tables
    python 01_ingest.py businesses.csv

CSV columns expected: name, address, city, state, zip, naics
Optional column: source (e.g. karp / bidready / mailchimp)
"""
import sys, hashlib, re
import pandas as pd
from sqlalchemy import insert
from db import engine, companies

def normalize(s):
    s = (s or "").upper().strip()
    s = re.sub(r"[.,']", "", s)
    s = re.sub(r"\b(LLC|INC|INCORPORATED|CORP|CORPORATION|CO|COMPANY|LTD)\b", "", s)
    return re.sub(r"\s+", " ", s).strip()

def company_id(nn, address, zipc):
    key = f"{nn}|{normalize(address)}|{(zipc or '').strip()[:5]}"
    return hashlib.sha1(key.encode()).hexdigest()[:16]

def main(csv_path):
    df = pd.read_csv(csv_path, dtype=str).fillna("")
    inserted, dupes = 0, 0
    with engine.begin() as conn:
        seen = {r[0] for r in conn.execute(companies.select().with_only_columns(companies.c.company_id))}
        for _, r in df.iterrows():
            nn = normalize(r.get("name", ""))
            cid = company_id(nn, r.get("address", ""), r.get("zip", ""))
            if cid in seen:
                dupes += 1; continue
            seen.add(cid)
            conn.execute(insert(companies).values(
                company_id=cid, name=r.get("name"), norm_name=nn,
                address=r.get("address"), city=r.get("city"),
                state=r.get("state"), zip=r.get("zip"),
                naics=r.get("naics"), sources=r.get("source", ""),
                status="pending"))
            inserted += 1
    print(f"Inserted {inserted}, skipped {dupes} duplicates.")

if __name__ == "__main__":
    main(sys.argv[1])
