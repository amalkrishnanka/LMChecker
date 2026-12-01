from django import template

register = template.Library()

STATUS_ICONS = {
    "pass": "bi-check-lg", "fail": "bi-x-lg", "review": "bi-exclamation-lg", "na": "bi-dash-lg",
    "compliant": "bi-patch-check-fill", "non_compliant": "bi-x-octagon-fill",
    "needs_review": "bi-exclamation-triangle-fill", "draft": "bi-hourglass-split",
}


@register.filter
def icon(status):
    return STATUS_ICONS.get(status, "bi-circle")


@register.filter
def tone(score):
    """Colour tone name for a 0-100 score."""
    try:
        score = float(score)
    except (TypeError, ValueError):
        return "warn"
    return "ok" if score >= 80 else "warn" if score >= 50 else "bad"


@register.filter
def initials(user):
    name = (user.get_full_name() or user.get_username() or "?").split()
    return "".join(p[0] for p in name[:2]).upper()
