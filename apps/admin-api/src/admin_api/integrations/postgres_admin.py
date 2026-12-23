from __future__ import annotations

import asyncio

import psycopg
from psycopg import sql

from admin_api.integrations.protocols import HealthResult, IntegrationError, SecretStore


class PostgresAdmin:
    def __init__(self, admin_dsn: str, secret_store: SecretStore) -> None:
        self._admin_dsn = admin_dsn
        self._secret_store = secret_store

    def _execute(self, statement: sql.SQL | sql.Composed, params: tuple | None = None) -> None:
        with psycopg.connect(self._admin_dsn, autocommit=True) as connection:
            with connection.cursor() as cursor:
                cursor.execute(statement, params)

    def _fetchone(self, statement: sql.SQL | sql.Composed, params: tuple | None = None):
        with psycopg.connect(self._admin_dsn, autocommit=True) as connection:
            with connection.cursor() as cursor:
                cursor.execute(statement, params)
                return cursor.fetchone()

    async def ensure_role(self, role_name: str, password_secret_ref: str) -> None:
        password = await self._secret_store.read(password_secret_ref)
        try:
            exists = await asyncio.to_thread(
                self._fetchone,
                sql.SQL("SELECT 1 FROM pg_roles WHERE rolname = %s"),
                (role_name,),
            )
            if exists is None:
                statement = sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(role_name), sql.Literal(password)
                )
            else:
                statement = sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(
                    sql.Identifier(role_name), sql.Literal(password)
                )
            await asyncio.to_thread(self._execute, statement)
        except psycopg.Error as exc:
            raise IntegrationError(
                "POSTGRES_ADMIN_ERROR", "Could not create the tenant database role"
            ) from exc

    async def ensure_database(self, database_name: str, owner_role: str) -> None:
        try:
            exists = await asyncio.to_thread(
                self._fetchone,
                sql.SQL("SELECT 1 FROM pg_database WHERE datname = %s"),
                (database_name,),
            )
            if exists is None:
                statement = sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(database_name), sql.Identifier(owner_role)
                )
            else:
                statement = sql.SQL("ALTER DATABASE {} OWNER TO {}").format(
                    sql.Identifier(database_name), sql.Identifier(owner_role)
                )
            await asyncio.to_thread(self._execute, statement)
        except psycopg.Error as exc:
            raise IntegrationError(
                "POSTGRES_ADMIN_ERROR", "Could not create the tenant database"
            ) from exc

    async def delete_database(self, database_name: str) -> None:
        try:
            await asyncio.to_thread(
                self._execute,
                sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(database_name)),
            )
        except psycopg.Error as exc:
            raise IntegrationError(
                "POSTGRES_ADMIN_ERROR", "Could not drop the tenant database"
            ) from exc

    async def delete_role(self, role_name: str) -> None:
        try:
            await asyncio.to_thread(
                self._execute,
                sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role_name)),
            )
        except psycopg.Error as exc:
            raise IntegrationError(
                "POSTGRES_ADMIN_ERROR", "Could not drop the tenant database role"
            ) from exc

    async def health(self) -> HealthResult:
        try:
            await asyncio.to_thread(self._fetchone, sql.SQL("SELECT 1"))
        except Exception:  # noqa: BLE001
            return HealthResult("postgres", False, error_code="POSTGRES_ADMIN_UNAVAILABLE")
        return HealthResult("postgres", True)
