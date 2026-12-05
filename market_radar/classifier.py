"""Deterministic market-event classification.

Account prominence is not a relevance signal. X ingestion uses is_market_relevant()
to keep personal chatter out of the live terminal.
"""
from dataclasses import dataclass
import re

LEVELS = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}

@dataclass
class Classification:
    level: str
    score: int
    assets: list[str]
    reason: str
    bias: str = "NEUTRAL"

    @property
    def impact(self) -> str:
        return self.level

# Terms are matched as words/phrases, never arbitrary substrings ("sec" in
# "securities"/"second", for example).
RULES = [
    (4, ["emergency rate", "unexpected rate", "rate cut", "rate hike", "interest rate decision", "sovereign default", "debt default", "bank collapse", "bank failure", "bank run", "capital controls", "military invasion", "missile strike", "market halt", "emergency intervention"]),
    (3, ["federal reserve", "fomc", "interest rate", "inflation", "consumer price index", "producer price index", "cpi", "pce", "nonfarm payroll", "payrolls", "unemployment rate", "ecb", "boj", "boe", "central bank", "sanction", "ceasefire", "opec", "treasury yield", "debt ceiling", "tariff", "trade war", "export ban", "import ban", "rate decision", "monetary policy", "fiscal policy"]),
    (2, ["gold", "bullion", "xauusd", "bitcoin", "btc", "ethereum", "crypto", "oil", "crude", "dollar", "dxy", "forex", "earnings", "sec", "etf", "exchange", "stablecoin", "liquidation", "whale transfer"]),
]

ASSET_TERMS = {
    "GOLD / XAUUSD": ["gold", "bullion", "xauusd", "precious metal", "inflation", "cpi", "pce", "federal reserve", "fed", "interest rate", "fomc", "treasury yield"],
    "USD / DXY": ["dollar", "dxy", "federal reserve", "fed", "cpi", "pce", "payroll", "treasury yield"],
    "FOREX": ["forex", "fx", "eurusd", "gbpusd", "usdjpy", "ecb", "boj", "boe"],
    "CRYPTO": ["bitcoin", "btc", "ethereum", "eth", "crypto", "binance", "stablecoin", "token"],
    "OIL / ENERGY": ["oil", "crude", "opec", "brent", "wti", "natural gas"],
    "EQUITIES": ["stock", "shares", "nasdaq", "s&p", "dow", "earnings", "sec", "nvidia", "apple", "microsoft"],
}

def _contains(text: str, term: str) -> bool:
    pattern = r"(?<![a-z0-9])" + r"\s+".join(map(re.escape, term.lower().split())) + r"(?![a-z0-9])"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None

# A post needs an actual event, decision, data release, flow, or financial
# consequence. Being written by a prominent account is deliberately ignored.
MARKET_EVENT_PATTERNS = [
    r"\b(rate|rates|interest rate)\b.{0,45}\b(cut|hike|hold|raise|lower|unchanged|decision)\b",
    r"\b(fed|federal reserve|ecb|boj|boe|central bank|fomc)\b.{0,80}\b(rate|policy|meeting|decision|purchase|qt|qe|tightening|easing)\b",
    r"\b(cpi|pce|inflation|payrolls?|unemployment|gdp|pmi|jobless claims)\b.{0,70}\b(rises?|falls?|jumps?|drops?|slows?|accelerates?|beats?|misses?|above|below|released|data|surprise)\b",
    r"\b(tariff|sanction|embargo|export ban|import ban|trade deal|trade agreement|trade war)\b",
    r"\b(earnings|revenue|profit|guidance|forecast|dividend|buyback)\b.{0,80}\b(beats?|misses?|cuts?|raises?|falls?|rises?|record|loss|profit|forecast|guidance)\b",
    r"\b(acquire[sd]?|acquisition|merger|takeover|bankruptcy|default|debt restructuring|layoffs?|job cuts|ipo|public offering)\b",
    r"\b(etf)\b.{0,70}\b(approved?|rejected?|launch|inflow|outflow|filing)\b",
    r"\b(SEC|CFTC)\b.{0,80}\b(approve[sd]?|reject[sd]?|sue[sd]?|settle[sd]?|charges?|rule|regulation|investigation)\b",
    r"\b(bitcoin|btc|ethereum|eth|crypto|token)\b.{0,90}\b(etf|liquidat|inflow|outflow|hack|exploit|ban|approval|reserve|treasury|adoption|lawsuit|regulation|transfer|whale)\b",
    r"\b(whale|wallet|exchange)\b.{0,80}\b(transfer|deposit|withdraw|inflow|outflow|liquidat)\w*\b",
    r"\b(opec|oil|crude|brent|natural gas|lng)\b.{0,80}\b(cut|raise|supply|production|output|embargo|disruption|shortage|attack|halt)\b",
    r"\b(invasion|missile strike|airstrike|military strike|war declared|ceasefire|mobilization|blockade)\b",
    r"\b(election|president|prime minister|government)\b.{0,90}\b(tariff|sanction|tax|budget|stimulus|spending|trade|energy|oil|central bank|regulation|capital control)\b",
    r"\b(treasury|government bond|bond yield|sovereign debt)\b.{0,80}\b(auction|yield|issuance|default|downgrade|upgrade|selloff|sell-off)\b",
    r"\b(stock|shares|equities|market)\b.{0,70}\b(surge|rally|selloff|sell-off|crash|halt|record high|record low)\b",
]
_COMPILED_EVENT_PATTERNS = [re.compile(p, re.IGNORECASE) for p in MARKET_EVENT_PATTERNS]

def is_market_relevant(title: str, summary: str = "") -> bool:
    text = f"{title or ''} {summary or ''}"
    return any(pattern.search(text) for pattern in _COMPILED_EVENT_PATTERNS)

def classify(title: str, summary: str = "") -> Classification:
    text = f"{title or ''} {summary or ''}".lower()
    # Routine regulator housekeeping is not a market-moving event. Explicitly
    # suppress generic enforcement/court/advisory/research notices before the
    # broad regulator keywords below can inflate them.
    routine_regulatory = re.search(
        r"\b(court order|civil fraud|staff advisory|staff notice|research pilot|pilot programme|"
        r"pilot program|technical paper|research paper|administrative order|routine filing)\b",
        text,
    )
    score = 1
    matched = []
    for points, terms in RULES:
        found = [term for term in terms if _contains(text, term)]
        if found:
            score = max(score, points)
            matched.extend(found[:3])
    if routine_regulatory:
        score = 1
        matched = ["routine regulatory notice"]

    assets = [
        asset for asset, terms in ASSET_TERMS.items()
        if any(_contains(text, term) for term in terms)
    ]
    if not assets:
        assets = ["GENERAL MARKETS"]

    level = next(name for name, value in LEVELS.items() if value == score)
    reason = ", ".join(dict.fromkeys(matched)) if matched else "General market headline"
    positive = ("beats", "beat", "surges", "rallies", "record profit", "rate cut", "approval", "inflows", "ceasefire")
    negative = ("misses", "missed", "falls", "drops", "crashes", "default", "bankruptcy", "outflows", "rate hike", "sanction", "invasion")
    up = any(_contains(text, term) for term in positive)
    down = any(_contains(text, term) for term in negative)
    bias = "MIXED" if up and down else "BULLISH" if up else "BEARISH" if down else "NEUTRAL"
    return Classification(level=level, score=score, assets=assets, reason=reason, bias=bias)
