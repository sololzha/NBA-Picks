"""Relève les cotes si c'est l'heure, tient le journal fictif et écrit data/paris.json."""

from contextlib import closing
from datetime import datetime, timezone

from app import value
from app.pick_journal import write_json


def main() -> None:
    now = datetime.now(timezone.utc)
    print(value.sync(now=now))
    with closing(value.connect()) as connection, connection:
        value.prune(connection, now)
    write_json(value.PAPER_PATH.with_name("paris.json"), value.dashboard(now))


if __name__ == "__main__":
    main()
