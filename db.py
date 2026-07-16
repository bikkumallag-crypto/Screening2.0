"""
db.py — one connection layer for BOTH local testing and Azure.

Default (nothing set):        SQLite file companies.db  (free, local)
Azure SQL Database (Basic):   set the DATABASE_URL environment variable, e.g.

  export DATABASE_URL="mssql+pyodbc://youruser:yourpass@yourserver.database.windows.net:1433/supplierdb?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=yes"

Everything else in the pipeline stays identical — SQLAlchemy handles the dialect.

The `results` table below is the FULLY FLATTENED version: every field from the
model's JSON gets its own real SQL column, so you can view/filter it as normal
structured data in Azure Portal, SSMS, Power BI, or Excel. Two special columns:
  report_md  -> the human-readable screening report (generated from the JSON)
  raw_json   -> the complete original JSON, untouched, as backup
"""
import os
from sqlalchemy import (create_engine, MetaData, Table, Column,
                        String, Integer, Float, Text, Boolean, DateTime, func)

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///companies.db")
engine = create_engine(DATABASE_URL, future=True)
meta = MetaData()

companies = Table("companies", meta,
    Column("company_id", String(16), primary_key=True),
    Column("name", String(300)), Column("norm_name", String(300)),
    Column("address", String(300)), Column("city", String(100)),
    Column("state", String(10)), Column("zip", String(10)),
    Column("naics", String(50)), Column("sources", String(200)),
    Column("status", String(20), default="pending"),
    Column("created_at", DateTime, server_default=func.now()),
    Column("updated_at", DateTime, server_default=func.now()),
)

batches = Table("batches", meta,
    Column("batch_id", String(64), primary_key=True),
    Column("submitted_at", DateTime), Column("ended_at", DateTime),
    Column("request_count", Integer), Column("status", String(20)),
)

submissions = Table("submissions", meta,
    Column("company_id", String(16), primary_key=True),
    Column("batch_id", String(64), primary_key=True),
    Column("attempt", Integer),
    Column("result_type", String(20)), Column("error", Text),
)

results = Table("results", meta,
    Column("company_id", String(16), primary_key=True),
    # --- identity ---
    Column("identity_verified", Boolean),
    Column("identity_confidence", Float),
    # --- basic profile ---
    Column("legal_name", String(300)),
    Column("website", String(500)),
    Column("naics_observed", String(200)),        # comma-joined
    Column("years_in_business", String(50)),
    Column("employee_estimate", String(50)),
    Column("revenue_estimate", String(100)),
    Column("locations", Text),                    # comma-joined
    # --- relevance ---
    Column("trade", String(300)),
    Column("maps_to_procurement", Boolean),
    Column("procurement_categories", String(300)),
    # --- qualifications ---
    Column("state_license_found", Boolean),
    Column("state_license_detail", Text),
    Column("sam_gov_found", Boolean),
    Column("certifications", String(300)),        # e.g. 'MWBE, DBE'
    Column("union_affiliation", String(300)),
    Column("bonding_insurance", Text),
    Column("osha_violations_found", Boolean),
    Column("public_industrial_projects", Text),   # joined project names
    # --- capacity ---
    Column("largest_project_evidence", Text),
    Column("service_radius_note", String(300)),
    Column("iso_9001", Boolean),
    # --- reputation & category-specific ---
    Column("google_rating", Float),
    Column("google_review_count", Integer),
    Column("bbb_rating", String(20)),
    Column("review_themes", Text),
    Column("category_checklist", String(100)),
    Column("category_findings", Text),
    # --- firmographics ---
    Column("phone_number", String(40)),
    Column("employee_count", String(50)),
    Column("sales_volume", String(100)),
    Column("largest_contract_size", String(100)),
    Column("average_contract_size", String(100)),
    Column("bonding_capacity_per_job", String(100)),
    # --- scoring ---
    Column("s_relevance", Float), Column("s_track", Float),
    Column("s_capacity", Float), Column("s_quals", Float),
    Column("s_geo", Float), Column("s_diversity", Float),
    Column("total_score", Float),
    Column("tier", String(2)),
    Column("category", String(50)),
    Column("overall_confidence", Float),
    Column("gap_flags", String(500)),             # comma-joined
    Column("red_flags", String(500)),
    Column("rationale", Text),
    Column("source_urls", Text),                  # newline-joined
    # --- the two special columns ---
    Column("report_md", Text),                    # human-readable report (from JSON)
    Column("raw_json", Text),                     # full original JSON
    Column("scored_at", DateTime, server_default=func.now()),
)

def init_db():
    meta.create_all(engine)
    print(f"Tables ready on: {DATABASE_URL.split('@')[-1] if '@' in DATABASE_URL else DATABASE_URL}")

if __name__ == "__main__":
    init_db()
