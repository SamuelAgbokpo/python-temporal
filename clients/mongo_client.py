from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from pymongo import MongoClient


@dataclass
class MongoClientManager:
    uri: str
    database: str | None = None
    connect_timeout_ms: int = 1000000

    _client: MongoClient | None = None

    @classmethod
    def from_env(
        cls,
        uri_env: str = "WEEKLY_REPORT_MONGODB_URI",
        database_env: str = "WEEKLY_REPORT_MONGODB_DATABASE",
        connect_timeout_env: str = "MONGO_CONNECT_TIMEOUT_MS",
    ) -> "MongoClientManager":
        uri = os.getenv(uri_env)
        if not uri:
            raise ValueError(f"Missing required env var: {uri_env}")

        database = os.getenv(database_env)
        timeout_raw = os.getenv(connect_timeout_env, "1000000")
        try:
            timeout = int(timeout_raw)
        except ValueError as exc:
            raise ValueError(
                f"Invalid {connect_timeout_env} value '{timeout_raw}', expected int"
            ) from exc

        return cls(uri=uri, database=database, connect_timeout_ms=timeout)

    def connect(self) -> MongoClient:
        if self._client is None:
            self._client = MongoClient(
                self.uri,
                connectTimeoutMS=self.connect_timeout_ms,
            )
        return self._client

    def get_database(self):
        if not self.database:
            raise ValueError("Mongo database name is not set.")
        return self.connect()[self.database]

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self) -> "MongoClientManager":
        self.connect()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: Any | None,
    ) -> None:
        self.close()
