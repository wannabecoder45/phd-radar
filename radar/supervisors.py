"""Supervisor records: public, professional information only, plus a transparent topic fit."""
from __future__ import annotations

from .extract import relevance

PRIVATE_FIELDS = ("last_contacted", "response_status", "follow_up", "notes", "contact_log")


def compatibility(sup: dict, topics: dict) -> dict:
    """Topic fit between a researcher's public work and the configured interests (0-100)."""
    titles = " ".join(w.get("title") or "" for w in sup.get("recent_publications") or [])
    interests = " ".join(sup.get("interests") or [])
    rel = relevance(interests, f"{titles} {sup.get('group') or ''}", topics)
    score = round(min(100, rel["score"] / 30 * 100))
    reasons = [f"{h['label']} ({'interests' if h['where'] == 'title' else 'publications'})" for h in rel["hits"][:6]]
    diss = [h["label"] for h in rel["hits"] if h["tier"] == "dissertation"]
    tier1 = [h["label"] for h in rel["hits"] if h["tier"] == "tier1"]
    topics_out = []
    latest = (sup.get("recent_publications") or [{}])[0].get("title")
    if latest:
        topics_out.append(f"Their recent work: \"{latest}\"")
    if tier1:
        topics_out.append("Shared ground: " + ", ".join(tier1[:3]))
    if diss:
        topics_out.append("Link to your project: " + ", ".join(diss[:2]))
    else:
        topics_out.append("Ask how access to and pricing of AI tools could fit their research agenda")
    return {"score": score, "reasons": reasons, "discussion_topics": topics_out}


def prepare(supervisors: list[dict], topics: dict, grants: list[dict]) -> list[dict]:
    grants_by_pi: dict[str, list[str]] = {}
    for g in grants:
        if g.get("pi"):
            grants_by_pi.setdefault(g["pi"].lower(), []).append(g["id"])
    out = []
    for sup in supervisors:
        rec = {k: v for k, v in sup.items() if k not in PRIVATE_FIELDS}
        linked = set(rec.get("grants") or []) | set(grants_by_pi.get((rec.get("name") or "").lower(), []))
        rec["grants"] = sorted(linked)
        rec["compatibility"] = compatibility(rec, topics)
        out.append(rec)
    out.sort(key=lambda s: (-(s["compatibility"]["score"]), s.get("name") or ""))
    return out
