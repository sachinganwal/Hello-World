"""Programmatic (TOTP-based) Dhan access-token generation.

Docs: https://dhanhq.co/docs/v2/authentication/

Manual tokens generated on web.dhan.co expire every 24h and require a
browser login to renew. This flow lets a long-running server mint its own
token the same way, using the account's PIN + a TOTP secret, so the
dashboard can run unattended.

Setup (one-time, on web.dhan.co):
    Profile > DhanHQ Trading APIs > Setup TOTP > confirm via OTP >
    scan/copy the TOTP secret into DHAN_TOTP_SECRET.

DHAN_PIN + DHAN_TOTP_SECRET together are equivalent to a trading password.
Treat the .env file holding them like a credential vault: never commit it,
restrict its file permissions, and prefer an actual secrets manager if
deploying to a shared or cloud host.
"""

from __future__ import annotations

import datetime
import time

import httpx
import pyotp

AUTH_URL = "https://auth.dhan.co/app/generateAccessToken"


class DhanAuthError(RuntimeError):
    pass


class TokenManager:
    # Refresh well before Dhan's 24h expiry so a slow poll tick never runs
    # into an expired token mid-request.
    REFRESH_MARGIN_SECONDS = 3 * 3600

    def __init__(self, client_id: str, pin: str, totp_secret: str):
        if not (client_id and pin and totp_secret):
            raise DhanAuthError(
                "DHAN_USE_TOTP_AUTH is enabled but DHAN_CLIENT_ID / DHAN_PIN / "
                "DHAN_TOTP_SECRET are not all set."
            )
        self.client_id = client_id
        self.pin = pin
        self._totp = pyotp.TOTP(totp_secret)
        self._token: str | None = None
        self._expiry_ts: float = 0.0

    def get_token(self) -> str:
        if self._token is None or time.time() > self._expiry_ts - self.REFRESH_MARGIN_SECONDS:
            self._refresh()
        return self._token

    def _refresh(self) -> None:
        code = self._totp.now()
        resp = httpx.post(
            AUTH_URL,
            params={"dhanClientId": self.client_id, "pin": self.pin, "totp": code},
            timeout=10.0,
        )
        if resp.status_code != 200:
            raise DhanAuthError(f"Dhan TOTP auth failed ({resp.status_code}): {resp.text}")
        data = resp.json()
        token = data.get("accessToken")
        if not token:
            raise DhanAuthError(f"Dhan TOTP auth response missing accessToken: {data}")
        self._token = token
        self._expiry_ts = _parse_expiry(data.get("expiryTime")) or (time.time() + 24 * 3600)


def _parse_expiry(value) -> float | None:
    if not value:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
