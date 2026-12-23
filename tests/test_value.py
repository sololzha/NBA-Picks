"""python -m unittest tests.test_value"""
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import value
from app.database import current_season

NOW = datetime(2026, 12, 23, 18, tzinfo=timezone.utc)
START = NOW + timedelta(hours=6)
HOME, AWAY = "LA Clippers", "Boston Celtics"


def event(betclic, pinnacle=(2.0, 1.9), moment=NOW, start=START):
    def book(key, prices):
        return {"key": key, "markets": [{"key": "h2h", "last_update": moment.isoformat(), "outcomes": [
            {"name": AWAY, "price": prices[1]}, {"name": "Los Angeles Clippers", "price": prices[0]}]}]}
    return {"home_team": "Los Angeles Clippers", "away_team": AWAY, "commence_time": start.isoformat(),
            "bookmakers": [book("pinnacle", pinnacle), book("betclic_fr", betclic), book("fanduel", (9.0, 9.0))]}


class ValueTest(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        folder = Path(self.folder.name)
        self.games = folder / "games.db"
        with closing(sqlite3.connect(self.games)) as db, db:
            db.execute("CREATE TABLE games (game_id, game_date, home_team, away_team, start_time, home_points, away_points)")
            db.execute("INSERT INTO games VALUES ('g', '2026-12-23', ?, ?, ?, NULL, NULL)", (HOME, AWAY, START.isoformat()))
        for name, new in (("DATABASE_PATH", self.games), ("PAPER_PATH", folder / "paper.db"), ("api_key", lambda: "k")):
            patcher = patch.object(value, name, new)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_sync(self, item, now=NOW, force=False):
        with patch.object(value, "fetch_odds", return_value=([item], "400")) as fetch:
            return value.sync(force=force, now=now), fetch.call_count

    def finish(self, home, away):
        with closing(sqlite3.connect(self.games)) as db, db:
            db.execute("UPDATE games SET home_points=?, away_points=?", (home, away))

    def test_fair_probability_is_cautious(self):
        home, away = value.fair_probabilities(1.2, 4.8)
        self.assertLessEqual(home + away, 1)
        self.assertGreater(home + away, .97)
        for pair in ((2.2, 2.2), (1.5, 1.5)):
            with self.assertRaises(ValueError):
                value.fair_probabilities(*pair)

    def test_verdicts(self):
        self.assertEqual([value.verdict(o, .5)["code"] for o in (1.9, 2.02, 2.07, 2.5)], ["non", "non", "oui", "suspect"])
        self.assertEqual(value.verdict(5.5, .19)["code"], "non")

    def test_auto_bet_settles_with_clv(self):
        self.assertIn("1 pari", self.run_sync(event((2.2, 1.7)))[0])
        self.run_sync(event((2.2, 1.7), (1.8, 2.1), START - timedelta(minutes=10)), START - timedelta(minutes=10))
        self.finish(110, 100)
        report = value.dashboard(START + timedelta(hours=3))
        self.assertEqual(len(report["bets"]), 1)
        bet = report["bets"][0]
        self.assertEqual((bet["selection"], bet["odds"], bet["outcome"]), (HOME, 2.2, "gagné"))
        self.assertAlmostEqual(bet["profit"], 1.2)
        self.assertAlmostEqual(bet["clv"], 2.2 * value.fair_probabilities(1.8, 2.1)[0] - 1)
        self.assertEqual(report["summaries"]["auto"]["conclusion"]["code"], "attente")

    def test_loss_without_closing_price_has_no_clv(self):
        self.run_sync(event((2.2, 1.7)))
        self.finish(90, 100)
        bet = value.dashboard(START + timedelta(hours=3))["bets"][0]
        self.assertEqual((bet["profit"], bet["clv"]), (-1, None))

    def test_no_bet_on_poor_stale_or_live_prices(self):
        for item in (event((1.95, 1.85)), event((2.2, 1.7), moment=NOW - timedelta(hours=2)),
                     event((2.2, 1.7), start=NOW - timedelta(minutes=1))):
            self.run_sync(item)
            with closing(value.connect()) as db, db:
                self.assertEqual(db.execute("SELECT count(*) FROM bets").fetchone()[0], 0)
                db.execute("DELETE FROM state")

    def test_schedule_and_quota(self):
        self.assertEqual(self.run_sync(event((1.9, 1.9)))[1], 1)
        self.assertEqual(self.run_sync(event((1.9, 1.9)), NOW + timedelta(hours=1))[1], 0)
        self.assertEqual(self.run_sync(event((1.9, 1.9)), NOW + timedelta(hours=3))[1], 1)
        self.assertEqual(self.run_sync(event((1.9, 1.9)), START - timedelta(minutes=50))[1], 1)
        with closing(value.connect()) as db, db:
            value.set_state(db, remaining=10, last_attempt=(NOW - timedelta(days=1)).isoformat())
        self.assertEqual(self.run_sync(event((1.9, 1.9)))[1], 0)

    def test_prune_keeps_closing_price(self):
        self.run_sync(event((2.2, 1.7)))
        self.run_sync(event((2.2, 1.7), (1.8, 2.1), START - timedelta(minutes=30)), START - timedelta(minutes=30))
        with closing(value.connect()) as db, db:
            value.prune(db, START - timedelta(minutes=5))
            self.assertEqual(db.execute("SELECT count(*) FROM quotes").fetchone()[0], 4)
            value.prune(db, START + timedelta(hours=1))
            self.assertEqual(db.execute("SELECT book, home FROM quotes").fetchall(), [("pinnacle", 1.8)])
        self.finish(110, 100)
        self.assertIsNotNone(value.dashboard(START + timedelta(hours=3))["bets"][0]["clv"])

    def test_postponed_game_is_voided(self):
        self.run_sync(event((2.2, 1.7)))
        self.assertEqual(value.dashboard(START + timedelta(hours=3))["bets"][0]["outcome"], "en attente")
        self.assertEqual(value.dashboard(START + timedelta(days=3))["bets"][0]["outcome"], "annulé")
        with closing(sqlite3.connect(self.games)) as db, db:
            db.execute("UPDATE games SET start_time=?, home_points=1, away_points=0", ((START + timedelta(days=9)).isoformat(),))
        report = value.dashboard(START + timedelta(days=10))
        self.assertEqual((report["bets"][0]["outcome"], report["summaries"]["auto"]["settled"]), ("annulé", 0))

    def test_season_changes_in_september(self):
        self.assertEqual([current_season(date(*d)) for d in ((2026, 12, 23), (2027, 6, 20), (2027, 9, 1))], [2027, 2027, 2028])

    def test_conclusions(self):
        good, bad, unsure = ({"low": a, "high": b} for a, b in ((.01, .03), (-.03, -.01), (-.01, .02)))
        self.assertEqual(value.conclusion(300, good, 280)["code"], "avantage")
        self.assertEqual(value.conclusion(120, good, 110)["code"], "attente")
        self.assertEqual(value.conclusion(120, bad, 110)["code"], "stop")
        self.assertEqual(value.conclusion(300, unsure, 280)["code"], "stop")
        self.assertEqual(value.conclusion(300, good, 50)["code"], "attente")


if __name__ == "__main__":
    unittest.main()
