"""Deterministic market-impact scoring.

The 0-100 score estimates the potential market consequence of an event.
It is not a probability, price forecast, or source-confidence rating.
Source attribution and independent verification remain separate fields.
"""
from dataclasses import dataclass, field
import re

LEVELS = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
LEVEL_THRESHOLDS = ((85, "CRITICAL"), (65, "HIGH"), (35, "MEDIUM"))

@dataclass
class Classification:
    level: str
    score: int
    assets: list[str]
    reason: str
    bias: str = "NEUTRAL"
    importance_breakdown: dict[str, int] = field(default_factory=dict)

    @property
    def impact(self) -> str:
        return self.level

RULES = [
    (4, ["emergency rate", "unexpected rate", "rate cut", "rate hike", "interest rate decision", "sovereign default", "debt default", "bank collapse", "bank failure", "bank run", "capital controls", "military invasion", "missile strike", "market halt", "emergency intervention", "fighter jet shot down", "military aircraft shot down", "aircraft shot down", "strait of hormuz blockade", "hormuz closure"]),
    (3, ["federal reserve", "fomc", "interest rate", "inflation", "consumer price index", "producer price index", "cpi", "pce", "nonfarm payroll", "payrolls", "unemployment rate", "ecb", "boj", "boe", "central bank", "sanction", "ceasefire", "opec", "treasury yield", "debt ceiling", "tariff", "trade war", "export ban", "import ban", "rate decision", "monetary policy", "fiscal policy"]),
    (2, ["gold", "bullion", "xauusd", "bitcoin", "btc", "ethereum", "crypto", "oil", "crude", "dollar", "dxy", "forex", "earnings", "sec", "etf", "exchange", "stablecoin", "liquidation", "whale transfer"]),
]
ASSET_TERMS = {
    # Only attach an instrument when the story explicitly identifies it.
    # Macro transmission channels are derived separately by story_analysis.py.
    "GOLD / XAUUSD": ["gold", "bullion", "xauusd", "precious metal"],
    "USD / DXY": ["dollar index", "dxy", "usd index"],
    "FOREX": ["forex", "fx market", "eurusd", "gbpusd", "usdjpy", "usdcad", "audusd", "nzdusd"],
    "CRYPTO": ["bitcoin", "btc", "ethereum", "eth", "crypto", "binance", "stablecoin", "token"],
    "OIL / ENERGY": ["oil", "crude", "opec", "brent", "wti", "natural gas"],
    "EQUITIES": ["stock", "shares", "nasdaq", "s&p", "dow", "earnings", "sec", "nvidia", "apple", "microsoft"],
}
MARKET_EVENT_PATTERNS = [
    r"\b(rate|rates|interest rate)\b.{0,45}\b(cut|hike|hold|raise|lower|unchanged|decision)\b",
    r"\b(fed|federal reserve|ecb|boj|boe|central bank|fomc)\b.{0,80}\b(rate|policy|meeting|decision|purchase|qt|qe|tightening|easing)\b",
    r"\b(cpi|pce|inflation|payrolls?|unemployment|gdp|pmi|jobless claims)\b.{0,70}\b(rises?|falls?|jumps?|drops?|slows?|accelerates?|beats?|misses?|above|below|released|data|surprise)\b",
    r"\b(tariff|sanction|embargo|export ban|import ban|trade deal|trade agreement|trade war)\b",
    r"\b(earnings|revenue|profit|guidance|forecast|dividend|buyback)\b.{0,80}\b(beats?|misses?|cuts?|raises?|falls?|rises?|record|loss|profit|forecast|guidance)\b",
    r"\b(acquire[sd]?|acquisition|merger|takeover|bankruptcy|default|debt restructuring|layoffs?|job cuts|ipo|public offering)\b",
    r"\b(etf)\b.{0,70}\b(approved?|rejected?|launch|inflow|outflow|filing)\b",
    r"\b(sec|cftc)\b.{0,80}\b(approve[sd]?|reject[sd]?|sue[sd]?|settle[sd]?|charges?|rule|regulation|investigation)\b",
    r"\b(bitcoin|btc|ethereum|eth|crypto|token)\b.{0,90}\b(etf|liquidat|inflow|outflow|hack|exploit|ban|approval|reserve|treasury|adoption|lawsuit|regulation|transfer|whale)\b",
    r"\b(whale|wallet|exchange)\b.{0,80}\b(transfer|deposit|withdraw|inflow|outflow|liquidat)\w*\b",
    r"\b(opec|oil|crude|brent|natural gas|lng)\b.{0,80}\b(cut|raise|supply|production|output|embargo|disruption|shortage|attack|halt)\b",
    r"\b(invasion|missile strike|airstrike|military strike|war declared|ceasefire|mobilization|blockade)\b",
    r"\b(election|president|prime minister|government)\b.{0,90}\b(tariff|sanction|tax|budget|stimulus|spending|trade|energy|oil|central bank|regulation|capital control)\b",
    r"\b(treasury|government bond|bond yield|sovereign debt)\b.{0,80}\b(auction|yield|issuance|default|downgrade|upgrade|selloff|sell-off)\b",
    r"\b(stock|shares|equities|market)\b.{0,70}\b(surge|rally|selloff|sell-off|crash|halt|record high|record low)\b",
]
_COMPILED_EVENT_PATTERNS = [re.compile(p, re.IGNORECASE) for p in MARKET_EVENT_PATTERNS]
_MAJOR_POLICY_ACTION = re.compile(
    r"\b(fed|federal reserve|ecb|european central bank|boj|bank of japan|boe|bank of england|central bank)\b"
    r".{0,100}\b(cut|cuts|cutting|hike|hikes|hiked|hiking|raise|raises|raised|raising|lower|lowers|lowered|lowering|increase|increases|increased|increasing|decrease|decreases|decreased|decreasing)\b"
    r".{0,40}\b(rates?|interest rates?)\b",
    re.IGNORECASE,
)
_CRYPTO_DRAWDOWN = re.compile(
    r"\b(bitcoin|btc|ethereum|eth|crypto)\b.{0,60}\b"
    r"(crash|crashes|crashed|plunge|plunges|plunged|collapse|collapses|collapsed|selloff|sell-off|slump|slumps|slumped)\b",
    re.IGNORECASE,
)
_ROUTINE = re.compile(
    r"\b(court order|civil fraud|staff advisory|staff notice|research pilot|pilot programme|"
    r"pilot program|technical paper|research paper|administrative order|routine filing)\b",
    re.IGNORECASE,
)
_EMERGENCY = re.compile(
    r"\b(sovereign default|debt default|bank collapse|bank failure|bank run|capital controls|"
    r"military invasion|missile strike|market halt|emergency intervention|emergency rate|fighter jet shot down|military aircraft shot down|aircraft shot down|strait of hormuz blockade|hormuz closure|air defenses?\b.{0,60}\b(shoots? down|shot down|downed)|air defences?\b.{0,60}\b(shoots? down|shot down|downed)|"
    r"unexpected rate|emergency cut|emergency hike)\b", re.IGNORECASE,
)
_POLICY = re.compile(
    r"\b(rate decision|rate cut|rate hike|fomc|central bank|monetary policy|cpi|pce|"
    r"nonfarm payroll|payrolls|unemployment|inflation|gdp|tariff|sanction|ceasefire|"
    r"export ban|import ban|opec|debt ceiling)\b", re.IGNORECASE,
)
_CORPORATE = re.compile(
    r"\b(earnings|revenue|profit|guidance|merger|acquisition|bankruptcy|default|"
    r"layoffs?|job cuts|ipo|buyback|dividend|etf approval|hack|exploit|liquidation)\b",
    re.IGNORECASE,
)

def _contains(text: str, term: str) -> bool:
    pattern = r"(?<![a-z0-9])" + r"\s+".join(map(re.escape, term.lower().split())) + r"(?![a-z0-9])"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None

def is_market_relevant(title: str, summary: str = "") -> bool:
    text = f"{title or ''} {summary or ''}"
    return (_MAJOR_POLICY_ACTION.search(text) is not None or _CRYPTO_DRAWDOWN.search(text) is not None
            or any(pattern.search(text) for pattern in _COMPILED_EVENT_PATTERNS))

def _score_event(text: str, assets: list[str], matched_event: bool, routine: bool) -> tuple[int, dict[str, int]]:
    """Return transparent weighted components; no source reputation is guessed here."""
    if routine:
        return 8, {"event": 2, "severity": 1, "asset_relevance": 2, "scope": 1, "specificity": 2}
    if _EMERGENCY.search(text):
        event, severity = 30, 25
    elif _POLICY.search(text) or _MAJOR_POLICY_ACTION.search(text):
        event, severity = 27, 21
    elif _CORPORATE.search(text) or matched_event or _CRYPTO_DRAWDOWN.search(text):
        event, severity = 22, 16
    else:
        event, severity = 5, 4

    asset_relevance = 20 if len(assets) >= 2 else 16 if assets and assets[0] != "GENERAL MARKETS" else 5
    if re.search(r"\b(global|worldwide|across markets|systemic|sovereign|international|cross-border|emergency)\b", text, re.I):
        scope = 15
    elif re.search(r"\b(us|u\.s\.|united states|china|europe|euro area|japan|uk|britain|india|opec|federal reserve|fed|ecb|boj|boe)\b", text, re.I):
        scope = 12
    elif re.search(r"\b(company|firm|issuer|exchange|bank|corporate)\b", text, re.I):
        scope = 8
    else:
        scope = 5
    specificity = 10 if matched_event or _EMERGENCY.search(text) else 6 if _CORPORATE.search(text) or _POLICY.search(text) else 2
    parts = {"event": event, "severity": severity, "asset_relevance": asset_relevance, "scope": scope, "specificity": specificity}
    return max(0, min(100, sum(parts.values()))), parts

def apply_event_evolution_score(item: dict) -> dict:
    """Re-score a story when linked reporting materially changes its status."""
    title = str(item.get("title") or "")
    summary = str(item.get("summary") or "")
    result = classify(title, summary)
    related = item.get("related_coverage") or []
    correction = any(
        re.search(r"\b(withdraws?|retracts?|corrects?|correction|walks back|friendly fire|denies?|disputes?)\b",
                  str(row.get("title") or ""), re.I)
        for row in related if isinstance(row, dict)
    )
    adjustment = 15 if correction else 0
    score = max(0, result.score - adjustment)
    level = next((name for threshold, name in LEVEL_THRESHOLDS if score >= threshold), "LOW")
    breakdown = dict(result.importance_breakdown)
    breakdown["event_evolution_adjustment"] = -adjustment
    return {
        "score": score, "level": level, "assets": result.assets,
        "reason": result.reason, "bias": result.bias,
        "importance_breakdown": breakdown, "scoring_model": "weighted_v2",
    }


def classify(title: str, summary: str = "") -> Classification:
    text = f"{title or ''} {summary or ''}".strip()
    lower = text.lower()
    routine = bool(_ROUTINE.search(lower))
    matched = []
    legacy_rank = 1
    for points, terms in RULES:
        found = [term for term in terms if _contains(lower, term)]
        if found:
            legacy_rank = max(legacy_rank, points)
            matched.extend(found[:3])

    assets = [asset for asset, terms in ASSET_TERMS.items()
              if any(_contains(lower, term) for term in terms)]
    if re.search(r"\b(fed|federal reserve|fomc)\b", lower) and re.search(r"\b(cut|cuts|cutting|hike|hikes|hiked|hiking|raise|raises|raised|raising|lower|lowers|lowered|lowering|increase|increases|increased|increasing|decrease|decreases|decreased|decreasing)\b.{0,30}\b(rates?|interest rates?)\b", lower):
        if "USD / DXY" not in assets:
            assets.append("USD / DXY")
    if re.search(r"\b(boj|bank of japan|japan|japanese)\b", lower) and re.search(r"\b(rate|rates|interest|monetary policy|central bank)\b", lower):
        if "FOREX" not in assets:
            assets.append("FOREX")
    us_macro = bool(re.search(r"\b(us|u\.s\.|united states|federal reserve|fed|fomc)\b", lower) and
                    re.search(r"\b(cpi|inflation|pce|payrolls?|interest rate|monetary policy)\b", lower))
    if us_macro and "USD / DXY" not in assets:
        assets.append("USD / DXY")
    if not assets:
        assets = ["GENERAL MARKETS"]
    matched_event = is_market_relevant(title, summary)
    score, components = _score_event(lower, assets, matched_event, routine)
    # Conditional language is less informative than a confirmed policy action.
    conditional = bool(re.search(r"\b(may|might|could)\s+(?:still\s+|further\s+)?(raise|cut|hike|lower|increase|decrease|hold|announce|introduce|impose|intervene|tighten|ease|be|face|consider|signal|move|fall|rise|surge|drop)\b|\b(possible|potential|potentially|considering|weighing|plans? to|expects? to)\b", lower))
    uncertainty_adjustment = 12 if conditional and not routine else 0
    reported_claim = bool(re.search(r"\b(reportedly|allegedly|claims?|preliminary|officials believe|unconfirmed)\b", lower))
    reporting_adjustment = 10 if reported_claim and not routine else 0
    score = max(0, score - uncertainty_adjustment - reporting_adjustment)
    components["uncertainty_adjustment"] = -uncertainty_adjustment
    components["reporting_uncertainty_adjustment"] = -reporting_adjustment
    if routine:
        matched = ["routine regulatory notice"]
    if not matched and _MAJOR_POLICY_ACTION.search(text):
        matched = ["major central-bank policy action"]
    elif not matched and _CRYPTO_DRAWDOWN.search(text):
        matched = ["major crypto drawdown"]
    elif not matched and _EMERGENCY.search(text):
        matched = ["emergency market event"]
    level = next((name for threshold, name in LEVEL_THRESHOLDS if score >= threshold), "LOW")
    # A generic classification is not evidence of a high-impact market event.
    # Keep it visible in the terminal, but cap both its score and displayed tier.
    if not matched and score >= 65:
        score = 64
        components["generic_headline_cap"] = 64
        level = "MEDIUM"

    crypto = min(100, score) if "CRYPTO" in assets else 0
    tech = min(100, score - 8) if re.search(r"\b(ai|artificial intelligence|semiconductor|chip|nvidia|apple|microsoft|technology)\b", lower) else 0
    business = min(100, score) if ("EQUITIES" in assets or _CORPORATE.search(lower)) else 0
    breakdown = {"crypto": max(0, crypto), "tech": max(0, tech), "business": max(0, business), **components}

    reason = ", ".join(dict.fromkeys(matched)) if matched else "General market headline"
    positive = ("beats", "beat", "surges", "rallies", "record profit", "rate cut", "approval", "inflows", "ceasefire")
    negative = ("misses", "missed", "falls", "drops", "crashes", "default", "bankruptcy", "outflows", "rate hike", "sanction", "invasion")
    up = any(_contains(lower, term) for term in positive)
    down = any(_contains(lower, term) for term in negative)
    bias = "MIXED" if up and down else "BULLISH" if up else "BEARISH" if down else "NEUTRAL"
    return Classification(level=level, score=score, assets=assets, reason=reason,
                          bias=bias, importance_breakdown=breakdown)
