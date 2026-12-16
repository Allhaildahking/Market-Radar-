from market_radar.postgres_storage import PostgresStore


def _store():
    store = PostgresStore.__new__(PostgresStore)
    store._items_cache = [
        {
            "id": "story-1",
            "score": 45,
            "level": "MEDIUM",
            "importance_breakdown": {"source": 10},
            "verification_status": "UNVERIFIED",
        }
    ]
    store._source_state_cache = {
        "BLS": {"last_error": None},
        "GDELT": {"last_error": "HTTP 429"},
    }
    store._calendar_cache = {}
    return store


def test_high_value_story_inserts_are_immediate_but_routine_stories_batch():
    store = _store()

    assert not store._should_write_immediately("save_item", ({"id": "low", "score": 40, "level": "LOW"},), {})
    assert store._should_write_immediately("save_item", ({"id": "high", "score": 82, "level": "HIGH"},), {})
    assert not store._should_write_immediately("save_item", ({"id": "routine", "score": 45, "level": "MEDIUM"},), {})
    assert store._should_write_immediately(
        "save_item",
        ({"id": "release", "score": 40, "release_metrics": {"indicator": "CPI"}},),
        {},
    )


def test_story_score_and_classification_changes_are_immediate():
    store = _store()
    changed = {
        "id": "story-1",
        "score": 82,
        "level": "HIGH",
        "importance_breakdown": {"source": 20},
        "verification_status": "VERIFIED",
    }
    unchanged = dict(store._items_cache[0])

    assert store._should_write_immediately("update_item", (changed,), {})
    assert not store._should_write_immediately("update_item", (unchanged,), {})
    assert store._should_write_immediately("update_item", ({"id": "not-cached", "score": 1},), {})


def test_official_release_actuals_are_immediate_but_routine_calendar_rows_batch():
    store = _store()

    assert store._should_write_immediately(
        "save_calendar_event",
        ({"id": "cpi", "release_metrics": {"indicator": "CPI"}},),
        {},
    )
    assert not store._should_write_immediately(
        "save_calendar_event",
        ({"id": "routine", "title": "Scheduled release"},),
        {},
    )
    assert store._should_write_immediately("delete_calendar_event", ("old-event",), {})


def test_source_failure_and_recovery_transitions_are_immediate():
    store = _store()

    assert store._should_write_immediately("update_source", ("BLS",), {"error": "HTTP 403"})
    assert not store._should_write_immediately("update_source", ("BLS",), {"error": None})
    assert store._should_write_immediately("update_source", ("GDELT",), {"error": None})
