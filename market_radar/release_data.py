"""Structured values extracted from official economic release headlines.

This parser only extracts values explicitly present in the publisher's title or
summary. Missing fields stay null; it never estimates consensus or fills gaps.
"""
import re

_PAYROLL = re.compile(
    r"(?:payroll employment|nonfarm payroll employment|total nonfarm payroll employment)"
    r"\s+(?P<verb>rose|increased|grew|fell|declined|decreased|edged up|edged down|rises?|drops?)"
    r"\s+by\s+(?P<value>[+-]?[\d,]+)\s+in\s+(?P<month>[A-Za-z]+)",
    re.IGNORECASE,
)
_UNEMPLOYMENT = re.compile(
    r"unemployment rate\s+(?:changed little at|held at|remained at|was|stood at|increased to|rose to|declined to|fell to|edged down to|edged up to)\s*(?P<value>\d+(?:\.\d+)?)\s*(?:percent|%)",
    re.IGNORECASE,
)
_AHE = re.compile(
    r"average hourly earnings.{0,180}?(?:to\s+)?\$(?P<value>\d+(?:\.\d{1,2})?)",
    re.IGNORECASE,
)
_REVISION = re.compile(
    r"(?:change|payroll employment)\s+for\s+(?P<month>[A-Za-z]+)\s+was revised\s+"
    r"(?P<direction>up|down)\s+by\s+(?P<amount>[\d,]+),\s+from\s+"
    r"(?P<old>[+-]?[\d,]+)\s+to\s+(?P<new>[+-]?[\d,]+)",
    re.IGNORECASE,
)


def parse_employment_situation(title: str, summary: str = "") -> dict | None:
    """Extract NFP, unemployment, earnings and revisions when stated verbatim."""
    text = " ".join(part for part in (title or "", summary or "") if part)
    payroll = _PAYROLL.search(text)
    unemployment = _UNEMPLOYMENT.search(text)
    earnings = _AHE.search(text)
    revisions = []
    for match in _REVISION.finditer(text):
        revisions.append({
            "reference_month": match.group("month"),
            "direction": match.group("direction").lower(),
            "revision": int(match.group("amount").replace(",", "")),
            "previous": int(match.group("old").replace(",", "")),
            "revised": int(match.group("new").replace(",", "")),
        })

    if not any((payroll, unemployment, earnings, revisions)):
        return None

    payroll_change = None
    reference_month = None
    if payroll:
        payroll_change = int(payroll.group("value").replace(",", ""))
        if payroll.group("verb").lower() in {"fell", "declined", "decreased", "edged down", "drops", "drop"}:
            payroll_change = -abs(payroll_change)
        else:
            payroll_change = abs(payroll_change)
        reference_month = payroll.group("month")

    return {
        "source": "U.S. Bureau of Labor Statistics",
        "source_url": "https://www.bls.gov/news.release/empsit.htm",
        "status": "actuals_from_official_release",
        "reference_month": reference_month,
        "nonfarm_payroll_change": payroll_change,
        "unemployment_rate_percent": float(unemployment.group("value")) if unemployment else None,
        "average_hourly_earnings_usd": float(earnings.group("value")) if earnings else None,
        "revisions": revisions,
        "forecast": None,
        "forecast_status": "not_available_from_official_release",
    }
