"""
flatten_and_report.py — newturns the model's JSON into
  (a) one flat dict matching the SQL columns exactly, and
  (b) a human-readable markdown report stored in the report_md column.
"""
import json

WEIGHTS = {"industry_relevance": .30, "track_record": .20, "capacity_scale": .15,
           "qualifications_compliance": .15, "geographic_fit": .10,
           "diversity_alignment": .10}

TIER_LABELS = {"A": "Strong fit — priority outreach", "B": "Conditional fit",
               "C": "Development candidate", "D": "Not a fit (excluded)",
               "U": "Unverifiable — manual review"}

def _join(v, sep=", "):
    if v is None: return None
    if isinstance(v, list):
        return sep.join(str(x) for x in v if x) or None
    return str(v)

def score_and_tier(rec: dict):
    ds = rec.get("dimension_scores", {})
    total = sum(ds.get(d, 0) * w for d, w in WEIGHTS.items())
    if not rec.get("identity_verified") or (rec.get("overall_confidence") or 0) < 0.40:
        return round(total, 1), "U"
    if not rec.get("relevance", {}).get("maps_to_procurement", False):
        return round(total, 1), "D"
    if rec.get("red_flags"):
        return round(total, 1), "D"
    if total >= 75: return round(total, 1), "A"
    if total >= 55: return round(total, 1), "B"
    if total >= 35: return round(total, 1), "C"
    return round(total, 1), "D"

def flatten(cid: str, rec: dict) -> dict:
    """JSON -> one flat row matching db.results columns."""
    prof = rec.get("profile", {}) or {}
    rel  = rec.get("relevance", {}) or {}
    qual = rec.get("qualifications", {}) or {}
    cap  = rec.get("capacity", {}) or {}
    ds   = rec.get("dimension_scores", {}) or {}
    rep  = rec.get("reputation", {}) or {}
    catspec = rec.get("category_specific", {}) or {}
    lic  = qual.get("state_license") or {}
    sam  = qual.get("sam_gov") or {}
    osha = qual.get("osha_history") or {}
    certs = qual.get("certifications") or []
    projects = qual.get("public_industrial_projects") or []
    total, tier = score_and_tier(rec)

    row = {
        "company_id": cid,
        "identity_verified": bool(rec.get("identity_verified")),
        "identity_confidence": rec.get("identity_confidence"),
        "legal_name": prof.get("legal_name"),
        "website": prof.get("website"),
        "naics_observed": _join(prof.get("naics_observed")),
        "years_in_business": _join(prof.get("years_in_business")),
        "employee_estimate": _join(prof.get("employee_estimate")),
        "revenue_estimate": _join(prof.get("revenue_estimate_usd")),
        "locations": _join(prof.get("locations")),
        "trade": rel.get("trade"),
        "maps_to_procurement": bool(rel.get("maps_to_procurement")),
        "procurement_categories": _join(rel.get("procurement_categories")),
        "state_license_found": lic.get("found"),
        "state_license_detail": lic.get("detail") or lic.get("note"),
        "sam_gov_found": sam.get("found"),
        "certifications": _join([c.get("type") if isinstance(c, dict) else c for c in certs]),
        "union_affiliation": _join(qual.get("union_affiliation")),
        "bonding_insurance": _join(qual.get("bonding_insurance_mentions")),
        "osha_violations_found": osha.get("violations_found"),
        "public_industrial_projects": _join(
            [p.get("name") if isinstance(p, dict) else p for p in projects]),
        "largest_project_evidence": cap.get("largest_project_evidence") or cap.get("services_evidence"),
        "service_radius_note": cap.get("service_radius_note"),
        "iso_9001": cap.get("iso_9001"),
        "google_rating": rep.get("google_rating"),
        "google_review_count": rep.get("google_review_count"),
        "bbb_rating": rep.get("bbb_rating"),
        "review_themes": rep.get("review_themes"),
        "category_checklist": catspec.get("checklist_used"),
        "category_findings": _join(
            [f"{f.get('item')}: {f.get('value')}" for f in (catspec.get("findings") or []) if isinstance(f, dict)],
            sep=" | "),
        "phone_number": prof.get("phone_number"),
        "employee_count": prof.get("employee_estimate"),
        "sales_volume": prof.get("sales_volume"),
        "largest_contract_size": prof.get("largest_contract_size"),
        "average_contract_size": prof.get("average_contract_size"),
        "bonding_capacity_per_job": prof.get("bonding_capacity_per_job"),
        "s_relevance": ds.get("industry_relevance"),
        "s_track": ds.get("track_record"),
        "s_capacity": ds.get("capacity_scale"),
        "s_quals": ds.get("qualifications_compliance"),
        "s_geo": ds.get("geographic_fit"),
        "s_diversity": ds.get("diversity_alignment"),
        "total_score": total,
        "tier": tier,
        "category": rec.get("category"),
        "overall_confidence": rec.get("overall_confidence"),
        "gap_flags": _join(rec.get("gap_flags")),
        "red_flags": _join(rec.get("red_flags")),
        "rationale": rec.get("rationale"),
        "source_urls": _join(rec.get("sources"), sep="\n"),
        "raw_json": json.dumps(rec, ensure_ascii=False),
    }
    row["report_md"] = make_report(row)
    return row

def make_report(row: dict) -> str:
    """The human-readable report that lives in the report_md column.
    Renders nicely anywhere markdown is shown; reads fine as plain text too."""
    y = lambda v: "Yes" if v else ("No" if v is not None else "Not found")
    lines = [
        f"# SUPPLIER SCREENING REPORT",
        f"## {row.get('legal_name') or '(name unresolved)'}",
        f"**Tier {row['tier']}** — {TIER_LABELS.get(row['tier'], '')}  |  "
        f"Score **{row['total_score']}/100**  |  Category: {row.get('category') or '—'}  |  "
        f"Confidence: {round((row.get('overall_confidence') or 0)*100)}%",
        "",
        "### Profile",
        f"- Website: {row.get('website') or 'not found'}",
        f"- Trade: {row.get('trade') or '—'}",
        f"- NAICS observed: {row.get('naics_observed') or '—'}",
        f"- Years in business: {row.get('years_in_business') or 'unknown'} | "
        f"Employees: {row.get('employee_estimate') or 'unknown'}",
        f"- Location(s): {row.get('locations') or '—'}",
        "",
        "### Fit for Micron/Bechtel procurement",
        f"- Trade is procured on this project: **{y(row.get('maps_to_procurement'))}**"
        f" ({row.get('procurement_categories') or '—'})",
        f"- Distance/service note: {row.get('service_radius_note') or '—'}",
        "",
        "### Business details",
        f"- Phone: {row.get('phone_number') or '—'}",
        f"- Employees: {row.get('employee_count') or 'not found'} | "
        f"Sales volume: {row.get('sales_volume') or 'not found'}",
        f"- Largest contract: {row.get('largest_contract_size') or 'not found'} | "
        f"Average contract: {row.get('average_contract_size') or 'not found'}",
        f"- Bonding capacity per job: {row.get('bonding_capacity_per_job') or 'not found'}",
        "",
        "### Reputation",
        f"- Google: {row.get('google_rating') or '—'} stars "
        f"({row.get('google_review_count') or 0} reviews) | BBB: {row.get('bbb_rating') or '—'}",
        f"- Review themes: {row.get('review_themes') or 'not enough reviews to assess'}",
        "",
        f"### Category checks ({row.get('category_checklist') or 'base only'})",
        f"{row.get('category_findings') or 'no category-specific findings recorded'}",
        "",
        "### Qualifications found",
        f"- State license: {y(row.get('state_license_found'))}"
        f"{' — ' + row['state_license_detail'] if row.get('state_license_detail') else ''}",
        f"- SAM.gov registration: {y(row.get('sam_gov_found'))}",
        f"- Diversity certifications: {row.get('certifications') or 'none found'}",
        f"- Bonding/insurance evidence: {row.get('bonding_insurance') or 'none found'}",
        f"- OSHA violations found: {y(row.get('osha_violations_found'))}",
        f"- Industrial/public project evidence: {row.get('public_industrial_projects') or 'none found'}",
        "",
        "### Scores (0–100 per dimension)",
        f"| Dimension | Weight | Score |",
        f"|---|---|---|",
        f"| Industry relevance | 30% | {row.get('s_relevance')} |",
        f"| Track record | 20% | {row.get('s_track')} |",
        f"| Capacity & scale | 15% | {row.get('s_capacity')} |",
        f"| Qualifications & compliance | 15% | {row.get('s_quals')} |",
        f"| Geographic fit | 10% | {row.get('s_geo')} |",
        f"| Diversity alignment | 10% | {row.get('s_diversity')} |",
        "",
        "### Gaps to develop (pre-seeds Assessment 2)",
        f"{row.get('gap_flags') or 'none flagged'}",
        "",
        "### Red flags",
        f"{row.get('red_flags') or 'none'}",
        "",
        "### Analyst rationale",
        f"{row.get('rationale') or ''}",
        "",
        "### Sources",
    ]
    for u in (row.get("source_urls") or "").split("\n"):
        if u.strip():
            lines.append(f"- {u.strip()}")
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────
def failed_row(cid: str, name: str, reason: str, raw_text: str = "") -> dict:
    """Build a results row for a company whose screening output could not be parsed.
    Tier 'F' = failed. It still appears in the list, and its PDF explains the failure."""
    report = "\n".join([
        "# SUPPLIER SCREENING REPORT",
        f"## {name or '(name unknown)'}",
        "",
        "### What happened",
        "The AI research ran, but its response could not be read as a valid record",
        "(the JSON payload failed to parse). No score or tier could be calculated.",
        "",
        f"**Reason:** {reason}",
        "",
        "### What this does NOT mean",
        "- This is NOT a judgment about the business.",
        "- The business has NOT been excluded or rejected.",
        "- No data about this company has been lost.",
        "",
        "### What to do next",
        "1. Re-run screening for this business — most failures succeed on a retry.",
        "2. If it fails again, research this business manually, or contact them by phone.",
        "3. The raw AI response is archived in raw_results/ for troubleshooting.",
        "",
        "### Raw response (first 800 characters, for troubleshooting)",
        "```",
        (raw_text or "(not captured)")[:800],
        "```",
    ])
    return {
        "company_id": cid,
        "identity_verified": False,
        "identity_confidence": None,
        "legal_name": name,
        "tier": "F",
        "total_score": None,
        "category": "screening failed",
        "overall_confidence": None,
        "gap_flags": "json_payload_failed",
        "red_flags": None,
        "rationale": f"JSON PAYLOAD FAILED — {reason}. Needs manual review or a re-run.",
        "report_md": report,
        "raw_json": json.dumps({"error": "json_payload_failed", "reason": reason,
                                "raw_text_excerpt": (raw_text or "")[:2000]}),
    }