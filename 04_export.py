"""
04_export.py — export tier CSVs (works against SQLite or Azure SQL alike).
The report_md column is included, so each row carries its full readable report.
"""
import os
import pandas as pd
from db import engine

OUT = "exports"
Q = """SELECT c.name, c.address, c.city, c.state, c.zip,
              r.* FROM results r JOIN companies c ON c.company_id = r.company_id"""

def main():
    os.makedirs(OUT, exist_ok=True)
    df = pd.read_sql(Q, engine)
    df.sort_values("total_score", ascending=False, inplace=True)
    df[df.tier.isin(["A", "B"])].to_csv(f"{OUT}/priority_list.csv", index=False)
    df[df.tier == "C"].to_csv(f"{OUT}/development_list.csv", index=False)
    df[df.tier == "U"].to_csv(f"{OUT}/manual_review.csv", index=False)
    df[df.tier == "D"].to_csv(f"{OUT}/excluded.csv", index=False)
    df.to_csv(f"{OUT}/full_dump.csv", index=False)
    print(df.tier.value_counts().to_string())
    print(f"Exports in ./{OUT}/")

if __name__ == "__main__":
    main()
