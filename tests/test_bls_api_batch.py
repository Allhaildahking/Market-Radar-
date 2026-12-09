import asyncio

from market_radar.bls_release import SERIES, _fetch_series_batch


def test_bls_batch_api_uses_single_v1_post_and_extracts_all_series():
    ids = list(SERIES.values())
    payload = {
        "status": "REQUEST_SUCCEEDED",
        "Results": [{"series": [
            {"seriesID": series_id, "data": [
                {"year": "2026", "period": "M10", "value": str(index + 1), "footnotes": []}
            ]}
            for index, series_id in enumerate(ids)
        ]}],
    }

    class Response:
        async def __aenter__(self): return self
        async def __aexit__(self, *_): return None
        def raise_for_status(self): return None
        async def json(self, content_type=None): return payload

    class Session:
        def __init__(self): self.calls = []
        def post(self, url, **kwargs):
            self.calls.append((url, kwargs))
            return Response()

    async def scenario():
        session = Session()
        result = await _fetch_series_batch(session, ids)
        assert len(session.calls) == 1
        assert session.calls[0][1]["json"] == {"seriesid": ids}
        assert set(result) == set(ids)
        assert all(("2026", "M10") in rows for rows in result.values())

    asyncio.run(scenario())
