"""
03_collect.py — download batch results, flatten JSON into SQL columns,
generate the per-company report, store everything.

Works identically on local SQLite and Azure SQL (set DATABASE_URL — see db.py).
Optionally archives raw JSONL to Azure Blob Storage (set AZURE_STORAGE_CONNECTION_STRING).

Usage:
    python db.py           # once, to create tables
    python 03_collect.py   # run every ~15 min until all batches collected
"""
import os, json, re
import anthropic
from sqlalchemy import select, update, insert, func
from db import engine, companies, batches, submissions, results
from flatten_and_report import flatten, failed_row

RAW_DIR = "raw_results"
BLOB_CONN = os.environ.get("AZURE_STORAGE_CONNECTION_STRING")  # optional
BLOB_CONTAINER = "screening-raw"

def extract_json(text: str):
    """Pull the JSON object out of the model's reply, tolerating preamble/fences.
    Tries the outermost {...}, then scans for the first balanced object."""
    text = re.sub(r"```(json)?", "", text).strip()
    # 1) fast path: outermost braces
    s, e = text.find("{"), text.rfind("}")
    if s != -1 and e != -1:
        try:
            return json.loads(text[s:e + 1])
        except json.JSONDecodeError:
            pass
    # 2) scan for the first *balanced* JSON object (handles preamble containing braces)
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
    raise ValueError("no complete JSON object in model output (likely truncated)")

def upload_to_blob(path: str):
    """Optional: archive the raw JSONL to Azure Blob Storage."""
    if not BLOB_CONN:
        return
    from azure.storage.blob import BlobServiceClient
    svc = BlobServiceClient.from_connection_string(BLOB_CONN)
    try:
        svc.create_container(BLOB_CONTAINER)
    except Exception:
        pass  # already exists
    with open(path, "rb") as f:
        svc.get_blob_client(BLOB_CONTAINER, os.path.basename(path)).upload_blob(f, overwrite=True)
    print(f"  archived to Azure Blob: {BLOB_CONTAINER}/{os.path.basename(path)}")

def store_result(conn, cid: str, rec: dict):
    row = flatten(cid, rec)                       # JSON -> flat columns + report_md
    conn.execute(results.delete().where(results.c.company_id == cid))
    conn.execute(insert(results).values(**row))
    conn.execute(update(companies).where(companies.c.company_id == cid)
                 .values(status="scored", updated_at=func.now()))

def handle_failure(conn, cid: str, batch_id: str, rtype: str, err: str):
    conn.execute(update(submissions)
                 .where(submissions.c.company_id == cid, submissions.c.batch_id == batch_id)
                 .values(result_type=rtype, error=err[:2000]))
    attempts = conn.execute(select(func.count()).select_from(submissions)
                            .where(submissions.c.company_id == cid)).scalar()
    final = attempts >= 2
    conn.execute(update(companies).where(companies.c.company_id == cid)
                 .values(status="manual_review" if final else "retry",
                         updated_at=func.now()))
    if final:
        # Never let a business disappear. Only write a placeholder if one wasn't
        # already written by the JSON-failure path above (that one has richer detail).
        exists = conn.execute(select(func.count()).select_from(results)
                              .where(results.c.company_id == cid)).scalar()
        if not exists:
            nm = conn.execute(select(companies.c.name)
                              .where(companies.c.company_id == cid)).scalar() or ""
            conn.execute(insert(results).values(**failed_row(cid, nm, f"{rtype}: {err}", "")))

def collect_batch(client, batch_id: str):
    batch = client.messages.batches.retrieve(batch_id)
    if batch.processing_status != "ended":
        print(f"{batch_id}: still {batch.processing_status} "
              f"({batch.request_counts.succeeded} succeeded so far)")
        return

    os.makedirs(RAW_DIR, exist_ok=True)
    raw_path = os.path.join(RAW_DIR, f"{batch_id}.jsonl")
    ok = fail = bad = 0

    with engine.begin() as conn, open(raw_path, "w") as raw:
        for result in client.messages.batches.results(batch_id):
            raw.write(result.model_dump_json() + "\n")
            cid = result.custom_id
            if result.result.type == "succeeded":
                text = "".join(b.text for b in result.result.message.content
                               if b.type == "text")
                try:
                    store_result(conn, cid, extract_json(text))
                    conn.execute(update(submissions)
                                 .where(submissions.c.company_id == cid,
                                        submissions.c.batch_id == batch_id)
                                 .values(result_type="succeeded"))
                    ok += 1
                except (ValueError, KeyError, json.JSONDecodeError) as e:
                    # Store a visible "screening failed" record so the business is never invisible
                    nm = conn.execute(select(companies.c.name)
                                      .where(companies.c.company_id == cid)).scalar() or ""
                    frow = failed_row(cid, nm, str(e), text)
                    conn.execute(results.delete().where(results.c.company_id == cid))
                    conn.execute(insert(results).values(**frow))
                    handle_failure(conn, cid, batch_id, "invalid_json", str(e)); bad += 1
            else:
                err = getattr(result.result, "error", None)
                handle_failure(conn, cid, batch_id, result.result.type,
                               json.dumps(err.model_dump()) if err else ""); fail += 1
        conn.execute(update(batches).where(batches.c.batch_id == batch_id)
                     .values(status="collected", ended_at=func.now()))

    print(f"{batch_id}: {ok} scored, {fail} failed, {bad} bad JSON -> {raw_path}")
    upload_to_blob(raw_path)

if __name__ == "__main__":
    client = anthropic.Anthropic()
    with engine.connect() as conn:
        pending = conn.execute(select(batches.c.batch_id)
                               .where(batches.c.status == "in_progress")).fetchall()
    if not pending:
        print("No batches awaiting collection.")
    for (bid,) in pending:
        collect_batch(client, bid)
    with engine.begin() as conn:
        n = conn.execute(update(companies).where(companies.c.status == "retry")
                         .values(status="pending")).rowcount
        if n:
            print(f"Re-queued {n} companies for retry (next 02_submit run picks them up).")