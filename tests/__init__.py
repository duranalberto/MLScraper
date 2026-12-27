"""Offline test suite.

Importing this package pins persistence to a throwaway in-memory SQLite database
before any test module loads. Without it, code that falls back to
``get_persistence_backend()`` would use the ``DB_*`` settings of the Dev Container
and write test rows into the real MariaDB database.

It also refuses Python connections beyond this machine, so no test can reach a
store, the operational database or Telegram. A real Playwright browser is a
separate process that this does not cover.
"""

import os
import socket
from typing import Any

os.environ["PERSISTENCE_BACKEND"] = "sqlite"
os.environ["SQLITE_DB_PATH"] = ":memory:"


def _refuse_outside_connections() -> None:
    """Make every connection beyond this machine fail.

    Building a Liverpool ``page`` or ``query`` job posts to the live store, so a
    test that forgets to fake it must fail instead of contacting the store.
    """

    def guard(original: Any) -> Any:
        def connect(self: socket.socket, address: Any) -> Any:
            if self.family != socket.AF_UNIX and address[0] not in _LOOPBACK:
                raise OSError(f"tests must not reach the network: {address!r}")
            return original(self, address)

        return connect

    resolve = socket.getaddrinfo

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host not in _LOOPBACK:
            raise OSError(f"tests must not reach the network: {host!r}")
        return resolve(host, *args, **kwargs)

    setattr(socket.socket, "connect", guard(socket.socket.connect))
    setattr(socket.socket, "connect_ex", guard(socket.socket.connect_ex))
    setattr(socket, "getaddrinfo", getaddrinfo)


_LOOPBACK = (None, "localhost", "127.0.0.1", "::1")
_refuse_outside_connections()
