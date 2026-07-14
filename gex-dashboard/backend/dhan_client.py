"""Thin client for the DhanHQ v2 Option Chain API.

Docs: https://dhanhq.co/docs/v2/option-chain/
Rate limit: 1 request / 3 seconds across the option-chain endpoint family.
"""

from __future__ import annotations

import httpx

from . import config


class DhanAPIError(RuntimeError):
    pass


class DhanClient:
    def __init__(self, client_id: str | None = None, access_token: str | None = None):
        self.client_id = client_id or config.DHAN_CLIENT_ID
        self.access_token = access_token or config.DHAN_ACCESS_TOKEN
        if not self.client_id or not self.access_token:
            raise DhanAPIError(
                "DHAN_CLIENT_ID / DHAN_ACCESS_TOKEN are not set. "
                "Set USE_MOCK_DATA=true in .env to run without live credentials."
            )
        self._headers = {
            "access-token": self.access_token,
            "client-id": self.client_id,
            "Content-Type": "application/json",
        }
        self._http = httpx.Client(base_url=config.DHAN_BASE_URL, headers=self._headers, timeout=10.0)

    def expiry_list(self, underlying_scrip: int | None = None, underlying_seg: str | None = None) -> list[str]:
        body = {
            "UnderlyingScrip": underlying_scrip or config.DHAN_UNDERLYING_SCRIP,
            "UnderlyingSeg": underlying_seg or config.DHAN_UNDERLYING_SEG,
        }
        resp = self._http.post("/optionchain/expirylist", json=body)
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
        resp = self._http.post("/optionchain", json=body)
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
