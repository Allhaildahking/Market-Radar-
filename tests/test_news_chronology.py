from market_radar.api import _news_publication_epoch


def test_news_chronology_uses_actual_publication_time_and_puts_undated_last():
    rows = [
        {"published": "2027-01-01T10:00:00+02:00"},
        {"published": "2027-01-01T09:00:00+00:00"},
        {"published": None},
    ]
    ordered = sorted(rows, key=_news_publication_epoch, reverse=True)
    assert ordered[0] is rows[1]
    assert ordered[1] is rows[0]
    assert ordered[2] is rows[2]
