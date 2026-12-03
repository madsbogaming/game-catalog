"""Telling top.gg how many servers the bot is in (TOPGG_TOKEN), so its listing shows the number."""

import asyncio
import unittest
from unittest import mock

import bot as B

HOUR = 3600


class FakeResponse:
    def __init__(self, status):
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeWeb:
    """Records what would have been sent to top.gg, and answers with the next status (or raises it)."""

    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []

    def patch(self, url, *, json, headers, timeout):
        self.sent.append((url, json, headers))
        answer = self.answers.pop(0) if self.answers else 204
        if isinstance(answer, Exception):
            raise answer
        return FakeResponse(answer)


class Bot(B.GameBot):
    guilds = []  # the servers the bot is in (a plain list here instead of Discord's)


def new_bot(servers: int, *answers) -> Bot:
    bot = Bot.__new__(Bot)
    bot.guilds = [object()] * servers
    bot.web = FakeWeb(*answers)
    bot._topgg_sent, bot._topgg_tried, bot._topgg_off = (None, 0.0), 0.0, False
    return bot


def post(bot: Bot, at: float):
    asyncio.run(bot.post_server_count(now=at))


@mock.patch.object(B, "TOPGG_TOKEN", "secret-token")
class ServerCount(unittest.TestCase):
    def test_sends_only_the_number_of_servers(self):
        bot = new_bot(4)
        post(bot, 1000)
        self.assertEqual(bot.web.sent, [(B.TOPGG_METRICS_URL, {"server_count": 4},
                                         {"Authorization": "Bearer secret-token"})])

    def test_sends_again_only_when_it_changes_or_hours_later(self):
        bot = new_bot(4)
        post(bot, 1000)
        post(bot, 1060)  # the next heartbeat: same number, nothing to send
        self.assertEqual(len(bot.web.sent), 1)
        bot.guilds = [object()] * 5  # added to a server
        post(bot, 1120)
        self.assertEqual(bot.web.sent[-1][1], {"server_count": 5})
        post(bot, 1120 + B.TOPGG_RESEND_HOURS * HOUR)  # the same number, sent again after a while
        self.assertEqual(len(bot.web.sent), 3)

    def test_a_failed_send_waits_before_trying_again(self):
        for failure in (503, OSError("network down")):
            with self.subTest(failure=failure):
                bot = new_bot(4, failure)
                with self.assertLogs("gamebot", "WARNING") as logs:
                    post(bot, 1000)
                post(bot, 1060)  # too soon to try again
                self.assertEqual(len(bot.web.sent), 1)
                post(bot, 1000 + B.TOPGG_RETRY_MINUTES * 60)
                self.assertEqual(len(bot.web.sent), 2)
                self.assertEqual(bot._topgg_sent[0], 4)
                self.assertNotIn("secret-token", "\n".join(logs.output))

    def test_a_turned_down_token_stops_it_until_a_restart(self):
        bot = new_bot(4, 401)
        with self.assertLogs("gamebot", "ERROR") as logs:
            post(bot, 1000)
        bot.guilds = [object()] * 5
        post(bot, 1000 + 24 * HOUR)
        self.assertEqual(len(bot.web.sent), 1)
        self.assertNotIn("secret-token", "\n".join(logs.output))


class NoToken(unittest.TestCase):
    def test_sends_nothing_without_a_token(self):
        with mock.patch.object(B, "TOPGG_TOKEN", ""):
            bot = new_bot(4)
            post(bot, 1000)
        self.assertEqual(bot.web.sent, [])


if __name__ == "__main__":
    unittest.main()
