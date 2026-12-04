"""The commander's morning page: how many things need attention, from the section summaries. Pure (no Django), so it can be tested alone.
A section the caller may not see is None and adds nothing; a quiet unit is reported as quiet, never as an empty page."""


def attention(sections):
    """sections: the dict the page returns (each value a summary dict, a list of groups, or None). Counts items that need a person's eyes:
    dated items due or overdue, vehicles overdue or due for service, vehicles with an unlicensed driver, open incident reports, lapsed, revoked or missing
    qualifications, service ends overdue or soon, records flagged, recall replies still missing and people not recorded today."""
    n = 0
    due = sections.get("due")
    if due:
        n += sum(g.get("count", 0) for g in due)
    v = sections.get("vehicles") or {}
    n += (v.get("service") or {}).get("overdue", 0) + (v.get("service") or {}).get("due_soon", 0) + (v.get("drivers") or {}).get("flagged", 0)
    n += (v.get("incidents") or {}).get("open", 0)
    p = sections.get("people") or {}
    q = p.get("qualifications") or {}
    n += q.get("expired", 0) + q.get("revoked", 0) + q.get("missing", 0)
    e = p.get("service_end") or {}
    n += e.get("overdue", 0) + e.get("soon", 0)
    n += (p.get("record_quality") or {}).get("with_issues", 0)
    n += sum(r.get("unaccounted", 0) for r in (sections.get("recalls") or []))
    n += (sections.get("attendance") or {}).get("not_recorded", 0)
    return n
