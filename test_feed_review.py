import unittest
from unittest.mock import patch
import bot


def item(i):
    return dict(id=str(i), title="Other news", summary="", ts=10000-i,
                source="A", fa_title="خبر", paras=["الف", "ب", "ج"],
                country="x", lang="en", url="https://example.org", date_verified=True)


class ReviewTests(unittest.TestCase):
    def test_review_and_diversity(self):
        data = [item(i) for i in range(165)]
        data[-1].update(title="Breaking: Iran")
        data[-2].update(source="B")
        order = list(bot.ranked({}, data))
        self.assertEqual(order[0]["id"], "164")
        self.assertEqual({i["source"] for i in order[1:3]}, {"A", "B"})
        state = dict(seen={}, pending=[], ready=[], posted_titles=[])
        with patch.object(bot, "gemini", return_value={"items":[]}) as ai:
            bot.select(state, data)
            self.assertEqual(ai.call_count, 3)
            self.assertEqual(len(state["seen"]), 165)

    def test_limit(self):
        state = dict(ready=[item(i) for i in range(6)], pending=[], posted_titles=[])
        with patch.object(bot, "send_news", return_value="sent") as send, \
             patch.object(bot, "DRY_RUN", False), patch.object(bot, "save_state"), \
             patch.object(bot.time, "sleep"), patch.object(bot, "fresh_today", return_value=True), \
             patch.object(bot, "now") as clock:
            for t, count in [(10000, 2), (10599, 2), (10600, 4)]:
                clock.return_value = t
                bot.post(state)
                self.assertEqual(send.call_count, count)

    def test_health(self):
        state = dict(seen={}, pending=[], ready=[])
        feed = dict(name="A", url="https://example.org/feed")
        with patch.object(bot, "resilient_fetch_feed", side_effect=[[], [item(1)]]), \
             patch.object(bot, "fresh_today", return_value=True):
            bot.collect(state, [feed])
            h = state["feed_health"][bot.uid(feed["url"])]
            self.assertEqual(h["failures"], 1)
            bot.collect(state, [feed])
            self.assertEqual((h["status"], h["failures"], h["new"]), ("ok", 0, 1))

    def test_missing_dates(self):
        with patch.object(bot.requests, "get") as get, patch.object(bot, "fetch_via_feedly") as fallback:
            get.return_value.content = b"<rss><channel><item><link>https://example.org/</link></item></channel></rss>"
            bot.fetch_feed({"url":"https://example.org", "name":"A"})
            fallback.assert_called_once()
