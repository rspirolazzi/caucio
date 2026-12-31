"""One pool for each file used up the connections of PostgreSQL with a few orders per second."""

from __future__ import annotations

from tests.node_helpers import MEDUSA_SRC


def test_there_is_only_one_pool() -> None:
    found = [
        path.relative_to(MEDUSA_SRC).as_posix()
        for path in MEDUSA_SRC.rglob("*.ts")
        if "new Pool(" in path.read_text(encoding="utf-8")
    ]
    assert found == ["lib/pool.ts"]
