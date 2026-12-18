"""Predict when a newly funded project might recruit doctoral candidates.

A prediction is never shown as a vacancy. Only recruitment evidence (an advert or a statement
from the project) makes the status 'confirmed'.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

SCHEME_WINDOWS = [
    (r"msca|doctoral network|marie", (3, 12), "MSCA Doctoral Networks usually recruit their doctoral candidates during the first project year."),
    (r"\berc\b|european research council|starting grant|consolidator|advanced grant|synergy|erc-", (0, 18),
     "ERC teams are usually built during the first 18 months of the grant."),
    (r"research training group|graduiertenkolleg|\brtg\b", (-3, 6), "DFG Research Training Groups recruit their first cohort around the start date."),
    (r"\bvidi\b|\bvici\b|\bveni\b|\bnwo\b", (0, 12), "NWO personal grants usually hire within the first year."),
    (r"training grant|doctoral training|landscape|\bdla\b|\bdtp\b|\bcdt\b", (-6, 0), "Doctoral training awards recruit in the cycle before each cohort starts."),
    (r".", (0, 12), "Funded projects usually hire within their first year (general pattern)."),
]


def _parse_month(value) -> date | None:
    if not value:
        return None
    text = str(value)
    try:
        if len(text) >= 10:
            return date.fromisoformat(text[:10])
        if len(text) == 7:
            return date.fromisoformat(text + "-01")
    except ValueError:
        return None
    return None


def _add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y = d.year + m // 12
    return date(y, m % 12 + 1, 1)


def predict_recruitment(grant: dict, now: datetime) -> dict:
    current = dict(grant.get("recruitment") or {})
    today = now.date()
    if current.get("status") == "confirmed":
        current.setdefault("next_check", (today + timedelta(days=14)).isoformat())
        return current
    start = _parse_month(grant.get("start"))
    award = _parse_month(grant.get("award_date"))
    base = start or (_add_months(award, 4) if award else None) or today
    scheme = " ".join(str(grant.get(k) or "") for k in ("scheme", "funder", "call")).lower()
    for pattern, (lo, hi), basis in SCHEME_WINDOWS:
        if re.search(pattern, scheme):
            break
    window_from = _add_months(base, lo)
    window_to = _add_months(base, hi)
    status = "predicted" if window_to >= today.replace(day=1) else "window_passed"
    next_check = max(today + timedelta(days=7), min(window_from, today + timedelta(days=30)))
    return {
        "status": status,
        "evidence": current.get("evidence"),
        "window": {"from": window_from.strftime("%Y-%m"), "to": window_to.strftime("%Y-%m")},
        "basis": basis + ("" if start else " Start date not known, so the window is estimated from the award date."),
        "next_check": next_check.isoformat(),
    }


def enrich_grants(grants: list[dict], now: datetime, relevance_fn) -> list[dict]:
    out = []
    for g in grants:
        rec = dict(g)
        if "relevance" not in rec or not isinstance(rec.get("relevance"), (int, float)):
            rel = relevance_fn(rec.get("title") or "", " ".join([rec.get("summary") or "", " ".join(rec.get("topics") or [])]))
            rec["relevance"] = rel["score"]
            rec["topics"] = rec.get("topics") or sorted({h["label"] for h in rel["hits"]})
        rec["recruitment"] = predict_recruitment(rec, now)
        out.append(rec)
    out.sort(key=lambda g: (-(g.get("relevance") or 0), g.get("recruitment", {}).get("window", {}).get("from") or "9999"))
    return out
