"""The weekly digest email body: one short, counts-only message for a commander. Pure text assembly, no Django, so it can be tested alone.

Every figure is a count. No names, service numbers, plates or serial numbers ever go into it; the caller decides which sections a
given set of recipients may see and passes only those. A section with nothing to report is left out, and when nothing at all needs
attention the email says so in one line rather than going empty.
"""

DUE_TITLES = {
    "id_cards": "ID cards expiring within 30 days",
    "vehicle_service": "Vehicles with a service date within 14 days",
    "fitness_reviews": "Medical fitness reviews due",
    "leave_ending": "Leave ending soon",
    "training_open": "Training courses ending soon",
    "role_ends": "System roles ending soon",
}


def strength_lines(totals):
    t = totals
    return ["STRENGTH", f"  Serving ........ {t['serving']}", f"  On file ........ {t['on_file']}",
            f"  Active ......... {t['active']}   On leave ... {t['on_leave']}   Suspended ... {t['suspended']}   Jailed ... {t['jailed']}",
            "", "MOVEMENT IN THE PERIOD", f"  Joined ......... {t['joined']}", f"  Left ........... {t['left']}",
            f"  Promoted ....... {t['promoted']}", ""]


def due_lines(groups):
    shown = [g for g in groups if g.get("count")]
    if not shown:
        return []
    return ["COMING DUE"] + [f"  {DUE_TITLES.get(g['kind'], g['kind'])}: {g['count']}" for g in shown] + [""]


def service_lines(summary):
    """summary: the service-due summary ({overdue, due_soon, unknown, in_workshop, long_in_workshop, vehicles})."""
    rows = [("Overdue for service", summary.get("overdue", 0)), ("Due soon", summary.get("due_soon", 0)),
            ("No service on record", summary.get("unknown", 0)), ("Open in the workshop over 30 days", summary.get("long_in_workshop", 0))]
    rows = [r for r in rows if r[1]]
    if not rows:
        return []
    return ["VEHICLE SERVICE"] + [f"  {label}: {n}" for label, n in rows] + [""]


def quality_lines(summary):
    """summary: the record-quality summary ({people, with_issues, complete_pct, high})."""
    if not summary.get("with_issues"):
        return []
    out = ["RECORD QUALITY", f"  People whose record needs attention: {summary['with_issues']} of {summary['people']} ({summary['complete_pct']}% complete)"]
    if summary.get("high"):
        out.append(f"  Left the service but still able to sign in: {summary['high']}")
    return out + [""]


def driver_lines(summary):
    """summary: the driver-authorisation summary ({flagged, expiring}). Vehicles whose driver has no valid authorisation for the category."""
    rows = [("Vehicles whose driver has no valid licence for the category", summary.get("flagged", 0)),
            ("Driver licences expiring soon", summary.get("expiring", 0))]
    rows = [r for r in rows if r[1]]
    return (["DRIVER LICENCES"] + [f"  {label}: {n}" for label, n in rows] + [""]) if rows else []


def service_end_lines(summary):
    """summary: the service-end summary ({overdue, soon, items_open}). People nearing the end of service and handover items still open."""
    rows = [("Service ends overdue", summary.get("overdue", 0)), ("Service ends due soon", summary.get("soon", 0)),
            ("Handover items still open", summary.get("items_open", 0))]
    rows = [r for r in rows if r[1]]
    return (["SERVICE END" ] + [f"  {label}: {n}" for label, n in rows] + [""]) if rows else []


def qualification_lines(summary):
    """summary: the qualification-currency summary ({expired, revoked, missing, expiring}). Counts of person-qualification pairs."""
    rows = [("Qualifications lapsed or revoked", summary.get("expired", 0) + summary.get("revoked", 0)),
            ("Required qualifications with no record", summary.get("missing", 0)), ("Qualifications expiring soon", summary.get("expiring", 0))]
    rows = [r for r in rows if r[1]]
    return (["QUALIFICATIONS"] + [f"  {label}: {n}" for label, n in rows] + [""]) if rows else []


def compose(name, area, period, prepared, sections, link="", attention=None):
    """sections: lists of lines already built by the functions above (empty lists are skipped).
    The first part of the email is the headline: how many things need attention, or that nothing does."""
    head = [name, f"Area: {area}", f"Period: {period}   Prepared: {prepared}", ""]
    if attention is not None:
        head += [("Nothing needs attention this week." if attention == 0 else f"{attention} item(s) need attention this week."), ""]
    body = [line for sec in sections for line in sec]
    foot = ["Counts only. No names, service numbers or plates are included in this email.",
            f"Open Army HQ: {link}" if link else "", "", "You receive this because an Army HQ administrator added you to this schedule."]
    return "\n".join(head + body + foot).strip() + "\n"


def attention_count(due_groups, service_summary, quality_summary, driver_summary=None, service_end_summary=None, qualification_summary=None):
    """A single headline number: overdue and due-soon dated items, overdue vehicles, people with flagged records, vehicles with an
    unlicensed driver, and service ends that are overdue or due soon."""
    d, e, qs = driver_summary or {}, service_end_summary or {}, qualification_summary or {}
    return (sum(g.get("count", 0) for g in due_groups) + service_summary.get("overdue", 0) + service_summary.get("due_soon", 0)
            + quality_summary.get("with_issues", 0) + d.get("flagged", 0) + e.get("overdue", 0) + e.get("soon", 0)
            + qs.get("expired", 0) + qs.get("revoked", 0) + qs.get("missing", 0) + qs.get("expiring", 0))
