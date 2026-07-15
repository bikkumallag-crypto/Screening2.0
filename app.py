"""
app.py — Supplier Screening web front end (all-in-one).

Three things in one app:
  1. UPLOAD  — drop an Excel/CSV of businesses; it ingests + submits to the AI in the background,
               and shows live progress (how many pending / submitted / scored).
  2. RESULTS — a table of every business with tier, score, status, and a "Report PDF" that opens.
  3. STATUS  — set each business's status inline; export the current view to CSV.

Run:
    pip install streamlit sqlalchemy pandas anthropic reportlab openpyxl
    export ANTHROPIC_API_KEY=sk-ant-...
    streamlit run app.py

The heavy lifting (submit/collect) reuses your existing pipeline modules.
A background thread runs the submit->collect loop so the UI stays responsive.
"""
import os, threading, time, subprocess, sys
from datetime import datetime
import pandas as pd
import streamlit as st
from sqlalchemy import text

from db import engine, init_db
import importlib

# import the numbered pipeline modules (filenames start with digits, so import by loader)
ingest = importlib.import_module("01_ingest") if os.path.exists("01_ingest.py") else None

st.set_page_config(page_title="Supplier Screening", page_icon="🏗️", layout="wide")

# On Streamlit Cloud there is no terminal to `export` the key, so read it from
# st.secrets and place it in the environment for the subprocess scripts to use.
try:
    if "ANTHROPIC_API_KEY" in st.secrets:
        os.environ["ANTHROPIC_API_KEY"] = st.secrets["ANTHROPIC_API_KEY"]
except Exception:
    pass  # no secrets file locally is fine; the exported env var is used instead


# ── Screening mode: always visible in the sidebar so it applies to uploads AND resumes ──
with st.sidebar:
    st.header("⚙️ Screening mode")
    _mode = st.radio(
        "How should companies be screened?",
        ["⚡ Fast", "🐢 Batch"],
        index=0,
        help="Fast = synchronous API, results in minutes, ~2x cost. Best for testing and demos.\n\n"
             "Batch = Batch API queue, 50% cheaper, usually under an hour (guaranteed 24h). "
             "Best for large real runs.")
    FAST = _mode.startswith("⚡")
    if FAST:
        st.success("**Fast** · results in minutes\n\n~$0.10–0.14 per company")
    else:
        st.info("**Batch** · results in up to ~1 hour\n\n~$0.05–0.07 per company")
    st.caption("Tip: use Fast while testing, Batch for the full 20k+ list.")

STATUSES = ["Screened", "Contacted", "Engaged", "Assessment 2 Sent",
            "Assessment 2 Complete", "In Development", "Ready for Bid"]
TIER_LABEL = {"A": "A · Strong fit", "B": "B · Conditional", "C": "C · Development",
              "D": "D · Not a fit", "U": "U · Manual review", "F": "F · Screening failed"}
TIER_COLOR = {"A": "#16a34a", "B": "#d97706", "C": "#0284c7", "D": "#64748b",
              "U": "#7c3aed", "F": "#dc2626"}

# ── ensure DB + nav tables exist ──
init_db()
with engine.begin() as conn:
    conn.execute(text("""CREATE TABLE IF NOT EXISTS nav_status (
        company_id VARCHAR(16) PRIMARY KEY, status VARCHAR(40), updated_at VARCHAR(30))"""))

# ─────────────────────────── background worker ───────────────────────────
# Runs submit + collect in a thread so the browser stays responsive.
_worker = {"running": False, "log": []}

def _log(msg):
    _worker["log"].append(f"{datetime.now():%H:%M:%S} · {msg}")
    _worker["log"] = _worker["log"][-12:]

def run_pipeline_bg(fast=False):
    if _worker["running"]:
        return
    _worker["running"] = True
    def job():
        try:
            env = dict(os.environ)
            if fast:
                # FAST PATH: synchronous screening, results in minutes
                _log("Fast screening started (results in minutes)…")
                r = subprocess.run([sys.executable, "02_submit_fast.py"], env=env,
                                   capture_output=True, text=True)
                for line in (r.stdout or "").strip().splitlines()[-8:]:
                    _log(line[:90])
                _log("Fast screening finished.")
                return
            # BATCH PATH — the production path for large runs (20k+)
            _log("Submitting pending companies in batches…")
            subprocess.run([sys.executable, "02_submit.py", "--all"], env=env, check=False)
            _log("Submitted. Batches complete within 24h (usually 1-2h). Polling…")
            # Poll for up to ~24h (matches the Batch API guarantee). Safe to interrupt:
            # state lives in the database, so re-running resumes exactly where it left off.
            POLL_SECONDS = 60
            MAX_CYCLES = 1440          # 1440 x 60s = 24 hours
            for cycle in range(MAX_CYCLES):
                r = subprocess.run([sys.executable, "03_collect.py"], env=env,
                                   capture_output=True, text=True)
                for line in (r.stdout or "").strip().splitlines()[-2:]:
                    _log(line[:90])
                # re-submit anything that was re-queued for retry
                subprocess.run([sys.executable, "02_submit.py", "--all"], env=env, check=False)
                with engine.connect() as conn:
                    remaining = conn.execute(text(
                        "SELECT COUNT(*) FROM companies WHERE status IN "
                        "('pending','submitted','retry')")).scalar()
                    scored = conn.execute(text(
                        "SELECT COUNT(*) FROM companies WHERE status='scored'")).scalar()
                if remaining == 0:
                    _log(f"All done — {scored} companies scored.")
                    break
                if cycle % 5 == 0:      # log a heartbeat every ~5 min, not every minute
                    _log(f"{scored} scored, {remaining} still processing…")
                time.sleep(POLL_SECONDS)
        finally:
            _worker["running"] = False
    threading.Thread(target=job, daemon=True).start()

# ─────────────────────────── data helpers ───────────────────────────
def counts():
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT status, COUNT(*) FROM companies GROUP BY status")).fetchall()
    return {s: n for s, n in rows}

def load_results():
    q = """SELECT c.company_id, c.name, c.city, c.state,
                  r.tier, r.total_score, r.category, r.phone_number,
                  r.employee_count, r.gap_flags, r.report_md, r.overall_confidence
           FROM companies c LEFT JOIN results r ON r.company_id = c.company_id
           WHERE r.company_id IS NOT NULL"""
    return pd.read_sql(q, engine)

def get_status(cid):
    with engine.connect() as conn:
        row = conn.execute(text("SELECT status FROM nav_status WHERE company_id=:c"), {"c": cid}).fetchone()
    return row[0] if row else "Screened"

def set_status(cid, s):
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM nav_status WHERE company_id=:c"), {"c": cid})
        conn.execute(text("INSERT INTO nav_status (company_id,status,updated_at) VALUES (:c,:s,:t)"),
                     {"c": cid, "s": s, "t": datetime.now().isoformat(timespec="minutes")})

def ensure_pdf(cid, name, row):
    from pdf_report import generate_pdf, REPORT_DIR
    path = os.path.join(REPORT_DIR, f"{cid}.pdf")
    if not os.path.exists(path):
        generate_pdf(cid, name, row)
    return path

# ─────────────────────────── UI ───────────────────────────
st.title("🏗️ Supplier Screening")
st.caption("Micron / Bechtel supply chain · Clay, NY")

tab_upload, tab_results = st.tabs(["📤 Upload & Process", "📋 Businesses & Reports"])

# ===== TAB 1: UPLOAD =====
with tab_upload:
    st.subheader("Upload a list of businesses")
    st.write("Excel (.xlsx) or CSV with columns: **name, address, city, state, zip, naics** "
             "(source optional).")
    file = st.file_uploader("Choose file", type=["xlsx", "xls", "csv"])
    if file is not None:
        df = pd.read_excel(file) if file.name.lower().endswith(("xlsx", "xls")) else pd.read_csv(file)
        df = df.fillna("").astype(str)
        st.write(f"**{len(df)} rows** found. Preview:")
        st.dataframe(df.head(10), use_container_width=True)
        st.caption(f"Screening mode: **{_mode}** (change it in the sidebar)")
        if st.button("✅ Ingest & start screening", type="primary"):
            tmp = "_uploaded.csv"
            df.to_csv(tmp, index=False)
            subprocess.run([sys.executable, "01_ingest.py", tmp], check=False)
            run_pipeline_bg(fast=FAST)
            st.success("Ingested. Screening started — results appear as they complete."
                       + (" Fast mode: expect a few minutes." if FAST
                          else " Batch mode: expect up to ~1 hour."))

    st.divider()
    st.subheader("Progress")
    c = counts()
    total = sum(c.values()) or 0
    scored = c.get("scored", 0)
    in_flight = c.get("pending", 0) + c.get("submitted", 0) + c.get("retry", 0)
    review = c.get("manual_review", 0)
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Total", total)
    col2.metric("Scored ✅", scored)
    col3.metric("In progress ⏳", in_flight)
    col4.metric("Manual review", review)
    if total:
        st.progress(scored / total, text=f"{scored} of {total} scored")
    if _worker["running"]:
        st.info("⚙️ Background screening is running… this page auto-refreshes.")
    if _worker["log"]:
        with st.expander("Activity log", expanded=_worker["running"]):
            st.code("\n".join(reversed(_worker["log"])))
    colr1, colr2 = st.columns(2)
    if colr1.button("🔄 Refresh"):
        st.rerun()
    if colr2.button("▶️ Resume processing (if stopped)"):
        run_pipeline_bg(fast=FAST); st.rerun()
    if _worker["running"]:
        time.sleep(3); st.rerun()

# ===== TAB 2: RESULTS =====
with tab_results:
    # Companies that need manual review (no valid result row) — show them so they aren't invisible
    review_df = pd.read_sql(
        "SELECT company_id, name, city, state, status FROM companies "
        "WHERE status IN ('manual_review','retry','submitted','pending')", engine)
    if not review_df.empty:
        with st.expander(f"⚠️ {len(review_df)} business(es) not yet scored (in progress or need manual review)",
                         expanded=True):
            st.caption("These have no report yet — they're still processing, or screening didn't complete. "
                       "Manual-review items usually just need re-running (see the Upload tab → Resume).")
            st.dataframe(review_df.rename(columns={
                "name": "Business", "city": "City", "state": "State", "status": "Status"
            })[["Business", "City", "State", "Status"]], use_container_width=True, hide_index=True)

    df = load_results()
    if df.empty:
        st.info("No scored businesses yet. Upload a list and run screening in the first tab.")
    else:
        # headline
        cc = st.columns(6)
        for col, t_ in zip(cc, ["A", "B", "C", "U", "D", "F"]):
            col.metric(TIER_LABEL[t_], int((df.tier == t_).sum()))

        colf1, colf2 = st.columns([2, 3])
        tiers = colf1.multiselect("Filter tiers", ["A", "B", "C", "U", "D", "F"],
                                  default=["A", "B", "C", "U", "F"])
        search = colf2.text_input("Search name / city")
        view = df[df.tier.isin(tiers)]
        if search:
            view = view[view.name.str.contains(search, case=False, na=False)
                        | view.city.str.contains(search, case=False, na=False)]
        view = view.sort_values("total_score", ascending=False)

        # attach current status
        view = view.copy()
        view["status"] = view.company_id.apply(get_status)

        st.write(f"**{len(view)} businesses**")

        # header row
        h = st.columns([3, 1, 1, 2, 2, 1])
        for col, lbl in zip(h, ["Business", "Tier", "Score", "Status", "Phone", "Report"]):
            col.markdown(f"**{lbl}**")

        for _, r in view.iterrows():
            cid = r.company_id
            cols = st.columns([3, 1, 1, 2, 2, 1])
            cols[0].write(f"{r['name']}  \n<span style='color:#888;font-size:0.8em'>{r['city']}, {r['state']}</span>",
                          unsafe_allow_html=True)
            cols[1].markdown(
                f"<span style='background:{TIER_COLOR.get(r['tier'],'#888')};color:white;"
                f"padding:2px 8px;border-radius:4px;font-weight:700'>{r['tier']}</span>",
                unsafe_allow_html=True)
            cols[2].write(f"{r['total_score']:.0f}" if pd.notna(r.get('total_score')) else "—")
            new = cols[3].selectbox("s", STATUSES, index=STATUSES.index(r["status"]) if r["status"] in STATUSES else 0,
                                    key=f"st_{cid}", label_visibility="collapsed")
            if new != r["status"]:
                set_status(cid, new); st.rerun()
            cols[4].write(r["phone_number"] or "—")
            # PDF: generate on demand and offer download/open
            row_dict = r.to_dict()
            pdf_path = ensure_pdf(cid, r["name"], row_dict)
            with open(pdf_path, "rb") as f:
                cols[5].download_button("📄 PDF", f, file_name=f"{r['name']}.pdf",
                                        mime="application/pdf", key=f"pdf_{cid}")

        st.divider()
        # CSV export of the current view
        export = view.drop(columns=["report_md"]).copy()
        st.download_button("⬇️ Export this view to CSV",
                           export.to_csv(index=False).encode(),
                           file_name="screening_export.csv", mime="text/csv",
                           type="primary")