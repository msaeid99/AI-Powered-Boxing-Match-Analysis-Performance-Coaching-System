"""Connection to Valkey, which holds the waiting jobs."""

import redis

import config

client = redis.Redis.from_url(
    config.VALKEY_URL, socket_connect_timeout=3, socket_timeout=3
)


def check() -> None:
    """Raises an error if Valkey cannot be reached."""
    client.ping()
