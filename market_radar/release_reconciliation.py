"""Compare overlapping numeric macro actuals without silently choosing a winner."""
from math import isfinite


def _period(metrics):
    value = metrics.get("reference_month") or metrics.get("data_period") or metrics.get("period")
    if not value:
        return None
    text = str(value).strip()
    if len(text) == 7 and text[4] == "-":
        return text
    try:
        from datetime import datetime
        return datetime.strptime(text, "%B %Y").strftime("%Y-%m")
    except ValueError:
        return text.casefold()


def _numeric_fields(metrics):
    fields = {}
    names = ("nonfarm_payroll_change", "unemployment_rate_percent", "average_hourly_earnings_usd")
    for name in names:
        value = metrics.get(name)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(float(value)):
            fields[name] = float(value)
    actual = metrics.get("actual")
    if isinstance(actual, dict):
        for name, value in actual.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(float(value)):
                fields[f"actual.{name}"] = float(value)
    return fields


def compare_release_metrics(existing, incoming):
    """Return source-attributed disagreements for the same indicator/period."""
    if not isinstance(existing, dict) or not isinstance(incoming, dict):
        return []
    if str(existing.get("indicator") or "").upper() != str(incoming.get("indicator") or "").upper():
        return []
    period = _period(existing)
    if not period or period != _period(incoming):
        return []
    left, right = _numeric_fields(existing), _numeric_fields(incoming)
    conflicts = []
    tolerances = {
        "nonfarm_payroll_change": 1.0,
        "unemployment_rate_percent": 0.05,
        "average_hourly_earnings_usd": 0.01,
    }
    for field in sorted(set(left) & set(right)):
        tolerance = tolerances.get(field, 0.01)
        if abs(left[field] - right[field]) > tolerance:
            conflicts.append({
                "field": field,
                "existing_value": left[field],
                "incoming_value": right[field],
                "difference": round(abs(left[field] - right[field]), 6),
                "tolerance": tolerance,
                "existing_source": existing.get("source") or "Unknown source",
                "incoming_source": incoming.get("source") or "Unknown source",
                "indicator": str(incoming.get("indicator") or "").upper(),
                "period": period,
            })
    return conflicts
