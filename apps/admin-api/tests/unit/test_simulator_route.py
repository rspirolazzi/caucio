from __future__ import annotations

import yaml

from admin_api.core.config import get_settings
from admin_api.workers import celery_app


def test_the_page_is_published_only_with_the_simulator(tmp_path, monkeypatch) -> None:
    def publish(**values: str) -> list[str]:
        settings = get_settings().model_copy(
            update={"traefik_dynamic_dir": str(tmp_path), **values}
        )
        monkeypatch.setattr(celery_app, "settings", settings)
        celery_app.publish_simulator()
        return [path.name for path in tmp_path.iterdir()]

    assert publish() == []
    for name in ("channel_sandbox_rappi_url", "channel_sandbox_pedidosya_url"):
        assert publish(**{name: "http://channel-simulator:8000"}) == ["channel-simulator.yaml"]
        document = yaml.safe_load((tmp_path / "channel-simulator.yaml").read_text("utf-8"))["http"]
        router = document["routers"]["channel-simulator"]
        assert router["rule"] == "Host(`simulator.localhost`)"
        [server] = document["services"][router["service"]]["loadBalancer"]["servers"]
        assert server == {"url": "http://channel-simulator:8000"}
        # A platform that stops using it does not leave it published.
        assert publish() == []
