from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import aiomysql


@dataclass
class MySqlClientManager:
    host: str
    port: int
    database: str
    username: str
    password: str
    connect_timeout: int = 10

    @classmethod
    def from_env(
        cls,
        host_env: str = "WEEKLY_REPORT_MYSQL_HOST",
        port_env: str = "WEEKLY_REPORT_MYSQL_PORT",
        database_env: str = "WEEKLY_REPORT_MYSQL_DATABASE",
        username_env: str = "WEEKLY_REPORT_MYSQL_USERNAME",
        password_env: str = "WEEKLY_REPORT_MYSQL_PASSWORD",
        connect_timeout_env: str = "WEEKLY_REPORT_MYSQL_CONNECT_TIMEOUT",
    ) -> "MySqlClientManager":
        host = os.getenv(host_env)
        port = os.getenv(port_env, "3306")
        database = os.getenv(database_env)
        username = os.getenv(username_env)
        password = os.getenv(password_env)

        missing = [
            name
            for name, value in [
                (host_env, host),
                (database_env, database),
                (username_env, username),
                (password_env, password),
            ]
            if not value
        ]
        if missing:
            raise ValueError(f"Missing required env vars: {', '.join(missing)}")

        try:
            port_value = int(port)
        except ValueError as exc:
            raise ValueError(f"Invalid {port_env} value '{port}', expected int") from exc

        timeout_raw = os.getenv(connect_timeout_env, "10")
        try:
            timeout = int(timeout_raw)
        except ValueError as exc:
            raise ValueError(
                f"Invalid {connect_timeout_env} value '{timeout_raw}', expected int"
            ) from exc

        return cls(
            host=host,
            port=port_value,
            database=database,
            username=username,
            password=password,
            connect_timeout=timeout,
        )

    async def connect(self) -> aiomysql.Connection:
        return await aiomysql.connect(
            host=self.host,
            port=self.port,
            user=self.username,
            password=self.password,
            db=self.database,
            connect_timeout=self.connect_timeout,
            autocommit=True,
        )

    async def __aenter__(self) -> aiomysql.Connection:
        return await self.connect()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: Any | None,
    ) -> None:
        return None
