from datetime import datetime, timezone

from market_radar.cross_source import find_conflicting_reports


class MemoryStore:
    def __init__(self, rows):
        self.rows = rows

    def latest_items(self, limit):
        return self.rows[:limit]


def test_opposing_claims_are_flagged_but_not_adjudicated():
    store = MemoryStore([{
        "id": "a", "source": "Reuters",
        "title": "Government confirms Iran nuclear agreement",
        "published": "2027-01-01T10:00:00Z",
    }])
    incoming = {
        "id": "b", "source": "BBC",
        "title": "Government denies Iran nuclear agreement",
        "published": "2027-01-01T10:05:00Z",
    }
    matches = find_conflicting_reports(incoming, store)
    assert len(matches) == 1
    assert matches[0]["id"] == "a"
    assert matches[0]["source"] == "Reuters"


def test_unrelated_or_undated_claims_are_not_flagged():
    store = MemoryStore([{
        "id": "a", "source": "Reuters",
        "title": "Government confirms Iran nuclear agreement",
    }])
    incoming = {
        "id": "b", "source": "BBC",
        "title": "Government denies Iran nuclear agreement",
    }
    assert find_conflicting_reports(incoming, store) == []
