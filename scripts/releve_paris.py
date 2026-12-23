"""Relève les cotes si c'est l'heure, tient le journal fictif et écrit data/paris.json."""

from contextlib import closing
from datetime import datetime, timedelta, timezone

from app import value
from app.pick_journal import instant, write_json

SILENCE = timedelta(hours=16)  # la pause de la journée dure environ 12 h


def main() -> None:
    now = datetime.now(timezone.utc)
    message = value.sync(now=now)
    print(message)
    with closing(value.connect()) as connection, connection:
        value.prune(connection, now)
        last = instant(value.get_state(connection).get("last_success"))
    write_json(value.PAPER_PATH.with_name("paris.json"), value.dashboard(now))
    # Un échec isolé se répare seul ; un silence prolongé un jour de match déclenche l'alerte.
    if value.api_key() is None or (value.upcoming_games(now) and (last is None or now - last > SILENCE)):
        raise SystemExit(f"Relevé en panne : {message}")


if __name__ == "__main__":
    main()
