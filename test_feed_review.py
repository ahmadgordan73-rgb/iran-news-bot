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

    def test_discovery_and_reuse(self):
        feed = dict(name="A", url="https://example.org/old")
        row = dict(item(1), url="https://example.org/news")
        with patch.object(bot.requests, "get") as get, patch.object(bot, "fetch_feed", return_value=[row]), patch.object(bot, "fresh_today", return_value=True):
            response = get.return_value.__enter__.return_value
            response.status_code = 200
            response.raw.read.return_value = b'<link rel="alternate" type="application/rss+xml" href="https://evil.example/rss"><link rel="alternate" type="application/atom+xml" href="/new">'
            self.assertEqual(bot.recover(feed), [row])
            self.assertEqual(feed["_saved"], "https://example.org/new")
            self.assertEqual(bot.recover(feed), [row])
            self.assertEqual(get.call_count, 1)

    def test_health_alert_admin_only(self):
        state = {}
        rows = [{"source": "A", "failures": 3}]
        with patch.object(bot, "tg", return_value={"ok": True}) as tg, patch.multiple(
                bot, TG_TOKEN="test", CHANNEL="public", ADMIN_CHAT="", DRY_RUN=False):
            bot.warn_feeds(state, rows)
            tg.assert_not_called()
            with patch.object(bot, "ADMIN_CHAT", "private"):
                bot.warn_feeds(state, rows)
                bot.warn_feeds(state, rows)
                self.assertEqual(tg.call_count, 1)
                self.assertEqual(tg.call_args.args[1]["chat_id"], "private")

    def test_google_origin(self):
        with patch.object(bot.requests, "get") as get:
            get.return_value.content = b'<rss version="2.0"><channel><item><title>test</title><link>https://news.google.com/articles/x</link><source url="https://www.example.org">Example</source><pubDate>Mon, 28 Dec 2026 08:00:00 GMT</pubDate></item></channel></rss>'
            feed = dict(name="A", url="https://news.google.com/rss", country="x", lang="en", _strict=True)
            self.assertEqual(len(bot.fetch_feed(dict(feed, _publisher="example.org"))), 1)
            self.assertFalse(bot.fetch_feed(dict(feed, _publisher="other.org")))

    def test_rate_limit(self):
        feed = dict(name="A", url="https://news.google.com/rss")
        with patch.object(bot, "google_feed") as google, patch.object(bot, "recover", return_value=[]), patch.object(bot.time, "sleep") as sleep:
            feed["_retry"] = 17
            google.side_effect = [[], [item(2)]]
            self.assertEqual(bot.resilient_fetch_feed(feed), [item(2)])
            sleep.assert_called_once_with(17)

    def test_same_publisher_replay(self):
        title = "گزارش‌ها از مشارکت نیروهای ویژه اوکراین در سقوط دولت اسد"
        old = dict(item(1), source="i24NEWS", fa_title=title, paras=["گزارش‌های رسانه‌ای حاکی از آن است که نیروهای ویژه اوکراین در جریان تحولات اخیر سوریه نقش داشته‌اند."])
        state = dict(posted_events=[old])
        self.assertTrue(bot.already_delivered(state, old))
        self.assertTrue(bot.already_delivered(state, dict(old, id="2", fa_title=title.replace("‌", " "))))
        self.assertFalse(bot.already_delivered(state, dict(old, id="3", source="Sky News")))
        self.assertFalse(bot.already_delivered(state, dict(old, id="4", update_of="1", paras=["اطلاعات تازه"])))

    def test_duplicate_does_not_consume_slot(self):
        state = dict(ready=[item(1),item(1),item(2)], pending=[], posted_titles=[])
        with patch.object(bot, "send_news", return_value="sent") as send, patch.object(bot, "DRY_RUN", False), patch.object(bot, "save_state"), patch.object(bot.time, "sleep"), patch.object(bot, "fresh_today", return_value=True):
            bot.post(state)
            self.assertEqual([e["id"] for e in state["posted_events"]], ["1","2"])
            self.assertEqual(send.call_count, 2)
