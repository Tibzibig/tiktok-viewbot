"""Client HTTP commun : délai maximal, nouvelles tentatives et respect des limites.

Reprend l'idée de l'original (attendre le délai indiqué par le serveur avant de
réessayer), mais en respectant l'en-tête standard Retry-After et avec un nombre
limité de tentatives, sans boucle infinie.
"""

from __future__ import annotations

import time
from typing import Callable

import requests

from . import __version__
from .errors import NetworkError
from .logging_setup import get_logger

RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_WAIT = 30.0
USER_AGENT = f"TikTool/{__version__} (outil personnel de statistiques)"

log = get_logger("http")


def _retry_delay(resp: requests.Response | None, attempt: int) -> float:
    if resp is not None:
        header = resp.headers.get("Retry-After", "")
        if header.isdigit():
            return min(float(header), MAX_WAIT)
    return min(1.0 * 2 ** attempt, MAX_WAIT)


class HttpClient:
    def __init__(self, timeout: float = 10, retries: int = 2,
                 sleep: Callable[[float], None] = time.sleep,
                 session: requests.Session | None = None):
        self.timeout = timeout
        self.retries = retries
        self.sleep = sleep
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT

    def request(self, method: str, url: str, **kwargs) -> requests.Response:
        kwargs.setdefault("timeout", self.timeout)
        attempt = 0
        while True:
            resp = None
            try:
                resp = self.session.request(method, url, **kwargs)
            except requests.Timeout as exc:
                error = NetworkError("TikTok ne répond pas (délai dépassé).", repr(exc))
            except requests.RequestException as exc:
                error = NetworkError("Impossible de joindre TikTok. Vérifie ta connexion.",
                                     repr(exc))
            else:
                if resp.status_code not in RETRY_STATUS or attempt >= self.retries:
                    return resp
                error = None

            if attempt >= self.retries:
                log.warning("%s %s : échec après %d tentative(s) : %s",
                            method, url.split("?")[0], attempt + 1, error.detail)
                raise error
            delay = _retry_delay(resp, attempt)
            log.info("%s %s : nouvelle tentative dans %.1f s", method, url.split("?")[0], delay)
            self.sleep(delay)
            attempt += 1

    def get(self, url: str, **kwargs) -> requests.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs) -> requests.Response:
        return self.request("POST", url, **kwargs)
