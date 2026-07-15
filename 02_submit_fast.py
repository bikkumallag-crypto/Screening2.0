"""
02_submit_fast.py — FAST screening for testing & demos (no batch queue).

Uses the regular (synchronous) API instead of the Batch API:
  - Results in ~30-90 seconds per company instead of waiting in a batch queue
  - Runs several companies at once (threads), so 25 companies takes ~2-5 minutes
  - Costs ~2x the batch price (i.e. ~$0.10-0.14/company instead of ~$0.05-0.07)
    -> for a 25-company pilot that's roughly $1-3 more. Worth it for instant feedback.

USE THIS FOR: pilots, demos, testing, anything under ~500 companies.
USE 02_submit.py + 03_collect.py FOR: the real 20k+ runs where cost matters and you can wait.

Usage:
    export ANTHROPIC_API_KEY=sk-ant-...
    python 02_submit_fast.py            # screens ALL pending companies
    python 02_submit_fast.py --limit 5  # just the first 5 (cheap smoke test)
"""
import sys, json, re, os
from concurrent.futures import ThreadPoolExecutor, as_completed
import anthropic
from sqlalchemy import select, update, insert, func
from db import engine, companies, results
from flatten_and_report import flatten, failed_row

MODEL = "claude-sonnet-4-6"
MAX_WEB_SEARCHES = 6
MAX_TOKENS = 4000
PARALLEL = 5          # how many companies to screen at the same time
SYSTEM_PROMPT = open("system_prompt.txt").read()

client = anthropic.Anthropic()


def extract_json(text: str):
    """Same tolerant parser as 03_collect.py."""
    text = re.sub(r"```(json)?", "", text).strip()
    s, e = text.find("{"), text.rfind("}")
    if s != -1 and e != -1:
        try:
            return json.loads(text[s:e + 1])
        except json.JSONDecodeError:
            pass
    depth, start, in_str, esc = 0, None, False, False
    for i, ch in enumerate(text):
        if in_str:
            if esc: esc = False
            elif ch == "\\": esc = True
            elif ch == '"': in_str = False
            continue
        if ch == '"': in_str = True
        elif ch == "{":
            if depth == 0: start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start is not None:
                try:
                    return json.loads(text[start:i + 1])
                except json.JSONDecodeError:
                    start = None
    raise ValueError("no complete JSON object (likely truncated)")


def screen_one(row):
    """Screen a single company synchronously. Returns (company_id, record|None, error|None)."""
    cid, name, address, city, state, zipc, naics = row
    user_msg = (f"Screen this company:\n"
                f"Name: {name}\nAddress: {address}, {city}, {state} {zipc}\n"
                f"NAICS (from our list, may be wrong): {naics or 'unknown'}")
    try:
        msg = client.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=[{"type": "text", "text": SYSTEM_PROMPT,
                     "cache_control": {"type": "ephemeral"}}],
            tools=[{"type": "web_search_20250305", "name": "web_search",
                    "max_uses": MAX_WEB_SEARCHES}],
            messages=[{"role": "user", "content": user_msg}],
        )
        text = "".join(b.text for b in msg.content if b.type == "text")
        return cid, extract_json(text), None
    except Exception as e:
        return cid, None, str(e)


def main():
    limit = None
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])

    with engine.connect() as conn:
        q = select(companies.c.company_id, companies.c.name, companies.c.address,
                   companies.c.city, companies.c.state, companies.c.zip, companies.c.naics
                   ).where(companies.c.status.in_(["pending", "retry"]))
        if limit:
            q = q.limit(limit)
        rows = conn.execute(q).fetchall()

    if not rows:
        print("No pending companies to screen.")
        return

    print(f"Screening {len(rows)} companies ({PARALLEL} at a time)… "
          f"expect ~{max(1, len(rows) * 45 // PARALLEL // 60)}-{max(2, len(rows) * 90 // PARALLEL // 60)} min\n")

    done = failed = 0
    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        futures = {pool.submit(screen_one, r): r for r in rows}
        for fut in as_completed(futures):
            r = futures[fut]
            cid, rec, err = fut.result()
            name = r[1]
            if rec is None:
                failed += 1
                print(f"  ✗ {name[:40]:40} — JSON PAYLOAD FAILED")
                frow = failed_row(cid, name, str(err), "")
                with engine.begin() as conn:
                    conn.execute(results.delete().where(results.c.company_id == cid))
                    conn.execute(insert(results).values(**frow))
                    conn.execute(update(companies).where(companies.c.company_id == cid)
                                 .values(status="manual_review", updated_at=func.now()))
                continue
            try:
                row_data = flatten(cid, rec)
                with engine.begin() as conn:
                    conn.execute(results.delete().where(results.c.company_id == cid))
                    conn.execute(insert(results).values(**row_data))
                    conn.execute(update(companies).where(companies.c.company_id == cid)
                                 .values(status="scored", updated_at=func.now()))
                done += 1
                print(f"  ✓ {name[:40]:40} → Tier {row_data['tier']} ({row_data['total_score']})")
            except Exception as e:
                failed += 1
                print(f"  ✗ {name[:40]:40} — store error: {str(e)[:50]}")
                frow = failed_row(cid, name, f"store error: {e}", "")
                with engine.begin() as conn:
                    conn.execute(results.delete().where(results.c.company_id == cid))
                    conn.execute(insert(results).values(**frow))
                    conn.execute(update(companies).where(companies.c.company_id == cid)
                                 .values(status="manual_review", updated_at=func.now()))

    print(f"\nDone: {done} scored, {failed} need review.")


if __name__ == "__main__":
    main()
