"""Login for the /admin panel: one user and password from the environment, and a signed cookie.

The cookie holds an expiry and an HMAC of it. The HMAC key is ADMIN_SESSION_SECRET (random, set
on the server) or, without it, random per process (a restart logs you out). The signed message
also carries a hash of the user and password, so changing either one ends every open session.
"""

import hashlib
import hmac
import secrets
import time
from collections.abc import Callable

SESSION_COOKIE = "acelera_admin"
SESSION_DAYS = 7
SESSION_SECONDS = SESSION_DAYS * 24 * 60 * 60


class AdminAuth:
    def __init__(
        self,
        user: str,
        password: str,
        secret: str = "",
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._user = user
        self._password = password
        self._key = secret.encode() if secret else secrets.token_bytes(32)
        self._clock = clock
        self._credentials = hashlib.sha256(f"{user}\0{password}".encode()).hexdigest()

    @property
    def enabled(self) -> bool:
        """Without both a user and a password the panel does not exist."""
        return bool(self._user and self._password)

    def credentials_match(self, user: str, password: str) -> bool:
        # Both comparisons always run, so the time does not tell which one failed.
        user_ok = secrets.compare_digest(user.encode(), self._user.encode())
        password_ok = secrets.compare_digest(password.encode(), self._password.encode())
        return self.enabled and user_ok and password_ok

    def new_session(self) -> str:
        expires = int(self._clock()) + SESSION_SECONDS
        return f"{expires}.{self._sign(expires)}"

    def session_valid(self, token: str | None) -> bool:
        if not self.enabled or not token:
            return False
        expires, _, signature = token.partition(".")
        if not expires.isdigit() or int(expires) < self._clock():
            return False
        return secrets.compare_digest(signature, self._sign(int(expires)))

    def _sign(self, expires: int) -> str:
        message = f"{expires}.{self._credentials}".encode()
        return hmac.new(self._key, message, hashlib.sha256).hexdigest()
