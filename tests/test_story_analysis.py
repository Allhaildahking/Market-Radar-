from market_radar.story_analysis import analyze_story
from market_radar.classifier import classify

def test_philippines_rate_story_has_local_exposure_and_pairs_without_gold_tag():
    title = "Philippines Central Bank Says May Raise Benchmark Rate Further"
    summary = "Governor says monetary authorities may raise the key interest rate further."
    analysis = analyze_story({"title": title, "summary": summary, "source": "Bloomberg Markets"})
    result = classify(title, summary)
    assert [item["pair"] for item in analysis["currency_pairs"]] == ["USD/PHP", "EUR/PHP"]
    assert analysis["currency_pairs"][0]["direction"] == "Unresolved"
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
