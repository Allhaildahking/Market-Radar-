from datetime import datetime, timezone
from market_radar.cross_source import find_related


class FakeStore:
    def __init__(self, items):
        self.items = items

    def latest_items(self, limit):
        return self.items[:limit]


def test_withdrawal_headline_matches_distinctive_f16_iran_event():
    original = {
        "id": "original",
        "source": "TASS",
        "title": "Iranian air defenses reportedly shoot down US F-16 over Hormuz",
        "source_url": "https://tass.ru/example",
        "published": "2026-12-05T08:00:00+00:00",
    }
    correction = {
        "id": "correction",
        "source": "Reuters",
        "title": "Mehr withdraws claim Iran shot down US F-16; Iran's military blames friendly fire for crash",
        "source_url": "https://reuters.com/example",
        "published": "2026-12-05T10:00:00+00:00",
    }
    matches = find_related(correction, FakeStore([original]))
    assert len(matches) == 1
    assert matches[0]["id"] == "original"


def test_unrelated_correction_does_not_match_f16_iran_event():
    original = {
        "id": "original",
        "source": "TASS",
        "title": "Iranian air defenses reportedly shoot down US F-16 over Hormuz",
        "source_url": "https://tass.ru/example",
        "published": "2026-12-05T08:00:00+00:00",
    }
    unrelated = {
        "id": "correction",
        "source": "Reuters",
        "title": "Company withdraws its earnings forecast after accounting review",
        "source_url": "https://reuters.com/example",
        "published": "2026-12-05T10:00:00+00:00",
    }
    assert find_related(unrelated, FakeStore([original])) == []
