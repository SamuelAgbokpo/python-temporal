from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import psycopg2
from psycopg2.extensions import connection as PgConnection


@dataclass
class PostgresClientManager:
    dsn: str
    connect_timeout: int = 10

    _connection: PgConnection | None = None

    @classmethod
    def from_env(
        cls,
        connect_timeout_env: str = "POSTGRES_CONNECT_TIMEOUT",
        host_env: str = "WEEKLY_REPORT_POSTGRES_HOST",
        port_env: str = "WEEKLY_REPORT_POSTGRES_PORT",
        database_env: str = "WEEKLY_REPORT_POSTGRES_DATABASE",
        username_env: str = "WEEKLY_REPORT_POSTGRES_USERNAME",
        password_env: str = "WEEKLY_REPORT_POSTGRES_PASSWORD",
    ) -> "PostgresClientManager":
        host = os.getenv(host_env)
        port = os.getenv(port_env)
        database = os.getenv(database_env)
        username = os.getenv(username_env)
        password = os.getenv(password_env)

        missing = [
            name
            for name, value in [
                (host_env, host),
                (port_env, port),
                (database_env, database),
                (username_env, username),
                (password_env, password),
            ]
            if not value
        ]
        if missing:
            raise ValueError(f"Missing required env vars: {', '.join(missing)}")

        dsn = (
            f"host={host} port={port} dbname={database} user={username} password={password}"
        )

        timeout_raw = os.getenv(connect_timeout_env, "10")
        try:
            timeout = int(timeout_raw)
        except ValueError as exc:
            raise ValueError(
                f"Invalid {connect_timeout_env} value '{timeout_raw}', expected int"
            ) from exc

        return cls(dsn=dsn, connect_timeout=timeout)

    def connect(self) -> PgConnection:
        if self._connection is None or self._connection.closed:
            self._connection = psycopg2.connect(
                self.dsn,
                connect_timeout=self.connect_timeout,
            )
        return self._connection

    def close(self) -> None:
        if self._connection is not None and not self._connection.closed:
            self._connection.close()

    def __enter__(self) -> "PostgresClientManager":
        self.connect()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: Any | None,
    ) -> None:
        self.close()
