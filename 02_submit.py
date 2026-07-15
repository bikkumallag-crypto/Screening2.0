"""
02_submit.py — newsubmit pending companies to the Message Batches API in chunks.

Usage:
    export ANTHROPIC_API_KEY=sk-ant-...
    python 02_submit.py          # one chunk of CHUNK_SIZE
    python 02_submit.py --all    # keep going until none pending
"""
import sys
import anthropic
from sqlalchemy import select, update, insert, func
from db import engine, companies, batches, submissions

CHUNK_SIZE = 2000
MODEL = "claude-sonnet-4-6"
MAX_WEB_SEARCHES = 6
SYSTEM_PROMPT = open("system_prompt.txt").read()

def build_request(row):
    cid, name, address, city, state, zipc, naics = row
    return {
        "custom_id": cid,
        "params": {
            "model": MODEL, "max_tokens": 4000,
            "system": [{"type": "text", "text": SYSTEM_PROMPT,
                        "cache_control": {"type": "ephemeral"}}],
            "tools": [{"type": "web_search_20250305", "name": "web_search",
                       "max_uses": MAX_WEB_SEARCHES}],
            "messages": [{"role": "user", "content":
                f"Screen this company:\nName: {name}\nAddress: {address}, {city}, {state} {zipc}\n"
                f"NAICS (from our list, may be wrong): {naics or 'unknown'}"}],
        },
    }

def submit_one_chunk(client):
    with engine.begin() as conn:
        rows = conn.execute(select(companies.c.company_id, companies.c.name,
                                   companies.c.address, companies.c.city,
                                   companies.c.state, companies.c.zip, companies.c.naics)
                            .where(companies.c.status == "pending")
                            .limit(CHUNK_SIZE)).fetchall()
        if not rows:
            print("No pending companies."); return False
        batch = client.messages.batches.create(requests=[build_request(r) for r in rows])
        print(f"Submitted batch {batch.id} with {len(rows)} companies")
        conn.execute(insert(batches).values(batch_id=batch.id, submitted_at=func.now(),
                                            request_count=len(rows), status="in_progress"))
        for r in rows:
            conn.execute(insert(submissions).values(company_id=r[0], batch_id=batch.id, attempt=1))
            conn.execute(update(companies).where(companies.c.company_id == r[0])
                         .values(status="submitted", updated_at=func.now()))
    return True

if __name__ == "__main__":
    client = anthropic.Anthropic()
    if "--all" in sys.argv:
        while submit_one_chunk(client):
            pass
    else:
        submit_one_chunk(client)