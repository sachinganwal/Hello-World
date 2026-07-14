"""Thin client for the DhanHQ v2 Option Chain API.

Docs: https://dhanhq.co/docs/v2/option-chain/
Rate limit: 1 request / 3 seconds across the option-chain endpoint family.
"""

from __future__ import annotations

import httpx

from . import config
from .dhan_auth import TokenManager


class DhanAPIError(RuntimeError):
    pass


class DhanClient:
    """Access token can be a static string (manually generated, expires in
    24h) or a TokenManager (auto-refreshes via TOTP). Headers are built
    fresh per request so a TokenManager-backed client always sends a
    current token even on a long-lived connection."""

    def __init__(
        self,
        client_id: str | None = None,
        access_token: str | None = None,
        token_manager: TokenManager | None = None,
    ):
        self.client_id = client_id or config.DHAN_CLIENT_ID
        self._static_token = access_token or (config.DHAN_ACCESS_TOKEN or None)
        self._token_manager = token_manager
        if not self.client_id or not (self._static_token or self._token_manager):
            raise DhanAPIError(
                "DHAN_CLIENT_ID is not set, and neither DHAN_ACCESS_TOKEN nor "
                "DHAN_USE_TOTP_AUTH credentials are configured. "
                "Set USE_MOCK_DATA=true in .env to run without live credentials."
            )
        self._http = httpx.Client(base_url=config.DHAN_BASE_URL, timeout=10.0)

    def _headers(self) -> dict:
        token = self._token_manager.get_token() if self._token_manager else self._static_token
        return {
            "access-token": token,
            "client-id": self.client_id,
            "Content-Type": "application/json",
        }

    def expiry_list(self, underlying_scrip: int | None = None, underlying_seg: str | None = None) -> list[str]:
        body = {
            "UnderlyingScrip": underlying_scrip or config.DHAN_UNDERLYING_SCRIP,
            "UnderlyingSeg": underlying_seg or config.DHAN_UNDERLYING_SEG,
        }
        resp = self._http.post("/optionchain/expirylist", json=body, headers=self._headers())
        self._raise_for_status(resp)
        return resp.json()["data"]

    def option_chain(
        self,
        expiry: str,
        underlying_scrip: int | None = None,
        underlying_seg: str | None = None,
    ) -> dict:
        body = {
            "UnderlyingScrip": underlying_scrip or config.DHAN_UNDERLYING_SCRIP,
            "UnderlyingSeg": underlying_seg or config.DHAN_UNDERLYING_SEG,
            "Expiry": expiry,
        }
        resp = self._http.post("/optionchain", json=body, headers=self._headers())
        self._raise_for_status(resp)
        return resp.json()["data"]

    @staticmethod
    def _raise_for_status(resp: httpx.Response) -> None:
        if resp.status_code == 429:
            raise DhanAPIError("Dhan rate limit hit (1 request / 3s on option-chain endpoints).")
        if resp.status_code != 200:
            raise DhanAPIError(f"Dhan API error {resp.status_code}: {resp.text}")

    def close(self) -> None:
        self._http.close()
