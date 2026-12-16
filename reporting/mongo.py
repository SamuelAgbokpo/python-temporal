from collections.abc import Iterator
from contextlib import contextmanager
import time

from pymongo import MongoClient
from pymongo.collection import Collection
from pymongo.errors import ConfigurationError, PyMongoError

from .config import Settings


@contextmanager
def mongo_collection(settings: Settings) -> Iterator[Collection]:
    candidate_uris = [settings.mongo_uri]
    if settings.mongo_direct_uri and settings.mongo_direct_uri != settings.mongo_uri:
        candidate_uris.append(settings.mongo_direct_uri)

    client = None
    connection_errors: list[str] = []

    for attempt in range(1, settings.mongo_connect_retries + 1):
        for uri in candidate_uris:
            try:
                # Report aggregations can run for several minutes; disable socket read timeout.
                client = MongoClient(
                    uri,
                    tz_aware=True,
                    timeoutMS=None,
                    serverSelectionTimeoutMS=settings.mongo_timeout_ms,
                    connectTimeoutMS=settings.mongo_timeout_ms,
                    socketTimeoutMS=None,
                    retryReads=True,
                    retryWrites=True,
                    maxIdleTimeMS=300000,
                    heartbeatFrequencyMS=10000,
                )
                client.admin.command("ping")
                break
            except (ConfigurationError, PyMongoError) as exc:
                connection_errors.append(
                    f"attempt={attempt} host={uri.split('@')[-1]} -> {exc}"
                )
                if client is not None:
                    client.close()
                client = None

        if client is not None:
            break

        if attempt < settings.mongo_connect_retries:
            time.sleep(settings.mongo_retry_delay_seconds)

    if client is None:
        error_text = " | ".join(connection_errors)
        raise RuntimeError(
            "MongoDB connection failed. If your network blocks SRV DNS lookups, add "
            "MONGO_DIRECT_URI (mongodb://...) in .env and retry. "
            f"Details: {error_text}"
        )

    try:
        yield client[settings.mongo_db][settings.mongo_collection]
    finally:
        client.close()
