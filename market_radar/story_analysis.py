"""Conservative, explainable story analysis for the Story Intelligence panel.

This module does not claim live market data, independently verify publishers, or
produce trade signals. It only derives cautious context from the story text and
explicit source metadata already present in the feed.
"""
import re

OFFICIAL_PUBLISHERS = {
    "federal reserve", "european central bank", "bank of england", "us sec",
    "us bls employment situation", "us bls principal economic indicators",
    "us bls cpi", "us bls ppi", "us bls jolts",
}

_CONDITIONAL = re.compile(r"\b(may|might|could)\s+(?:still\s+|further\s+)?(raise|cut|hike|lower|increase|decrease|hold|announce|introduce|impose|intervene|tighten|ease|be|face|consider|signal|move|fall|rise|surge|drop)\b|\b(possible|potential|potentially|considering|weighing|expects? to|plans? to)\b", re.I)

def _has_phrase(text, phrase):
    pattern = r"(?<![a-z0-9])" + re.escape(phrase.lower()) + r"(?![a-z0-9])"
    return re.search(pattern, text, re.I) is not None


def _has_marker(text, marker):
    if marker.isalpha() and len(marker) <= 4:
        return re.search(r"\b" + re.escape(marker) + r"\b", text) is not None
    return marker in text


def analyze_story(item):
    title = str(item.get("title") or "")
    summary = str(item.get("summary") or "")
    text = f"{title} {summary}"
    lower = text.lower()
    source = str(item.get("source") or "Unknown publisher")
    original = bool(item.get("is_original_source")) if "is_original_source" in item else source.casefold() in OFFICIAL_PUBLISHERS
    related = item.get("related_coverage") or []
    conditional = bool(_CONDITIONAL.search(text))
    country = None
    exposure = []
    pairs = []
    topics = []

    if any(_has_phrase(lower, term) for term in ("philippines", "philippine", "bangko sentral", "bsp", "peso", "php")):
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
        if re.search(r"\b(rate|rates|interest|monetary policy|benchmark)\b", lower):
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

    # Only infer FX pairs when a country/currency and a market-moving macro
    # channel are both present. No direction is asserted without expectations data.
    macro_channel = bool(re.search(r"\b(rate|rates|interest|monetary policy|central bank|inflation|cpi|pce|payroll|employment|unemployment|gdp|trade balance|intervention)\b", lower))
    if not pairs and macro_channel:
        pair_map = [
            (("federal reserve", "fed ", "united states", "u.s.", "us inflation", "us cpi", "nonfarm payroll"), [
                ("EUR/USD", "Direct USD exposure"), ("GBP/USD", "Direct USD exposure"), ("USD/JPY", "Direct USD exposure")]),
            (("european central bank", "ecb", "euro area", "eurozone", "european inflation"), [
                ("EUR/USD", "Direct EUR exposure"), ("EUR/GBP", "Direct EUR exposure"), ("EUR/JPY", "Direct EUR exposure")]),
            (("bank of england", "boe", "britain", "british", "united kingdom", "uk inflation"), [
                ("GBP/USD", "Direct GBP exposure"), ("EUR/GBP", "Direct GBP exposure"), ("GBP/JPY", "Direct GBP exposure")]),
            (("bank of japan", "boj", "japan", "japanese"), [
                ("USD/JPY", "Direct JPY exposure"), ("EUR/JPY", "Direct JPY exposure"), ("GBP/JPY", "Direct JPY exposure")]),
            (("reserve bank of australia", "rba", "australia", "australian"), [
                ("AUD/USD", "Direct AUD exposure"), ("AUD/JPY", "Direct AUD exposure")]),
            (("reserve bank of new zealand", "rbnz", "new zealand", "new zealand's"), [
                ("NZD/USD", "Direct NZD exposure"), ("NZD/JPY", "Direct NZD exposure")]),
            (("bank of canada", "canada", "canadian"), [
                ("USD/CAD", "Direct CAD exposure")]),
            (("swiss national bank", "snb", "switzerland", "swiss"), [
                ("USD/CHF", "Direct CHF exposure"), ("EUR/CHF", "Direct CHF exposure")]),
        ]
        for markers, candidates in pair_map:
            if any(_has_marker(lower, marker) for marker in markers):
                pairs = [{"pair": pair, "relationship": relation, "direction": "Unresolved",
                          "confidence": "Low",
                          "reason": "The named currency is exposed to this policy or macro development. The net pair move also depends on the other currency, expectations already priced in and risk sentiment."}
                         for pair, relation in candidates]
                topics = list(dict.fromkeys(topics + ["Foreign exchange"]))
                exposure = [
                    {"market": "Foreign exchange", "relationship": "Direct", "direction": "Unresolved",
                     "reason": "The named currency is exposed to this policy or macro development."},
                    {"market": "Government bond yields", "relationship": "Direct", "direction": "Unresolved",
                     "reason": "Rate expectations can reprice government bond yields and prices."},
                    {"market": "Equities", "relationship": "Indirect", "direction": "Unresolved",
                     "reason": "Financing costs and discount-rate expectations can affect equity valuations."},
                ]
                why = ("This development could reprice rate expectations and the named currency. "
                       "The listed FX pairs are exposed through that currency leg, but direction depends on how the news compares with consensus and what markets have already priced in.")
                watch = ("Watch the next official policy communication and relevant inflation, employment or growth data; "
                         "then compare local yields and the listed FX pairs against pre-release expectations.")
                break

    # Hormuz military incidents create a conditional energy/shipping risk channel.
    # A disputed aircraft-loss report is not proof of a blockade or supply loss.
    hormuz_event = _has_phrase(lower, "strait of hormuz") or _has_phrase(lower, "hormuz")
    military_aircraft_event = bool(re.search(r"\b(f-16|fighter jet|military aircraft|aircraft)\b", lower)) and bool(re.search(r"\b(crash|crashed|downed|shot down|shoot down|air defense|air defence)\b", lower))
    if hormuz_event and military_aircraft_event:
        exposure = [
            {"market": "Crude oil / energy", "relationship": "Potential transmission", "direction": "Unresolved",
             "reason": "A sustained escalation or shipping disruption could raise supply-risk premiums; this report alone does not establish a disruption."},
            {"market": "Commercial shipping and war-risk insurance", "relationship": "Potential transmission", "direction": "Conditional risk", 
             "reason": "A wider security incident could affect routing, freight costs and insurance premiums. No route closure is established."},
            {"market": "Gold", "relationship": "Potential safe-haven channel", "direction": "Unresolved",
             "reason": "A broader escalation could increase safe-haven demand, but the response depends on confirmation, duration and positioning."},
            {"market": "Regional and global equities", "relationship": "Indirect", "direction": "Sector-dependent",
             "reason": "Energy costs, risk appetite and defence-sector exposure could affect industries and regions differently."},
        ]
        pairs = []
        topics = ["Geopolitics", "Military incident", "Strait of Hormuz", "Energy security", "Shipping risk"]
        why = ("The market significance is the possibility of escalation around the Strait of Hormuz, a major oil and shipping corridor. "
               "But the aircraft's cause of loss is disputed, and this report does not establish a shipping disruption or confirmed attack by Iran. "
               "Treat energy and safe-haven effects as conditional risk channels, not a directional signal.")
        watch = ("Look for a confirmed account from US and Iranian authorities; independent evidence about the aircraft's loss; "
                 "any verified change to commercial vessel traffic, routing or war-risk insurance; and sustained moves in Brent and WTI. "
                 "A headline alone is not evidence that Hormuz is closed or oil supply has been interrupted.")

    asset_terms = {
        "FX": bool(pairs),
        "Bonds": any("bond" in row["market"].lower() for row in exposure),
        "Equities": any("equities" in row["market"].lower() or "equity" in row["market"].lower() for row in exposure) or "EQUITIES" in (item.get("assets") or []),
        "Commodities": any(_has_phrase(lower, x) for x in ("gold", "bullion", "oil", "crude", "brent", "natural gas")) or (hormuz_event and military_aircraft_event),
        "Crypto": any(_has_phrase(lower, x) for x in ("bitcoin", "crypto", "ethereum", "token")),
        "Technology": any(_has_phrase(lower, x) for x in ("semiconductor", "artificial intelligence", "technology", "chip", "chips")),
    }
    market_relevance = [{"market": name, "status": ("POTENTIAL EXPOSURE" if hormuz_event and military_aircraft_event else "EXPOSED") if exposed and name == "Commodities" else "EXPOSED" if exposed else "NO CLEAR LINK"}
                        for name, exposed in asset_terms.items()]
    source_role = "Official source" if original else "Publisher report"
    source_status = ("Official-source publication" if original else
                     "Publisher identified; official origin and independent corroboration not established" if item.get("source") else
                     "Publisher not identified; origin and independent corroboration unknown")
    evolution = list(item.get("event_evolution") or [])
    related_titles = [str(row.get("title") or "") for row in related if isinstance(row, dict)]
    correction_pattern = re.compile(r"\b(withdraws?|retracts?|corrects?|correction|walks back|reverses?|disputes?|denies?|friendly fire|revised account|updates? its claim)\b", re.I)
    own_correction = bool(correction_pattern.search(text))
    related_correction = next((title for title in related_titles if correction_pattern.search(title)), None)
    story_status = "CORRECTION / RETRACTION" if own_correction else "UPDATED / CONTESTED" if related_correction else "DEVELOPING" if related else "UNCONFIRMED REPORT" if re.search(r"\b(reportedly|alleged|claims?|preliminary|believed to)\b", lower) else "INITIAL REPORT"
    return {
        "analysis_version": "editorial_v2",
        "story_status": story_status,
        "event_evolution": evolution,
        "source_role": source_role,
        "source_status": source_status,
        "publisher": source,
        "additional_reporting_count": len(related),
        "why_it_matters": why,
        "what_to_watch": watch,
        "market_exposure": exposure,
        "market_relevance": market_relevance,
        "currency_pairs": pairs,
        "editorial_topics": topics,
        "analysis_is_conditional": conditional,
        "analysis_disclaimer": "Market Radar editorial interpretation based on the available report. Not a price forecast or trade recommendation.",
    }
