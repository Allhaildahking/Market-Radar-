from market_radar.classifier import classify

def test_us_cpi_tags_dollar_not_gold_and_scores_market_impact():
    result = classify("US CPI inflation rises more than expected")
    assert result.level in {"HIGH", "CRITICAL"}
    assert 65 <= result.score <= 100
    assert "GOLD / XAUUSD" not in result.assets
    assert "USD / DXY" in result.assets
    assert result.importance_breakdown["event"] == 27
    assert result.importance_breakdown["crypto"] == 0

def test_crypto_tags_crypto_and_category_score():
    result = classify("Bitcoin ETF sees major inflows")
    assert "CRYPTO" in result.assets
    assert result.importance_breakdown["crypto"] == result.score

def test_plain_story_is_low_and_not_inflated():
    result = classify("A company opens a new office")
    assert result.level == "LOW"
    assert result.score < 35

def test_routine_regulatory_court_order_is_low_impact():
    result = classify("CFTC Secures Court Order Directing Louisiana Man in Civil Fraud Case")
    assert result.level == "LOW"
    assert result.score <= 15
    assert result.reason == "routine regulatory notice"

def test_regulator_research_pilot_is_low_impact():
    result = classify("ECB launches statistical research pilot programme")
    assert result.level == "LOW"
    assert result.score <= 15

def test_emergency_event_outscores_routine_commentary():
    emergency = classify("Emergency central bank intervention after sovereign debt default")
    routine = classify("ECB publishes technical paper on the AI opportunity")
    assert emergency.score >= 85
    assert emergency.score > routine.score + 50

def test_breakdown_is_bounded_and_explains_weighted_components():
    result = classify("OPEC cuts oil production after supply disruption")
    assert 0 <= result.score <= 100
    for key in ("event", "severity", "asset_relevance", "scope", "specificity"):
        assert key in result.importance_breakdown
    assert all(0 <= value <= 100 for value in result.importance_breakdown.values())


def test_reported_hormuz_aircraft_claim_is_high_impact_but_uncertainty_discounted():
    result = classify("Iranian air defenses reportedly shoot down US F-16 over Strait of Hormuz")
    assert 35 <= result.score < 85
    assert result.importance_breakdown["reporting_uncertainty_adjustment"] == -10


def test_linked_withdrawal_reduces_original_event_score():
    from market_radar.classifier import apply_event_evolution_score
    item = {
        "title": "Iranian air defenses reportedly shoot down US F-16 over Strait of Hormuz",
        "summary": "",
        "related_coverage": [{
            "title": "Mehr withdraws claim Iran shot down US F-16; military blames friendly fire"
        }],
    }
    adjusted = apply_event_evolution_score(item)
    assert adjusted["importance_breakdown"]["event_evolution_adjustment"] == -15
    assert adjusted["score"] < classify(item["title"]).score

def test_major_central_bank_rate_actions_are_high_impact():
    examples = [
        "Fed cuts rates by 50 basis points",
        "Bank of Japan raises interest rates",
    ]
    for headline in examples:
        result = classify(headline)
        assert result.level in {"HIGH", "CRITICAL"}, (headline, result.score, result.level)
        assert result.score >= 65, (headline, result.score)
    assert "USD / DXY" in classify(examples[0]).assets
    assert "FOREX" in classify(examples[1]).assets


def test_large_bitcoin_drawdown_is_high_impact():
    result = classify("Bitcoin crashes 20%")
    assert result.level in {"HIGH", "CRITICAL"}
    assert result.score >= 65
    assert "CRYPTO" in result.assets


def test_past_tense_central_bank_actions_are_critical_and_tagged():
    fed = classify("Fed raised interest rates")
    boj = classify("Bank of Japan raised interest rates")
    fed_increase = classify("Fed increases rates")
    assert fed.level == "CRITICAL" and fed.score >= 85
    assert boj.level == "CRITICAL" and boj.score >= 85
    assert fed_increase.level == "CRITICAL" and fed_increase.score >= 85
    assert "USD / DXY" in fed.assets
    assert "USD / DXY" in fed_increase.assets
    assert "FOREX" in boj.assets



def test_generic_market_headline_cannot_be_high_even_if_score_would_be_high(monkeypatch):
    import market_radar.classifier as classifier

    monkeypatch.setattr(classifier, "_score_event", lambda *args, **kwargs: (96, {"event": 5}))
    result = classifier.classify("A broad update reaches global markets")
    assert result.reason == "General market headline"
    assert result.level == "MEDIUM"
    assert result.score <= 64
