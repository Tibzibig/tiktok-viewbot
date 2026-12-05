"""Outils de test : un faux client HTTP qui simule les réponses de TikTok."""

import json

import pytest


class FakeResponse:
    def __init__(self, status=200, body=None, headers=None, text=None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.text = text if text is not None else json.dumps(body)

    def json(self):
        if self._body is None:
            raise ValueError("pas de JSON")
        return self._body

    def close(self):
        pass


class FakeHttp:
    """Associe un préfixe d'URL à une réponse (ou une fonction qui en renvoie une)."""

    def __init__(self, routes=None):
        self.routes = routes or {}
        self.calls = []
        self.timeout, self.retries = 10, 0

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        for prefix, handler in self.routes.items():
            if url.startswith(prefix):
                return handler(method, url, kwargs) if callable(handler) else handler
        raise AssertionError(f"Requête inattendue : {method} {url}")

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)


@pytest.fixture
def fake_http():
    return FakeHttp()


@pytest.fixture
def config_path(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"tiktok": {"client_key": "ck", "client_secret": "cs",
                                           "redirect_uri": "http://127.0.0.1:8000/auth/callback"}}))
    return path


@pytest.fixture(autouse=True)
def no_env_secrets(monkeypatch):
    monkeypatch.delenv("TIKTOOL_CLIENT_KEY", raising=False)
    monkeypatch.delenv("TIKTOOL_CLIENT_SECRET", raising=False)
