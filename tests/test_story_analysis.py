from market_radar.story_analysis import analyze_story
from market_radar.classifier import classify

def test_philippines_rate_story_has_local_exposure_and_pairs_without_gold_tag():
    title = "Philippines Central Bank Says May Raise Benchmark Rate Further"
    summary = "Governor says monetary authorities may raise the key interest rate further."
    analysis = analyze_story({"title": title, "summary": summary, "source": "Bloomberg Markets"})
    result = classify(title, summary)
    assert [item["pair"] for item in analysis["currency_pairs"]] == ["USD/PHP", "EUR/PHP"]
    assert analysis["currency_pairs"][0]["direction"] == "Unresolved"
    assert analysis["analysis_is_conditional"] is True
    assert "GOLD / XAUUSD" not in result.assets
    assert analysis["source_role"] == "Publisher report"
    assert "not established" in analysis["source_status"]

def test_conditional_policy_language_reduces_impact_score():
    conditional = classify("Central bank may raise interest rates")
    confirmed = classify("Central bank raises interest rates")
    assert conditional.score < confirmed.score

def test_non_philippines_story_does_not_invent_currency_pairs():
    analysis = analyze_story({"title": "Company reports quarterly earnings", "summary": "", "source": "Publisher"})
    assert analysis["currency_pairs"] == []
    assert analysis["market_exposure"] == []

def test_us_rate_story_maps_major_fx_pairs_without_direction():
    analysis = analyze_story({"title": "Federal Reserve may hold interest rates", "summary": "US inflation remains elevated.", "source": "Publisher", "score": 72})
    assert {item["pair"] for item in analysis["currency_pairs"]} == {"EUR/USD", "GBP/USD", "USD/JPY"}
    assert all(item["direction"] == "Unresolved" for item in analysis["currency_pairs"])
    assert {row["market"] for row in analysis["market_relevance"] if row["status"] == "EXPOSED"} >= {"FX", "Bonds", "Equities"}

def test_fred_blog_category_does_not_create_primary_source_claim():
    from market_radar.intelligence import source_event
    item = {"title": "Research note", "source": "FRED Blog", "is_original_source": False}
    assert source_event(item, "economic_data")["is_original_source"] is False

def test_official_source_flag_must_be_explicit():
    from market_radar.intelligence import source_event
    item = {"title": "Research note", "source": "Research publisher"}
    assert source_event(item, "central_bank")["is_original_source"] is False

def test_calendar_month_may_is_not_treated_as_conditional_language():
    result = classify("Central bank schedules its policy meeting for May 2027")
    assert result.importance_breakdown["uncertainty_adjustment"] == 0

def test_bank_of_england_acronym_does_not_match_boeing():
    analysis = analyze_story({"title": "Boeing says interest rates affect aircraft demand", "summary": "", "source": "Publisher"})
    assert analysis["currency_pairs"] == []

def test_goldman_name_does_not_create_gold_commodity_exposure():
    analysis = analyze_story({"title": "Goldman Sachs raises earnings guidance", "summary": "", "source": "Publisher", "assets": ["EQUITIES"], "score": 68})
    relevance = {row["market"]: row["status"] for row in analysis["market_relevance"]}
    assert relevance["Commodities"] == "NO CLEAR LINK"
    assert relevance["Equities"] == "EXPOSED"

def test_known_official_publishers_are_recognized_for_older_stories():
    analysis = analyze_story({"title": "Policy statement", "summary": "", "source": "Federal Reserve"})
    assert analysis["source_role"] == "Official source"

def test_explicit_non_official_flag_overrides_publisher_name_inference():
    analysis = analyze_story({"title": "Commentary", "summary": "", "source": "Federal Reserve", "is_original_source": False})
    assert analysis["source_role"] == "Publisher report"


def test_hormuz_aircraft_report_uses_conditional_energy_and_shipping_context():
    analysis = analyze_story({
        "title": "Iranian air defenses reportedly shoot down US F-16 over Strait of Hormuz",
        "summary": "A fighter aircraft crash is reported near the Strait of Hormuz.",
        "source": "Publisher",
    })
    exposure = {row["market"]: row for row in analysis["market_exposure"]}
    relevance = {row["market"]: row["status"] for row in analysis["market_relevance"]}
    assert "Crude oil / energy" in exposure
    assert "Commercial shipping and war-risk insurance" in exposure
    assert exposure["Crude oil / energy"]["direction"] == "Unresolved"
    assert relevance["Commodities"] == "POTENTIAL EXPOSURE"
    assert analysis["currency_pairs"] == []
    assert "does not establish a shipping disruption" in analysis["why_it_matters"]


def test_withdrawn_claim_changes_story_status_without_rewriting_original_headline():
    analysis = analyze_story({
        "title": "Iranian air defenses reportedly shoot down US F-16 over Hormuz",
        "summary": "Initial report.",
        "source": "Publisher",
        "related_coverage": [{
            "id": "correction-1",
            "source": "Reuters",
            "title": "Mehr withdraws claim Iran shot down US F-16; military blames friendly fire",
            "url": "https://example.com/correction",
        }],
    })
    assert analysis["story_status"] == "UPDATED / CONTESTED"
    assert analysis["why_it_matters"]
