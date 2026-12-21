"""Local NBA Picks web application with built-in live data refresh."""

from __future__ import annotations

import asyncio
import logging
import subprocess
import sys
from contextlib import asynccontextmanager, closing, suppress
from pathlib import Path
import json

from fastapi import FastAPI
from fastapi import HTTPException
from fastapi import Body
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.database import DATABASE_PATH
from app.pick_journal import PICK_PUBLICATION_WINDOW, active_pick, instant
from app.strategy import load_strategy, total_reference_options
from datetime import datetime, timedelta, timezone
from math import erf, sqrt
from random import gauss
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
LOG = logging.getLogger("nba_picks.refresh")
LIVE_REFRESH_SECONDS = 30
# Rebuild schedules and model picks while the dashboard is open. The
# live scoreboard itself is refreshed much more frequently below.
FULL_REFRESH_SECONDS = 6 * 60 * 60
PREGAME_SOURCES_REFRESH_SECONDS = 15 * 60


def run_script(module: str, *arguments: str) -> None:
    """Run an existing project updater without blocking FastAPI's event loop."""
    command = [sys.executable, "-m", module, *arguments]
    completed = subprocess.run(
        command,
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=15 * 60,
        check=False,
    )
    if completed.returncode:
        message = (completed.stderr or completed.stdout).strip()
        raise RuntimeError(f"{module} a échoué ({completed.returncode}) : {message[-600:]}")
    if completed.stdout.strip():
        LOG.info("%s : %s", module, completed.stdout.strip().splitlines()[-1])


async def refresh_loop() -> None:
    """Keep local files current for as long as this local server is running.

    No Windows/ChatGPT scheduled task is needed: closing the app stops the
    worker, and opening it starts an immediate refresh again.
    """
    last_full_refresh = 0.0
    last_pregame_refresh = 0.0
    loop = asyncio.get_running_loop()
    while True:
        now = loop.time()
        is_full_refresh = now - last_full_refresh >= FULL_REFRESH_SECONDS
        try:
            if is_full_refresh:
                # The daily updater also fetches the current season, rebuilds
                # picks, and takes a first live snapshot.
                # Mark the attempt before the request: an offline provider must
                # not cause a new expensive full refresh every 30 seconds.
                last_full_refresh = now
                last_pregame_refresh = now
                await asyncio.to_thread(run_script, "scripts.daily_update")
            else:
                refresh_sources = now - last_pregame_refresh >= PREGAME_SOURCES_REFRESH_SECONDS
                if refresh_sources:
                    last_pregame_refresh = now
                arguments = ("--pregame-sources",) if refresh_sources else ()
                await asyncio.to_thread(run_script, "scripts.live_refresh", *arguments)
        except Exception as error:  # A temporary provider outage must not stop the site.
            LOG.warning("Actualisation automatique indisponible : %s", error)
            # Scores can still become fresh when only the full schedule source
            # is unavailable.
            if is_full_refresh:
                with suppress(Exception):
                    await asyncio.to_thread(run_script, "scripts.live_refresh")
        await asyncio.sleep(LIVE_REFRESH_SECONDS)


@asynccontextmanager
async def lifespan(_: FastAPI):
    worker = asyncio.create_task(refresh_loop(), name="nba-picks-auto-refresh")
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


app = FastAPI(title="NBA Picks 2026-2027", version="0.3.0", lifespan=lifespan)
TEMPLATE_PATH = Path(__file__).parent / "templates" / "index.html"
COMBOS_TEMPLATE_PATH = Path(__file__).parent / "templates" / "combos.html"
STATIC_PATH = Path(__file__).parent / "static"
PICKS_PATH = Path(__file__).resolve().parents[1] / "data" / "picks.json"
LINES_PATH = Path(__file__).resolve().parents[1] / "data" / "line_movement.json"
LIVE_PATH = Path(__file__).resolve().parents[1] / "data" / "live.json"

app.mount("/static", StaticFiles(directory=STATIC_PATH), name="static")


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    """Serve the daily NBA dashboard."""
    return TEMPLATE_PATH.read_text(encoding="utf-8")


@app.get("/combos", response_class=HTMLResponse)
def combos_page() -> str:
    """Serve the combos page."""
    return COMBOS_TEMPLATE_PATH.read_text(encoding="utf-8")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "stage": "nba-daily-board-v4"}


@app.get("/api/picks")
def picks() -> dict:
    """Return the full NBA slate and the models' latest pregame picks."""
    from app.pick_journal import current_quote, journal_connection

    now = datetime.now(timezone.utc)
    today = now.astimezone(ZoneInfo("America/New_York")).date()
    yesterday = (today - timedelta(days=1)).isoformat()
    dates = [(today + timedelta(days=offset)).isoformat() for offset in range(8)]
    payload = json.loads(PICKS_PATH.read_text(encoding="utf-8")) if PICKS_PATH.exists() else {}
    latest = {p["game_id"]: p for p in payload.get("picks", []) if p.get("model") == "daily_strategy"}
    with closing(journal_connection()) as connection:
        rows = connection.execute("""
            SELECT g.game_id, g.game_date, g.start_time, g.home_team, g.away_team,
                   g.home_points, g.away_points, l.status_state, p.payload
            FROM games g
            LEFT JOIN live_game_snapshots l ON l.game_id = g.game_id
            LEFT JOIN published_picks p ON p.game_id = g.game_id AND p.market = 'daily_board'
            WHERE g.season = '2027' AND g.season_type = 'regular'
              AND g.game_date BETWEEN ? AND ?
            ORDER BY g.game_date, g.start_time, g.game_id
        """, (yesterday, dates[-1])).fetchall()

    games = []
    for game_id, game_date, start, home_team, away_team, home_points, away_points, state, archived in rows:
        state = (state or "").lower()
        final = home_points is not None and away_points is not None
        if final:
            status = "Terminé"
        elif state == "post":
            status = "Score final en attente"
        elif state in {"live", "in", "in_progress"}:
            status = "En cours"
        elif start and not active_pick({"start_time": start}, now):
            status = "Coup d’envoi passé"
        else:
            status = None

        starts_at = instant(start)
        outside_window = status is None and starts_at is not None and starts_at > now + PICK_PUBLICATION_WINDOW
        is_history = game_date == yesterday
        prediction = latest.get(game_id) if (not is_history and status is None and not outside_window) else None
        if (status or is_history) and archived:
            candidate = json.loads(archived)
            if candidate.get("model") == "daily_strategy":
                prediction = candidate
        game = {**(prediction or {}), "game_id": game_id, "date": game_date,
                "start_time": start, "home_team": home_team, "away_team": away_team, "status": status,
                "outside_window": outside_window}
        if outside_window and status is None and not is_history:
            game["pick"] = None
            game["pick_probability"] = None
            game["total"] = None
            game["moneyline_quote"] = None
            game["no_bet_reason"] = "Aucun pari proposé à plus de 24h du coup d'envoi."

        if final:
            game["final_score"] = {"home": home_points, "away": away_points}
            game["home_score"] = home_points
            game["away_score"] = away_points
            game["actual_total"] = home_points + away_points
            game["actual_winner"] = home_team if home_points > away_points else (away_team if away_points > home_points else None)
            game["is_final"] = True
        else:
            game["home_score"] = home_points
            game["away_score"] = away_points
            game["is_final"] = False
        if prediction:
            total = dict(game["total"])
            reference = total.get("reference") or {}
            if not total.get("references") and "line" in reference and "residual_std" in total:
                base_line = reference.get("base_line", reference["line"])
                total["references"] = total_reference_options(total["projection"], total["residual_std"], base_line)
            quote = total.get("market_signal")
            if status is None and quote and not current_quote(quote, now):
                reference = total["reference"]
                total.update(market_signal=None, display_pick=reference["selection"], is_book_line=False,
                             pick_line=reference["line"], pick_probability=reference["probability"])
            if status is None and not current_quote(game.get("moneyline_quote") or {}, now):
                game["moneyline_quote"] = None
            game["total"] = total
        games.append(game)

    games.sort(key=lambda game: (game["date"], -(game.get("pick_probability") if isinstance(game.get("pick_probability"), (int, float)) else -1)))
    strategy = load_strategy()

    safe_combos = {}
    for day in dates:
        day_games = [game for game in games if game["date"] == day]
        tickets = _combo_tickets(day_games)
        for ticket in tickets:
            safe_combos.setdefault(day, {})[ticket["key"]] = ticket

    return {
        "today": dates[0], "yesterday": yesterday, "dates": [yesterday, *dates],
        "games": games, "generated_at": payload.get("generated_at"),
        "safe_combos": safe_combos,
        "backtest": {"winner": strategy["winner"].get("baseline"),
                     "total": strategy["total"].get("adjusted_test") or strategy["total"].get("test"),
                     "totals_by_margin": strategy["total"].get("tests_by_margin")},
    }


@app.get("/api/calendar")
def calendar() -> dict:
    """Return every scheduled regular-season game kept in the local database."""
    import sqlite3

    with sqlite3.connect(DATABASE_PATH) as connection:
        rows = connection.execute(
            """SELECT game_id, game_date, start_time, home_team, away_team, home_points, away_points
               FROM games WHERE season = '2027' AND season_type = 'regular'
               ORDER BY game_date, start_time, game_id"""
        ).fetchall()
    return {"games": [{"game_id": row[0], "date": row[1], "start_time": row[2], "home_team": row[3], "away_team": row[4], "home_points": row[5], "away_points": row[6]} for row in rows]}


@app.get("/api/results")
def results(dates: str = "") -> dict:
    """Return final scores/status for games on requested dates (YYYY-MM-DD, comma-separated)."""
    import sqlite3

    wanted = [d.strip() for d in dates.split(",") if d.strip()]
    if not wanted:
        return {"games": []}
    wanted = wanted[:31]
    placeholders = ",".join("?" for _ in wanted)
    with sqlite3.connect(DATABASE_PATH) as connection:
        rows = connection.execute(
            f"""SELECT g.game_id, g.game_date, g.start_time, g.home_team, g.away_team,
                        g.home_points, g.away_points, l.status_state
                 FROM games g
                 LEFT JOIN live_game_snapshots l ON l.game_id = g.game_id
                 WHERE g.season = '2027' AND g.season_type = 'regular'
                   AND g.game_date IN ({placeholders})
                 ORDER BY g.game_date, g.start_time, g.game_id""",
            wanted,
        ).fetchall()
    games = []
    for game_id, game_date, start, home_team, away_team, home_points, away_points, state in rows:
        state = (state or "").lower()
        final = home_points is not None and away_points is not None
        if final:
            status = "Terminé"
        elif state == "post":
            status = "Score final en attente"
        elif state in {"live", "in", "in_progress"}:
            status = "En cours"
        else:
            status = "À venir"
        item = {
            "game_id": game_id,
            "date": game_date,
            "start_time": start,
            "home_team": home_team,
            "away_team": away_team,
            "home_score": home_points,
            "away_score": away_points,
            "status": status,
            "is_final": final,
        }
        if final:
            item["actual_total"] = home_points + away_points
            item["actual_winner"] = home_team if home_points > away_points else (away_team if away_points > home_points else None)
            item["final_score"] = {"home": home_points, "away": away_points}
        games.append(item)
    return {"games": games}



@app.get("/api/lines")
def lines() -> dict:
    """Return the opening-to-latest movement of locally archived market lines."""
    if not LINES_PATH.exists():
        raise HTTPException(status_code=404, detail="Aucune ligne archivée pour le moment.")
    import json

    return json.loads(LINES_PATH.read_text(encoding="utf-8"))


@app.get("/api/live")
def live() -> dict:
    """Return pace-based notes for active games when fresh snapshots exist."""
    if not LIVE_PATH.exists():
        return {"games": []}
    import json

    payload = json.loads(LIVE_PATH.read_text(encoding="utf-8"))
    updated = instant(payload.get("updated_at"))
    if updated is None or not 0 <= (datetime.now(timezone.utc) - updated).total_seconds() <= 180:
        payload["games"] = []
    return payload


@app.get("/api/markets")
def markets() -> dict:
    """Return only markets that pass the project's data-quality policy."""
    if not PICKS_PATH.exists():
        raise HTTPException(status_code=404, detail="Le rapport Marché est en cours de préparation.")
    import json

    from scripts.build_market_report import main as market_report
    return market_report(persist=False)


@app.get("/api/journal")
def journal() -> dict:
    """Return settled/pending performance from archived pregame picks."""
    from app.pick_journal import journal_report

    return journal_report()


@app.get("/api/upcoming")
def upcoming() -> dict:
    """Return selectable unfinished games from the next two calendar days."""
    import sqlite3
    from datetime import date, timedelta

    start, end = date.today().isoformat(), (date.today() + timedelta(days=2)).isoformat()
    with sqlite3.connect(DATABASE_PATH) as connection:
        rows = connection.execute(
            """SELECT game_id, game_date, start_time, away_team, home_team FROM games
               WHERE season_type='regular' AND home_points IS NULL AND game_date >= ? AND game_date <= ?
               ORDER BY game_date, start_time, game_id""", (start, end)
        ).fetchall()
    return {"games": [{"game_id": r[0], "date": r[1], "start_time": r[2], "away_team": r[3], "home_team": r[4]} for r in rows if active_pick({"start_time": r[2]}, datetime.now(timezone.utc))]}


@app.post("/api/submitted-picks")
def submitted_picks(game_ids: list[str] = Body(..., embed=True)) -> dict:
    """Generate isolated model picks for explicitly selected future games."""
    if not game_ids or len(game_ids) > 20:
        raise HTTPException(status_code=400, detail="Choisis entre 1 et 20 matchs.")
    from datetime import date
    from scripts.generate_picks import main as generate

    return generate(date.today().isoformat(), len(game_ids), game_ids, None)


def _leg_status(game: dict) -> str:
    status = (game.get("status") or "").lower()
    if "termin" in status or "final" in status:
        return "done"
    if "en cours" in status:
        return "live"
    return "upcoming"


def _winner_leg(game: dict) -> dict | None:
    pick = game.get("pick")
    prob = game.get("pick_probability")
    if not pick or not isinstance(prob, (int, float)):
        return None
    st = _leg_status(game)
    return {
        "game_id": game["game_id"],
        "match": f"{game['away_team']} - {game['home_team']}",
        "pick": pick,
        "selection": pick,
        "market": "winner",
        "probability": float(prob),
        "start_time": game.get("start_time"),
        "status": st,
        "home_team": game.get("home_team"),
        "away_team": game.get("away_team"),
        "date": game.get("date"),
    }


def _total_leg(game: dict, margin: str = "10") -> dict | None:
    total = game.get("total") or {}
    refs = total.get("references") or {}
    ref = refs.get(margin) or refs.get("5") or refs.get("0") or total.get("reference")
    if not ref or not ref.get("selection") or not isinstance(ref.get("probability"), (int, float)):
        sel = total.get("display_pick")
        prob = total.get("pick_probability")
        line = total.get("pick_line") or (total.get("reference") or {}).get("line")
        if not sel or not isinstance(prob, (int, float)):
            return None
        ref = {"selection": sel, "probability": prob, "line": line, "direction": sel.split(" ")[0] if isinstance(sel, str) else None}
    st = _leg_status(game)
    selection = ref["selection"]
    return {
        "game_id": game["game_id"],
        "match": f"{game['away_team']} - {game['home_team']}",
        "pick": selection,
        "selection": selection,
        "market": "total",
        "line": ref.get("line"),
        "direction": ref.get("direction"),
        "probability": float(ref["probability"]),
        "start_time": game.get("start_time"),
        "status": st,
        "home_team": game.get("home_team"),
        "away_team": game.get("away_team"),
        "date": game.get("date"),
    }


def _rank_legs(legs: list[dict]) -> list[dict]:
    status_rank = {"upcoming": 0, "live": 1, "done": 2}
    return sorted(legs, key=lambda leg: (status_rank.get(leg.get("status"), 9), -leg.get("probability", 0), leg.get("start_time") or "", leg.get("game_id") or ""))


def _combo_tickets(day_games: list[dict]) -> list[dict]:
    winner_legs = [leg for game in day_games if (leg := _winner_leg(game))]
    total_legs = [leg for game in day_games if (leg := _total_leg(game))]
    pregame_winners = [leg for leg in winner_legs if leg["status"] == "upcoming"]
    ranked_winners = _rank_legs(pregame_winners) + [leg for leg in _rank_legs(winner_legs) if leg["status"] != "upcoming"]
    seen = set()
    winner_pool = []
    for leg in ranked_winners:
        k = (leg["game_id"], leg["market"])
        if k in seen:
            continue
        seen.add(k)
        winner_pool.append(leg)
    total_pool = _rank_legs(total_legs)

    tickets = []
    specs = [
        ("ultra_safe", "Ultra safe", "Les picks les plus sûrs disponibles.", 2),
        ("safe", "Safe", "3 picks solides (ou les meilleurs disponibles).", 3),
        ("equilibre", "Équilibré", "4 picks pour un ticket plus ambitieux.", 4),
    ]
    for key, label, note, size in specs:
        chosen = []
        used = set()
        for leg in winner_pool:
            if len(chosen) >= size:
                break
            k = (leg["game_id"], leg["market"])
            if k in used:
                continue
            chosen.append(leg)
            used.add(k)
        if len(chosen) < size:
            for leg in total_pool:
                if len(chosen) >= size:
                    break
                k = (leg["game_id"], leg["market"])
                game_key = leg["game_id"]
                if k in used or any(c["game_id"] == game_key for c in chosen):
                    continue
                chosen.append(leg)
                used.add(k)
        if len(chosen) < size:
            for leg in total_pool:
                if len(chosen) >= size:
                    break
                k = (leg["game_id"], leg["market"])
                if k in used:
                    continue
                chosen.append(leg)
                used.add(k)

        if len(chosen) < 1:
            continue
        combined = 1.0
        for leg in chosen:
            combined *= float(leg["probability"])
        reasons = []
        if any(leg.get("status") in {"live", "done"} for leg in chosen):
            reasons.append("started")
        if any(float(leg.get("probability", 0)) < 0.60 for leg in chosen):
            reasons.append("low_probability")
        if combined < 0.35:
            reasons.append("low_combined")
        if len(chosen) < size:
            reasons.append("incomplete")
        degraded = bool(reasons)
        warning = None
        if degraded:
            if "started" in reasons:
                warning = "Proposition forcée : certains matchs ont déjà démarré/terminé ou présentent un risque élevé. À titre indicatif uniquement."
            else:
                warning = "Proposition forcée : probabilités faibles / ticket incomplet. À titre indicatif uniquement."
        tickets.append({
            "key": key,
            "label": label,
            "note": note,
            "size": len(chosen),
            "requested_size": size,
            "legs": [{
                "game_id": leg["game_id"],
                "match": leg["match"],
                "pick": leg["pick"],
                "selection": leg.get("selection", leg["pick"]),
                "market": leg.get("market", "winner"),
                "line": leg.get("line"),
                "probability": leg["probability"],
                "start_time": leg.get("start_time"),
                "status": leg.get("status"),
                "home_team": leg.get("home_team"),
                "away_team": leg.get("away_team"),
                "date": leg.get("date"),
            } for leg in chosen],
            "combined_probability": combined,
            "estimated_decimal_odds": round(1 / combined, 2) if combined > 0 else None,
            "degraded": degraded,
            "warning": warning,
            "warning_reasons": reasons,
        })
    return tickets


@app.get("/api/combos")
def combos(day: str | None = None) -> dict:
    """Return several combo tickets with estimated odds for a given day."""
    payload = picks()
    target = day or payload["today"]
    day_games = [game for game in payload["games"] if game["date"] == target]
    tickets = _combo_tickets(day_games)
    return {
        "day": target,
        "dates": payload["dates"],
        "tickets": tickets,
        "has_degraded": any(t.get("degraded") for t in tickets),
        "disclaimer": "Probabilités et cotes estimées par le modèle (cote juste = 1/probabilité). Ce n'est pas une garantie ni une cote bookmaker réelle.",
    }


def _approx_margin(home_win_probability: float, scale: float = 11.5) -> float:
    # Approx inverse-CDF via Acklam-less simple Newton on erf relation.
    p = min(0.99, max(0.01, home_win_probability))
    # binary search for x where 0.5*(1+erf(x/sqrt(2))) = p
    lo, hi = -4.0, 4.0
    for _ in range(40):
        mid = (lo + hi) / 2
        val = 0.5 * (1 + erf(mid / sqrt(2)))
        if val < p:
            lo = mid
        else:
            hi = mid
    z = (lo + hi) / 2
    return z * scale


@app.get("/api/simulate/{game_id}")
def simulate_game(game_id: str, n: int = 3000) -> dict:
    """Simulate a game at team-score level using model projections."""
    from app.pick_journal import journal_connection

    n = max(500, min(n, 10000))
    payload = picks()
    game = next((item for item in payload["games"] if item["game_id"] == game_id), None)
    if game is None:
        raise HTTPException(status_code=404, detail="Match introuvable.")
    total = game.get("total") or {}
    projection = total.get("projection")
    spread = total.get("residual_std") or 12.0
    home_prob = game.get("home_win_probability")
    if projection is None or home_prob is None:
        raise HTTPException(status_code=400, detail="Simulation indisponible: projection manquante.")

    margin_mean = _approx_margin(float(home_prob), scale=11.5)
    home_mean = (float(projection) + margin_mean) / 2
    away_mean = (float(projection) - margin_mean) / 2
    # simulate correlated-ish team scores around means with total spread
    team_sd = max(6.0, float(spread) / sqrt(2))
    home_scores, away_scores = [], []
    for _ in range(n):
        hs = max(70, int(round(gauss(home_mean, team_sd))))
        aws = max(70, int(round(gauss(away_mean, team_sd))))
        home_scores.append(hs)
        away_scores.append(aws)

    def pct(values, q):
        s = sorted(values)
        i = min(len(s)-1, max(0, int(round((q/100)*(len(s)-1)))))
        return s[i]

    totals = [h+a for h, a in zip(home_scores, away_scores)]
    margins = [h-a for h, a in zip(home_scores, away_scores)]
    home_wins = sum(h > a for h, a in zip(home_scores, away_scores))
    away_wins = sum(a > h for h, a in zip(home_scores, away_scores))
    over_ref = (total.get("reference") or {}).get("line")
    over_prob = None
    if isinstance(over_ref, (int, float)):
        over_prob = sum(t > over_ref for t in totals) / n

    # most common score bands
    bands = {}
    for hs, aws in zip(home_scores, away_scores):
        key = f"{(hs//5)*5}-{(hs//5)*5+4} : {(aws//5)*5}-{(aws//5)*5+4}"
        bands[key] = bands.get(key, 0) + 1
    top_bands = sorted(bands.items(), key=lambda x: -x[1])[:5]

    return {
        "game_id": game_id,
        "match": f"{game['away_team']} - {game['home_team']}",
        "home_team": game["home_team"],
        "away_team": game["away_team"],
        "start_time": game.get("start_time"),
        "simulations": n,
        "projected_score": {
            "home": round(home_mean, 1),
            "away": round(away_mean, 1),
            "total": round(home_mean + away_mean, 1),
            "margin_home": round(margin_mean, 1),
        },
        "win_probability": {
            "home": home_wins / n,
            "away": away_wins / n,
            "model_home": home_prob,
        },
        "total": {
            "p10": pct(totals, 10), "p50": pct(totals, 50), "p90": pct(totals, 90),
            "model_projection": projection,
            "reference_line": over_ref,
            "over_probability_sim": over_prob,
        },
        "score_ranges": {
            "home": {"p10": pct(home_scores,10), "p50": pct(home_scores,50), "p90": pct(home_scores,90)},
            "away": {"p10": pct(away_scores,10), "p50": pct(away_scores,50), "p90": pct(away_scores,90)},
            "margin_home": {"p10": pct(margins,10), "p50": pct(margins,50), "p90": pct(margins,90)},
        },
        "most_likely_score_bands": [{"band": k, "probability": v / n} for k, v in top_bands],
        "players_note": "Projection des marqueurs individuels indisponible: le projet n'a pas de données joueurs/stats individuelles. Simulation faite au niveau équipe (score total/probabilités).",
    }
