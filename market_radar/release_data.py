"""Structured values extracted from official economic release headlines.

This parser only extracts values explicitly present in the publisher's title or
summary. Missing fields stay null; it never estimates consensus or fills gaps.
"""
import re

_PAYROLL_PAREN = re.compile(
    r"(?:payroll employment|nonfarm payroll employment)\s*"
    r"(?:was\s+(?:essentially\s+)?unchanged\s+in\s+(?P<month>[A-Za-z]+)\s*)?"
    r"\(\s*(?P<value>[+-]?[\d,]+)\s*\)",
    re.IGNORECASE,
)
_JOBLESS_RATE = re.compile(r"(?:jobless|unemployment)\s+rate\s*\(\s*(?P<value>\d+(?:\.\d+)?)\s*%\s*\)", re.IGNORECASE)

_PAYROLL = re.compile(
    r"(?:payroll employment|nonfarm payroll employment|total nonfarm payroll employment)"
    r"\s+(?P<verb>rose|increased|grew|fell|declined|decreased|edged up|edged down|rises?|drops?)"
    r"\s+by\s+(?P<value>[+-]?[\d,]+)\s+in\s+(?P<month>[A-Za-z]+)",
    re.IGNORECASE,
)
_UNEMPLOYMENT = re.compile(
    r"unemployment rate\s+(?:changes little at|changed little at|holds? at|remained at|was|stood at|increased to|rose to|declined to|fell to|edged down to|edged up to)\s*(?P<value>\d+(?:\.\d+)?)\s*(?:percent|%)",
    re.IGNORECASE,
)
_AHE = re.compile(
    r"average hourly earnings.{0,180}?(?:to\s+)?\$(?P<value>\d+(?:\.\d{1,2})?)",
    re.IGNORECASE,
)
_REVISION = re.compile(
    r"(?:change(?:\s+in\s+(?:total\s+)?nonfarm\s+payroll employment)?|payroll employment)"
    r"\s+for\s+(?P<month>[A-Za-z]+)\s+was revised\s+"
    r"(?P<direction>up|down)\s+by\s+(?P<amount>[\d,]+),\s+from\s+"
    r"(?P<old>[+-]?[\d,]+)\s+to\s+(?P<new>[+-]?[\d,]+)",
    re.IGNORECASE,
)


def parse_employment_situation(title: str, summary: str = "") -> dict | None:
    """Extract NFP, unemployment, earnings and revisions when stated verbatim."""
    text = " ".join(part for part in (title or "", summary or "") if part)
    payroll = _PAYROLL.search(text) or _PAYROLL_PAREN.search(text)
    unemployment = _UNEMPLOYMENT.search(text) or _JOBLESS_RATE.search(text)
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
        if (payroll.groupdict().get("verb") or "").lower() in {"fell", "declined", "decreased", "edged down", "drops", "drop"} or payroll.group("value").strip().startswith("-"):
            payroll_change = -abs(payroll_change)
        else:
            payroll_change = abs(payroll_change)
        reference_month = payroll.groupdict().get("month")

    return {
        "indicator": "NFP",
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


_CPI_MONTHLY = re.compile(
    r"(?:CPI-U|consumer price index|consumer prices|all items index)"
    r"[^.]{0,180}?(?:increased|rose|advanced|went up|declined|fell|decreased)"
    r"\s+(?P<value>[+-]?\d+(?:\.\d+)?)\s*percent",
    re.IGNORECASE,
)
_PPI_MONTHLY = re.compile(
    r"(?:PPI for final demand|producer price index|prices for final demand|producer prices)"
    r"[^.]{0,180}?(?:increased|rose|advanced|went up|declined|fell|decreased)"
    r"\s+(?P<value>[+-]?\d+(?:\.\d+)?)\s*percent",
    re.IGNORECASE,
)
_PREVIOUS_MONTHLY = re.compile(
    r"after (?:rising|increasing|advancing|falling|declining|decreasing) "
    r"(?P<value>[+-]?\d+(?:\.\d+)?)\s*percent in "
    r"(?P<month>[A-Za-z]+)",
    re.IGNORECASE,
)
_JOLTS_OPENINGS = re.compile(r"job openings (?:were (?:little changed at|up to|down to)|increased to|rose to|decreased to|fell to)\s*(?P<value>[\d.]+)\s*million", re.IGNORECASE)
_JOLTS_HIRES = re.compile(r"hires (?:were (?:little changed at|up to|down to)|increased to|rose to|decreased to|fell to)\s*(?P<value>[\d.]+)\s*million", re.IGNORECASE)
_JOLTS_SEPARATIONS = re.compile(r"separations (?:were (?:little changed at|up to|down to)|increased to|rose to|decreased to|fell to)\s*(?P<value>[\d.]+)\s*million", re.IGNORECASE)


_YEARLY = re.compile(
    r"(?:over the last 12 months|over the year|12 months ending [A-Za-z]+)"
    r"[^.]{0,140}?(?:increased|rose|advanced|declined|fell|decreased)"
    r"\s+(?P<value>[+-]?\d+(?:\.\d+)?)\s*percent"
    r"|(?:increased|rose|advanced|declined|fell|decreased)\s+(?P<value2>[+-]?\d+(?:\.\d+)?)\s*percent[^.]{0,80}(?:over the year|in the 12 months)",
    re.IGNORECASE,
)


def _signed_percent(match):
    if not match:
        return None
    value = float(match.group("value") or match.group("value2"))
    sentence = match.group(0).lower()
    if any(word in sentence for word in ("declined", "fell", "decreased")):
        return -abs(value)
    return abs(value)


def parse_bls_release_metrics(title: str, summary: str = "") -> dict | None:
    """Extract explicitly stated BLS actuals for payrolls, CPI and PPI.

    Forecasts are deliberately not inferred: BLS releases do not publish market
    consensus. Missing values remain null.
    """
    employment = parse_employment_situation(title, summary)
    if employment:
        return employment

    text = " ".join(part for part in (title or "", summary or "") if part)
    lowered = text.lower()
    if "job openings and labor turnover" in lowered or "jolts" in lowered:
        openings, hires, separations = _JOLTS_OPENINGS.search(text), _JOLTS_HIRES.search(text), _JOLTS_SEPARATIONS.search(text)
        if not any((openings, hires, separations)):
            return None
        return {
            "indicator": "JOLTS",
            "source": "U.S. Bureau of Labor Statistics",
            "source_url": "https://www.bls.gov/news.release/jolts.htm",
            "status": "actuals_from_official_release",
            "actual": {
                "job_openings_millions": float(openings.group("value")) if openings else None,
                "hires_millions": float(hires.group("value")) if hires else None,
                "separations_millions": float(separations.group("value")) if separations else None,
            },
            "forecast": None,
            "previous": None,
            "forecast_status": "not_available_from_official_release",
        }
    indicator = None
    monthly_pattern = None
    if any(term in lowered for term in ("consumer price index", "cpi-u", "consumer prices")):
        indicator, monthly_pattern = "CPI", _CPI_MONTHLY
    elif any(term in lowered for term in ("producer price index", "ppi for final demand", "producer prices")):
        indicator, monthly_pattern = "PPI", _PPI_MONTHLY
    if not indicator:
        return None

    monthly = monthly_pattern.search(text)
    yearly = _YEARLY.search(text)
    previous = _PREVIOUS_MONTHLY.search(text)
    if not monthly and not yearly and not previous:
        return None
    return {
        "indicator": indicator,
        "source": "U.S. Bureau of Labor Statistics",
        "source_url": "https://www.bls.gov/bls/news-release/",
        "status": "actuals_from_official_release",
        "actual": {
            "month_over_month_percent": _signed_percent(monthly),
            "year_over_year_percent": _signed_percent(yearly),
        },
        "forecast": None,
        "previous": {"month_over_month_percent": _signed_percent(previous), "reference_month": previous.group("month")} if previous else None,
        "forecast_status": "not_available_from_official_release",
    }
