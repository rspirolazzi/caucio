from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from admin_api.core.config import Settings

KEY = Fernet.generate_key().decode()
PRODUCTION = {
    "app_env": "production",
    "auth_mode": "session",
    "admin_panel_base_url": "https://admin.example.com",
    "operator_mfa_encryption_key": KEY,
}


def load(**changes) -> Settings:
    return Settings(_env_file=None, database_url="sqlite://", **{**PRODUCTION, **changes})


def test_production() -> None:
    settings = load()
    assert settings.admin_panel_uses_https
    assert settings.admin_panel_origin == "https://admin.example.com"


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"auth_mode": "dev", "dev_bearer_token": "t"}, "AUTH_MODE=dev is only allowed"),
        ({"admin_panel_base_url": "http://admin.example.com"}, "must be https"),
        ({"admin_panel_base_url": ""}, "must be https"),
        (
            {"user_panel_host": "app.example.com", "user_panel_base_url": "http://app.example.com"},
            "USER_PANEL_BASE_URL must be https",
        ),
        ({"operator_mfa_encryption_key": ""}, "OPERATOR_MFA_ENCRYPTION_KEY is required"),
        ({"operator_mfa_encryption_key": f"{KEY},CHANGE_ME"}, "has an invalid key"),
        ({"auth_mode": "oidc"}, "auth_mode"),
        ({"app_env": "staging", "auth_mode": "dev", "dev_bearer_token": "t"}, "APP_ENV=local"),
    ],
)
def test_what_does_not_start(changes, message: str) -> None:
    with pytest.raises(ValidationError, match=message) as error:
        load(**changes)
    assert KEY not in str(error.value)


def test_user_panel_address() -> None:
    assert load().user_panel_origin == ""
    assert load(user_panel_host="app.example.com").user_panel_origin == "https://app.example.com"
    local = {"app_env": "local", "user_panel_host": "app.localhost"}
    settings = load(**local, user_panel_base_url="http://app.localhost:28080/")
    assert settings.user_panel_origin == "http://app.localhost:28080"


def test_local() -> None:
    settings = load(
        app_env="local",
        auth_mode="dev",
        dev_bearer_token="t",
        admin_panel_base_url="http://admin.localhost:8080/",
        operator_mfa_encryption_key=None,
    )
    assert not settings.admin_panel_uses_https
    assert settings.admin_panel_origin == "http://admin.localhost:8080"
    with pytest.raises(ValidationError, match="DEV_BEARER_TOKEN is required"):
        load(app_env="local", auth_mode="dev", dev_bearer_token=None)


@pytest.mark.parametrize("name", ["channel_sandbox_rappi_url", "channel_sandbox_pedidosya_url"])
def test_simulator_only_outside_production(name: str) -> None:
    simulator = {name: "http://channel-simulator:8000"}
    with pytest.raises(ValidationError, match=f"{name.upper()} is not allowed"):
        load(**simulator)
    with pytest.raises(ValidationError, match="is not allowed"):
        load(app_env="Production", **simulator)
    assert getattr(load(app_env="local", **simulator), name) == simulator[name]


def test_time_to_answer() -> None:
    settings = load()
    assert (settings.rappi_answer_minutes, settings.pedidosya_answer_minutes) == (4, 0)
    with pytest.raises(ValidationError, match="rappi_answer_minutes"):
        load(rappi_answer_minutes=-1)
