"""Conservative, explainable story analysis for the Story Intelligence panel.

This module does not claim live market data, independently verify publishers, or
produce trade signals. It only derives cautious context from the story text and
explicit source metadata already present in the feed.
"""
import re

_CONDITIONAL = re.compile(r"\\b(may|might|could|possibly|possible|potential|potentially|consider|considering|weighing|expects? to|plans? to|signals? it may)\\b", re.I)

def analyze_story(item):
    title = str(item.get("title") or "")
    summary = str(item.get("summary") or "")
    text = f"{title} {summary}"
    lower = text.lower()
    source = str(item.get("source") or "Unknown publisher")
    original = bool(item.get("is_original_source"))
    related = item.get("related_coverage") or []
    conditional = bool(_CONDITIONAL.search(text))
    country = None
    exposure = []
    pairs = []
    topics = []

    if any(term in lower for term in ("philippines", "philippine", "bangko sentral", "bsp", "peso", "php")):
        country = "Philippines"
        exposure = [
            {"market": "Philippine peso (PHP)", "relationship": "Direct", "direction": "Unresolved",
             "reason": "Domestic rate expectations can affect the peso through relative yields and capital flows."},
            {"market": "Philippine government bonds", "relationship": "Direct", "direction": "Unresolved",
             "reason": "Expected policy rates can influence local bond yields and prices."},
            {"market": "Philippine equities", "relationship": "Indirect", "direction": "Unresolved",
             "reason": "Higher borrowing costs can affect valuations and domestic demand."},
        ]
        pairs = [
            {"pair": "USD/PHP", "relationship": "Direct", "direction": "Unresolved",
             "confidence": "Low", "reason": "The peso leg is directly exposed; the net move also depends on the US dollar and what markets have already priced in."},
            {"pair": "EUR/PHP", "relationship": "Direct cross", "direction": "Unresolved",
             "confidence": "Low", "reason": "The peso leg is exposed, while the euro leg and broader risk sentiment also matter."},
        ]
        topics = ["Philippine monetary policy", "PHP", "Government bonds", "Equities"]
        if re.search(r"\\b(rate|rates|interest|monetary policy|benchmark)\\b", lower):
            if conditional:
                why = ("The governor's conditional comments may influence expectations for the next policy meeting, but they are not a new rate decision. "
                       "The peso and local bond yields are the clearest transmission channels; the market reaction will depend on what investors already expect.")
            else:
                why = ("A Philippine policy-rate development can change local yield expectations, borrowing costs and the peso's relative return. "
                       "The size of any market reaction depends on how the news compares with what investors had already priced in.")
            watch = ("The next Monetary Board decision and its statement; Philippine inflation and activity data; USD/PHP reaction; "
                     "and whether local bond yields reprice. Compare the announcement with market expectations before assigning direction.")
        else:
            why = ("This development may matter through Philippine domestic demand, financing conditions and currency sentiment. "
                   "The likely transmission channel depends on the specific policy or economic detail confirmed by the source.")
            watch = "Official BSP releases, relevant Philippine economic data, local yields and PHP price action."
    else:
        why = ("The story may affect markets through the economic or corporate channel described in the report. "
               "The available headline and summary do not establish a reliable directional trade view.")
        watch = "Look for an official announcement, additional independent reporting and observable price or yield reactions before drawing a stronger conclusion."

    source_role = "Official source" if original else "Publisher report"
    source_status = ("Official-source publication" if original else
                     "Publisher identified; independent corroboration not established")
    return {
        "analysis_version": "editorial_v1",
        "source_role": source_role,
        "source_status": source_status,
        "publisher": source,
        "additional_reporting_count": len(related),
        "why_it_matters": why,
        "what_to_watch": watch,
        "market_exposure": exposure,
        "currency_pairs": pairs,
        "editorial_topics": topics,
        "analysis_is_conditional": conditional,
        "analysis_disclaimer": "Market Radar editorial interpretation based on the available report. Not a price forecast or trade recommendation.",
    }
