"""Compare les cotes françaises au prix Pinnacle sans marge et suit des paris fictifs.

Aucun argent réel : ce module lit des cotes et tient un journal, il ne place jamais de pari.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from math import isfinite, sqrt
import os
from pathlib import Path
import sqlite3
import urllib.error
import urllib.parse
import urllib.request

from app.database import DATABASE_PATH
from app.pick_journal import instant

PAPER_PATH = DATABASE_PATH.with_name("paper_bets.db")
KEY_NAME = "THE_ODDS_API_KEY"
API_URL = "https://api.the-odds-api.com/v4/sports/basketball_nba/odds/"
REFERENCE = "pinnacle"
FRENCH_BOOKS = {"betclic_fr": "Betclic", "winamax_fr": "Winamax", "unibet_fr": "Unibet", "pmu_fr": "PMU", "netbet_fr": "NetBet"}

MIN_EDGE = .03            # avantage minimum sur le prix juste
MAX_EDGE = .15            # au-delà, une cote périmée est plus probable qu'une vraie occasion
MAX_ODDS = 5.0            # les gros outsiders rendent le résultat illisible
FRESH = timedelta(minutes=30)          # âge maximum d'une cote pour décider
WINDOW = timedelta(hours=24)
CLOSING_WINDOW = timedelta(minutes=90)  # dernière cote Pinnacle acceptée comme clôture
SYNC_EVERY = timedelta(hours=3)
CREDIT_RESERVE = 20
POSTPONED_AFTER = timedelta(hours=36)
FIRST_CHECK, FINAL_CHECK = 100, 300

SCHEMA = """
CREATE TABLE IF NOT EXISTS quotes (
    game_id TEXT NOT NULL, book TEXT NOT NULL, home REAL NOT NULL, away REAL NOT NULL,
    updated_at TEXT NOT NULL, captured_at TEXT NOT NULL,
    PRIMARY KEY (game_id, book, captured_at)
);
CREATE TABLE IF NOT EXISTS bets (
    bet_id INTEGER PRIMARY KEY AUTOINCREMENT, game_id TEXT NOT NULL, selection TEXT NOT NULL,
    book TEXT NOT NULL, odds REAL NOT NULL, fair_probability REAL NOT NULL,
    origin TEXT NOT NULL CHECK (origin IN ('auto', 'manuel')), placed_at TEXT NOT NULL,
    UNIQUE (game_id, origin)
);
CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, value TEXT);
"""


def connect():
    connection = sqlite3.connect(PAPER_PATH, timeout=15)
    connection.executescript(SCHEMA)
    return connection


def valid_odds(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and 1 < value <= 1000


def fair_probabilities(home: float, away: float) -> tuple[float, float]:
    """Retire la marge de deux façons et garde, pour chaque camp, la probabilité la plus prudente."""
    a, b = 1 / home, 1 / away
    if a + b < 1:
        raise ValueError("Ces deux cotes ne vont pas ensemble : leur marge est négative.")
    if a + b > 1.15:
        raise ValueError("Marge trop élevée pour servir de référence.")
    low, high = 1.0, 3.0
    for _ in range(60):  # méthode « puissance » : a^k + b^k = 1
        k = (low + high) / 2
        low, high = (k, high) if a ** k + b ** k > 1 else (low, k)
    return min(a / (a + b), a ** k), min(b / (a + b), b ** k)


def verdict(odds: float, probability: float) -> dict:
    edge = odds * probability - 1
    if edge > MAX_EDGE:
        code, text = "suspect", "Écart trop beau : vérifie que les deux cotes sont à jour."
    elif odds > MAX_ODDS:
        code, text = "non", f"Cote au-dessus de {MAX_ODDS:g} : trop aléatoire pour ce test."
    elif edge >= MIN_EDGE:
        code, text = "oui", "À jouer en fictif."
    elif edge >= 0:
        code, text = "non", "Avantage trop faible."
    else:
        code, text = "non", "Perdant sur la durée à cette cote."
    return {"edge": edge, "code": code, "text": text, "target_odds": (1 + MIN_EDGE) / probability}


def api_key() -> str | None:
    key = os.environ.get(KEY_NAME)
    if not key and os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as registry:
                key = winreg.QueryValueEx(registry, KEY_NAME)[0]
        except OSError:
            key = None
    return (key or "").strip() or None


def team_key(name) -> str:
    return str(name).strip().casefold().replace("los angeles clippers", "la clippers")


def upcoming_games(now, window=WINDOW) -> dict[str, dict]:
    with closing(sqlite3.connect(DATABASE_PATH, timeout=15)) as connection:
        rows = connection.execute("""SELECT game_id, home_team, away_team, start_time FROM games
            WHERE home_points IS NULL AND start_time IS NOT NULL AND game_date BETWEEN ? AND ?""",
            ((now - timedelta(days=2)).date().isoformat(), (now + timedelta(days=3)).date().isoformat())).fetchall()
    games = {}
    for game_id, home, away, start in rows:
        start = instant(start)
        if start and now < start <= now + window:
            games[game_id] = {"game_id": game_id, "home": home, "away": away, "start": start}
    return games


def parse_events(events, games, now) -> list[tuple]:
    quotes = []
    for event in events:
        start = instant(event.get("commence_time"))
        if start is None or start <= now:
            continue
        matches = [game for game in games.values()
                   if (team_key(game["home"]), team_key(game["away"])) == (team_key(event.get("home_team")), team_key(event.get("away_team")))
                   and abs(game["start"] - start) <= timedelta(hours=2)]
        if len(matches) != 1:
            continue
        for book in event.get("bookmakers", []):
            if book.get("key") != REFERENCE and book.get("key") not in FRENCH_BOOKS:
                continue
            for market in book.get("markets", []):
                if market.get("key") != "h2h":
                    continue
                prices = {team_key(o.get("name")): o.get("price") for o in market.get("outcomes", [])}
                home, away = prices.get(team_key(event["home_team"])), prices.get(team_key(event["away_team"]))
                updated = instant(market.get("last_update") or book.get("last_update"))
                if valid_odds(home) and valid_odds(away) and updated:
                    quotes.append((matches[0]["game_id"], book["key"], float(home), float(away),
                                   updated.isoformat(), now.isoformat()))
    return quotes


def latest_quotes(connection, games) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for game_id, book, home, away, updated, captured in connection.execute(
            "SELECT game_id, book, home, away, updated_at, captured_at FROM quotes ORDER BY captured_at"):
        if game_id in games:
            latest.setdefault(game_id, {})[book] = {"home": home, "away": away, "updated_at": updated, "captured_at": captured}
    return latest


def is_fresh(quote, now) -> bool:
    return all((moment := instant(quote[name])) is not None and now - moment <= FRESH
               for name in ("updated_at", "captured_at"))


def opportunities(connection, now) -> list[dict]:
    """Une ligne par match : la meilleure cote française face au prix juste."""
    games = upcoming_games(now)
    quotes = latest_quotes(connection, games)
    rows = []
    for game in sorted(games.values(), key=lambda item: (item["start"], item["game_id"])):
        books = quotes.get(game["game_id"], {})
        row = {"game_id": game["game_id"], "match": f"{game['away']} - {game['home']}", "home": game["home"],
               "away": game["away"], "start_time": game["start"].isoformat(), "best": None, "fresh": False}
        reference = books.get(REFERENCE)
        if reference:
            row["reference"] = reference
            raw_home, raw_away = 1 / reference["home"], 1 / reference["away"]
            row["market_home_probability"] = raw_home / (raw_home + raw_away)
            try:
                fair = dict(zip(("home", "away"), fair_probabilities(reference["home"], reference["away"])))
            except ValueError:
                fair = None
            if fair:
                choices = []
                for key, name in FRENCH_BOOKS.items():
                    if key in books:
                        for side in ("home", "away"):
                            choices.append({"selection": game[side], "book": name, "odds": books[key][side],
                                            "fair_probability": fair[side], "fresh": is_fresh(books[key], now),
                                            **verdict(books[key][side], fair[side])})
                if choices:
                    # Une cote suspecte ou trop haute ne doit pas cacher une occasion valable.
                    row["best"] = max(choices, key=lambda c: (c["code"] == "oui" and c["fresh"], c["fresh"], c["edge"]))
                    row["fresh"] = is_fresh(reference, now) and row["best"]["fresh"]
        rows.append(row)
    return rows


def record_auto_bets(connection, now) -> int:
    count = 0
    for row in opportunities(connection, now):
        best = row["best"]
        if best and row["fresh"] and best["code"] == "oui":
            count += connection.execute("""INSERT OR IGNORE INTO bets
                (game_id, selection, book, odds, fair_probability, origin, placed_at) VALUES (?, ?, ?, ?, ?, 'auto', ?)""",
                (row["game_id"], best["selection"], best["book"], best["odds"], best["fair_probability"], now.isoformat())).rowcount
    return count


def get_state(connection) -> dict:
    return dict(connection.execute("SELECT name, value FROM state"))


def set_state(connection, **values) -> None:
    connection.executemany("INSERT INTO state VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                           [(name, None if value is None else str(value)) for name, value in values.items()])


def fetch_odds(key: str):
    query = urllib.parse.urlencode({"bookmakers": ",".join([REFERENCE, *FRENCH_BOOKS]), "markets": "h2h",
                                    "oddsFormat": "decimal", "dateFormat": "iso"})
    request = urllib.request.Request(f"{API_URL}?{query}", headers={"x-api-key": key})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response), response.headers.get("x-requests-remaining")


def sync_due(state, games, now) -> bool:
    """Toutes les 3 h, plus un relevé dans l'heure avant un match : GitHub peut démarrer en retard."""
    last = instant(state.get("last_attempt"))
    if not games:
        return False
    if last is None or now - last >= SYNC_EVERY:
        return True
    next_start = min(game["start"] for game in games.values())
    return next_start - now <= timedelta(minutes=60) and now - last >= timedelta(minutes=40)


def sync(force: bool = False, now=None) -> str:
    now = now or datetime.now(timezone.utc)
    key = api_key()
    if not key:
        return "Clé absente."
    games = upcoming_games(now)
    with closing(connect()) as connection, connection:
        state = get_state(connection)
        last = instant(state.get("last_attempt"))
        if force and last and now - last < timedelta(minutes=5):
            return "Dernier relevé il y a moins de 5 minutes."
        if not games:
            return "Aucun match dans les prochaines 24 h."
        if not force and not sync_due(state, games, now):
            return "Pas encore l'heure du prochain relevé."
        remaining = state.get("remaining")
        same_month = last is not None and (last.year, last.month) == (now.year, now.month)
        if same_month and remaining and float(remaining) <= CREDIT_RESERVE:
            return "Quota gratuit presque épuisé : reprise le mois prochain."
        set_state(connection, last_attempt=now.isoformat())
    try:
        events, remaining = fetch_odds(key)
    except urllib.error.HTTPError as error:
        message = {401: "Clé refusée ou quota épuisé.", 429: "Trop de demandes, nouvel essai plus tard."}.get(
            error.code, f"Le fournisseur de cotes répond par une erreur {error.code}.")
        with closing(connect()) as connection, connection:
            set_state(connection, message=message)
        return message
    except (OSError, ValueError):
        with closing(connect()) as connection, connection:
            set_state(connection, message="Cotes injoignables, nouvel essai plus tard.")
        return "Cotes injoignables, nouvel essai plus tard."
    with closing(connect()) as connection, connection:
        quotes = parse_events(events, games, now)
        connection.executemany("INSERT OR IGNORE INTO quotes VALUES (?, ?, ?, ?, ?, ?)", quotes)
        added = record_auto_bets(connection, now)
        message = f"{len({q[0] for q in quotes})} match(s) relevé(s), {added} pari(s) fictif(s) ajouté(s)."
        set_state(connection, remaining=remaining, last_success=now.isoformat(), message=message)
    return message


def prune(connection, now) -> None:
    """Après le coup d'envoi, seule la dernière cote Pinnacle sert encore."""
    upcoming = upcoming_games(now, timedelta(days=3))
    for (game_id,) in connection.execute("SELECT DISTINCT game_id FROM quotes").fetchall():
        if game_id not in upcoming:
            connection.execute("""DELETE FROM quotes WHERE game_id=? AND (book<>? OR captured_at<(
                SELECT max(captured_at) FROM quotes WHERE game_id=? AND book=?))""", (game_id, REFERENCE, game_id, REFERENCE))


def closing_probability(connection, bet, home, start) -> float | None:
    """Probabilité juste de clôture : dernier relevé Pinnacle après le pari et juste avant le match."""
    for price_home, price_away, updated, captured in connection.execute("""SELECT home, away, updated_at, captured_at FROM quotes
            WHERE game_id=? AND book=? ORDER BY captured_at DESC""", (bet["game_id"], REFERENCE)):
        moment, updated = instant(captured), instant(updated)
        if moment >= start:
            continue
        if moment <= instant(bet["placed_at"]) or start - moment > CLOSING_WINDOW or start - updated > CLOSING_WINDOW:
            return None
        try:
            return fair_probabilities(price_home, price_away)[0 if bet["selection"] == home else 1]
        except ValueError:
            return None
    return None


def interval(values) -> dict | None:
    if not values:
        return None
    mean = sum(values) / len(values)
    if len(values) < 2:
        return {"mean": mean, "low": None, "high": None}
    margin = 1.96 * sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1) / len(values))
    return {"mean": mean, "low": mean - margin, "high": mean + margin}


def conclusion(settled: int, clv: dict | None, clv_count: int) -> dict:
    if clv_count < FIRST_CHECK:
        return {"code": "attente", "text": f"Trop tôt pour conclure : {clv_count} cote(s) de clôture sur {FIRST_CHECK} pour le premier bilan. Aucun argent réel."}
    if clv["high"] < 0 or (settled >= FINAL_CHECK and clv["low"] <= 0):
        return {"code": "stop", "text": "Pas d'avantage démontré : arrête cette stratégie."}
    if settled < FINAL_CHECK:
        return {"code": "attente", "text": f"Le test continue jusqu'à {FINAL_CHECK} paris réglés. Aucun argent réel."}
    return {"code": "avantage", "text": "Avantage probable sur la cote de clôture. Ce n'est pas une garantie de gain."}


def journal(connection, now) -> dict:
    connection.row_factory = sqlite3.Row
    bets = [dict(row) for row in connection.execute("SELECT * FROM bets ORDER BY placed_at DESC, bet_id DESC")]
    connection.row_factory = None
    with closing(sqlite3.connect(DATABASE_PATH, timeout=15)) as games_db:
        for bet in bets:
            row = games_db.execute("SELECT home_team, away_team, start_time, home_points, away_points FROM games WHERE game_id=?",
                                   (bet["game_id"],)).fetchone()
            bet.update(match=bet["game_id"], start_time=None, outcome="en attente", profit=None, clv=None)
            placed = instant(bet["placed_at"])
            if row is None:
                if now - placed > POSTPONED_AFTER:
                    bet["outcome"] = "annulé"
                continue
            home, away, start, home_points, away_points = row
            bet.update(match=f"{away} - {home}", start_time=start)
            tipoff = instant(start)
            # Match déplacé ou jamais joué : le pari ne compte pas dans le bilan.
            if tipoff and tipoff - placed > POSTPONED_AFTER:
                bet["outcome"] = "annulé"
                continue
            if home_points is None or away_points is None:
                if tipoff and now - tipoff > POSTPONED_AFTER:
                    bet["outcome"] = "annulé"
                continue
            won = bet["selection"] == (home if home_points > away_points else away)
            fair = closing_probability(connection, bet, home, tipoff) if tipoff else None
            bet.update(outcome="gagné" if won else "perdu", profit=bet["odds"] - 1 if won else -1.0,
                       clv=bet["odds"] * fair - 1 if fair else None)
    summaries = {}
    for origin in ("auto", "manuel"):
        settled = [bet for bet in bets if bet["origin"] == origin and bet["profit"] is not None]
        clv_values = [bet["clv"] for bet in settled if bet["clv"] is not None]
        clv = interval(clv_values)
        summaries[origin] = {
            "count": sum(bet["origin"] == origin for bet in bets), "settled": len(settled),
            "won": sum(bet["profit"] > 0 for bet in settled), "profit": sum(bet["profit"] for bet in settled),
            "roi": interval([bet["profit"] for bet in settled]), "clv": clv, "clv_count": len(clv_values),
            "conclusion": conclusion(len(settled), clv, len(clv_values))}
    return {"bets": bets[:200], "summaries": summaries}


def dashboard(now=None) -> dict:
    now = now or datetime.now(timezone.utc)
    with closing(connect()) as connection:
        state = get_state(connection)
        return {"games": opportunities(connection, now), **journal(connection, now),
                "sync": {"has_key": api_key() is not None, "last_success": state.get("last_success"),
                         "remaining": state.get("remaining"), "message": state.get("message")},
                "rules": {"min_edge": MIN_EDGE, "max_odds": MAX_ODDS, "first_check": FIRST_CHECK, "final_check": FINAL_CHECK}}


def check_bet(game_id: str, side: str, odds: float, reference_home: float, reference_away: float, now=None) -> dict:
    now = now or datetime.now(timezone.utc)
    game = upcoming_games(now).get(game_id)
    if game is None:
        raise ValueError("Ce match a commencé ou n'est pas dans les prochaines 24 h.")
    if side not in ("home", "away"):
        raise ValueError("Équipe inconnue.")
    if not all(map(valid_odds, (odds, reference_home, reference_away))):
        raise ValueError("Chaque cote doit être un nombre supérieur à 1.")
    probability = fair_probabilities(reference_home, reference_away)[0 if side == "home" else 1]
    return {"game_id": game_id, "selection": game[side], "odds": odds, "fair_probability": probability, **verdict(odds, probability)}


def add_manual_bet(book: str, **values) -> dict:
    now = datetime.now(timezone.utc)
    result = check_bet(**values, now=now)
    if result["code"] != "oui":
        raise ValueError("Ce pari ne respecte pas la règle du test : " + result["text"])
    with closing(connect()) as connection, connection:
        inserted = connection.execute("""INSERT OR IGNORE INTO bets
            (game_id, selection, book, odds, fair_probability, origin, placed_at) VALUES (?, ?, ?, ?, ?, 'manuel', ?)""",
            (result["game_id"], result["selection"], book, result["odds"], result["fair_probability"], now.isoformat())).rowcount
    if not inserted:
        raise ValueError("Un pari manuel existe déjà sur ce match.")
    return result
