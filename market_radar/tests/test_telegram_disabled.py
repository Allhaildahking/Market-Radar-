import asyncio

from market_radar.telegram import Telegram


class UnexpectedSession:
    def post(self, *args, **kwargs):
        raise AssertionError("Telegram HTTP request must not be made while disabled")


def test_telegram_is_disabled_by_default_even_with_credentials():
    telegram = Telegram(UnexpectedSession(), "bot-token", "chat-id")

    assert telegram.enabled is False
    assert asyncio.run(telegram.send("should not be delivered")) is None
    assert asyncio.run(telegram.startup()) is None


def test_telegram_requires_explicit_enable_flag():
    disabled = Telegram(UnexpectedSession(), "bot-token", "chat-id", enabled=False)
    enabled = Telegram(UnexpectedSession(), "bot-token", "chat-id", enabled=True)

    assert disabled.enabled is False
    assert enabled.enabled is True
