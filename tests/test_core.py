"""Tests de la configuration, du client HTTP, de l'historique, de l'API et de l'analyse."""

import json
import logging

import pytest
import requests

from tests.conftest import FakeHttp, FakeResponse
from tiktool.config import Config
from tiktool.errors import ApiError, InvalidInput, NetworkError, NotConnected
from tiktool.history import History
from tiktool.http import HttpClient
from tiktool.logging_setup import RedactSecrets
from tiktool.providers.display_api import DisplayAPI, TokenStore
from tiktool.service import NOT_CONNECTED_NOTE, Analyzer

VIDEO = "https://www.tiktok.com/@exemple.createur/video/7312345678901234567"
OEMBED = {"title": "Ma vidéo", "author_name": "Exemple", "author_url": "https://www.tiktok.com/@exemple.createur",
          "thumbnail_url": "https://p16.tiktokcdn.com/x.jpg"}
TOKEN_OK = {"access_token": "act.1", "refresh_token": "rft.1", "open_id": "oid123456",
            "scope": "user.info.basic,video.list", "expires_in": 86400, "refresh_expires_in": 31536000,
            "token_type": "Bearer"}
API_OK = {"code": "ok", "message": "", "log_id": "L1"}


# --- configuration ---------------------------------------------------------
def test_config_defaults_and_update(tmp_path):
    cfg = Config(tmp_path / "config.json")
    assert cfg["port"] == 8000 and cfg["theme"] == "auto"
    cfg.update({"port": "9000", "tiktok": {"client_key": "abc"}})
    saved = json.loads((tmp_path / "config.json").read_text())
    assert saved["port"] == "9000" and Config(tmp_path / "config.json")["port"] == 9000
    assert cfg["tiktok"]["redirect_uri"]  # valeur par défaut conservée


@pytest.mark.parametrize("change", [{"port": "abc"}, {"port": 70000}, {"theme": "rose"},
                                    {"tiktok": {"redirect_uri": "javascript:alert(1)"}}])
def test_config_rejects_invalid(tmp_path, change):
    cfg = Config(tmp_path / "config.json")
    with pytest.raises(InvalidInput):
        cfg.update(change)
    assert not (tmp_path / "config.json").exists()


def test_config_env_secret_not_written(tmp_path, monkeypatch):
    monkeypatch.setenv("TIKTOOL_CLIENT_SECRET", "from-env")
    cfg = Config(tmp_path / "config.json")
    assert cfg["tiktok"]["client_secret"] == "from-env"
    cfg.update({"theme": "dark"})
    assert "from-env" not in (tmp_path / "config.json").read_text()


def test_config_malformed_file(tmp_path):
    (tmp_path / "config.json").write_text("{pas du json")
    with pytest.raises(InvalidInput):
        Config(tmp_path / "config.json")


# --- client HTTP -------------------------------------------------------------
class SeqSession(requests.Session):
    def __init__(self, outcomes):
        super().__init__()
        self.outcomes = list(outcomes)
        self.kwargs = []

    def request(self, method, url, **kwargs):
        self.kwargs.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def test_http_retries_then_succeeds_and_respects_retry_after():
    sleeps = []
    session = SeqSession([FakeResponse(429, {}, headers={"Retry-After": "3"}), FakeResponse(200, {"a": 1})])
    resp = HttpClient(timeout=5, retries=2, sleep=sleeps.append, session=session).get("https://x")
    assert resp.status_code == 200 and sleeps == [3.0]
    assert session.kwargs[0]["timeout"] == 5  # délai toujours appliqué


def test_http_gives_up_after_retries():
    session = SeqSession([requests.Timeout(), requests.Timeout(), requests.Timeout()])
    with pytest.raises(NetworkError):
        HttpClient(retries=2, sleep=lambda s: None, session=session).get("https://x")
    assert not session.outcomes  # exactement 3 tentatives, pas de boucle infinie


def test_http_returns_last_error_status():
    session = SeqSession([FakeResponse(503, {}), FakeResponse(503, {})])
    assert HttpClient(retries=1, sleep=lambda s: None, session=session).get("https://x").status_code == 503


# --- journal ----------------------------------------------------------------
def test_logs_redact_secrets():
    record = logging.LogRecord("t", logging.INFO, "", 0,
                               "access_token=act.SECRET&code=XYZ client_secret: 's3cr3t' status code: 404",
                               None, None)
    RedactSecrets().filter(record)
    message = record.getMessage()
    assert "SECRET" not in message and "XYZ" not in message and "s3cr3t" not in message
    assert "status code: 404" in message


# --- historique ----------------------------------------------------------------
def _result(n):
    return {"created_at": "2026-12-05T10:00:00+00:00", "inputs": {"video": f"v{n}", "profile": ""},
            "video": None, "profile": None, "notes": [], "errors": [], "connected": False}


def test_history_add_get_list_limit_delete(tmp_path):
    history = History(tmp_path / "h.db", limit=3)
    ids = [history.add(_result(n)) for n in range(5)]
    assert history.count() == 3
    assert [e["inputs"]["video"] for e in history.list()] == ["v4", "v3", "v2"]
    assert history.get(ids[0]) is None and history.get(ids[4])["id"] == ids[4]
    assert history.delete(ids[4]) and not history.delete(ids[4])
    assert history.clear() == 2 and history.count() == 0


# --- API Display -------------------------------------------------------------
class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


def make_api(tmp_path, routes, clock=None):
    cfg = Config(tmp_path / "config.json")
    cfg.update({"tiktok": {"client_key": "ck", "client_secret": "cs"}})
    http = FakeHttp(routes)
    return DisplayAPI(http, cfg, TokenStore(tmp_path / "tokens.json"), clock or Clock()), http


def test_authorize_url_has_no_password_and_right_params(tmp_path):
    api, _ = make_api(tmp_path, {})
    url = api.authorize_url("STATE")
    assert url.startswith("https://www.tiktok.com/v2/auth/authorize/?")
    assert "client_key=ck" in url and "state=STATE" in url and "response_type=code" in url
    assert "video.list" in url and "cs" not in url.split("client_key=")[1].split("&")[0]


def test_exchange_code_saves_tokens_privately(tmp_path):
    api, http = make_api(tmp_path, {"https://open.tiktokapis.com/v2/oauth/token/": FakeResponse(200, TOKEN_OK)})
    api.exchange_code("CODE")
    assert api.is_connected()
    sent = http.calls[0][2]["data"]
    assert sent["grant_type"] == "authorization_code" and sent["code"] == "CODE"
    assert (tmp_path / "tokens.json").stat().st_mode & 0o077 == 0


def test_exchange_code_error(tmp_path):
    api, _ = make_api(tmp_path, {"https://open.tiktokapis.com/v2/oauth/token/": FakeResponse(
        400, {"error": "invalid_grant", "error_description": "Authorization code is expired.", "log_id": "x"})})
    with pytest.raises(ApiError, match="expired"):
        api.exchange_code("OLD")
    assert not api.is_connected()


def test_expired_token_is_refreshed(tmp_path):
    clock = Clock()
    refreshed = dict(TOKEN_OK, access_token="act.2")
    tokens = iter([FakeResponse(200, TOKEN_OK), FakeResponse(200, refreshed)])
    api, http = make_api(tmp_path, {
        "https://open.tiktokapis.com/v2/oauth/token/": lambda *a: next(tokens),
        "https://open.tiktokapis.com/v2/user/info/": FakeResponse(200, {"data": {"user": {"username": "me"}}, "error": API_OK}),
    }, clock)
    api.exchange_code("CODE")
    clock.now += 90_000  # jeton d'accès expiré, jeton de rafraîchissement encore valide
    assert api.get_user()["username"] == "me"
    assert http.calls[1][2]["data"]["grant_type"] == "refresh_token"
    assert http.calls[2][2]["headers"]["Authorization"] == "Bearer act.2"


def test_not_connected_and_api_errors(tmp_path):
    api, _ = make_api(tmp_path, {
        "https://open.tiktokapis.com/v2/oauth/token/": FakeResponse(200, TOKEN_OK),
        "https://open.tiktokapis.com/v2/video/query/": FakeResponse(
            400, {"data": {}, "error": {"code": "invalid_params", "message": "bad id", "log_id": "x"}}),
        "https://open.tiktokapis.com/v2/user/info/": FakeResponse(
            401, {"data": {}, "error": {"code": "access_token_invalid", "message": "", "log_id": "x"}}),
    })
    with pytest.raises(NotConnected):
        api.get_user()
    api.exchange_code("CODE")
    with pytest.raises(ApiError, match="bad id"):
        api.query_videos(["1"])
    with pytest.raises(NotConnected):
        api.get_user()


# --- analyse complète -------------------------------------------------------------
def make_analyzer(tmp_path, routes, connect=False):
    routes = {"https://open.tiktokapis.com/v2/oauth/token/": FakeResponse(200, TOKEN_OK), **routes}
    api, http = make_api(tmp_path, routes)
    if connect:
        api.exchange_code("CODE")
    return Analyzer(http, api, History(tmp_path / "h.db")), http


def test_analyze_requires_input(tmp_path):
    analyzer, _ = make_analyzer(tmp_path, {})
    with pytest.raises(InvalidInput):
        analyzer.analyze("", " ")


def test_analyze_invalid_link_makes_no_request(tmp_path):
    analyzer, http = make_analyzer(tmp_path, {})
    with pytest.raises(InvalidInput):
        analyzer.analyze("https://zefame-free.com/api_free.php", "")
    assert http.calls == []


def test_analyze_public_only(tmp_path):
    analyzer, _ = make_analyzer(tmp_path, {"https://www.tiktok.com/oembed": FakeResponse(200, OEMBED)})
    result = analyzer.analyze(VIDEO, "")
    assert result["video"]["title"] == "Ma vidéo" and result["video"]["stats"] is None
    assert NOT_CONNECTED_NOTE in result["notes"] and result["errors"] == []
    assert analyzer.history.get(result["id"])["video"]["video_id"] == "7312345678901234567"


def test_analyze_own_video_and_profile_with_stats(tmp_path):
    video = {"id": "7312345678901234567", "title": "Ma vidéo", "view_count": 15400, "like_count": 1200,
             "comment_count": 87, "share_count": 41, "cover_image_url": "https://p16.tiktokcdn.com/c.jpg"}
    user = {"username": "exemple.createur", "display_name": "Exemple", "follower_count": 980,
            "following_count": 12, "likes_count": 25000, "video_count": 34}
    analyzer, http = make_analyzer(tmp_path, {
        "https://www.tiktok.com/oembed": FakeResponse(200, OEMBED),
        "https://open.tiktokapis.com/v2/video/query/": FakeResponse(200, {"data": {"videos": [video]}, "error": API_OK}),
        "https://open.tiktokapis.com/v2/user/info/": FakeResponse(200, {"data": {"user": user}, "error": API_OK}),
    }, connect=True)
    result = analyzer.analyze(VIDEO, "@Exemple.Createur")
    assert result["video"]["stats"] == {"views": 15400, "likes": 1200, "comments": 87, "shares": 41}
    assert result["profile"]["stats"]["followers"] == 980
    assert result["errors"] == [] and result["notes"] == []
    query = next(c for c in http.calls if "video/query" in c[1])
    assert query[2]["json"] == {"filters": {"video_ids": ["7312345678901234567"]}}
    assert "view_count" in query[2]["params"]["fields"]


def test_analyze_someone_elses_content(tmp_path):
    analyzer, _ = make_analyzer(tmp_path, {
        "https://www.tiktok.com/oembed": FakeResponse(200, OEMBED),
        "https://open.tiktokapis.com/v2/video/query/": FakeResponse(200, {"data": {"videos": []}, "error": API_OK}),
        "https://open.tiktokapis.com/v2/user/info/": FakeResponse(
            200, {"data": {"user": {"username": "moi"}}, "error": API_OK}),
    }, connect=True)
    result = analyzer.analyze(VIDEO, "quelquun")
    assert result["video"]["stats"] is None and result["profile"]["stats"] is None
    assert any("n'appartient pas" in n for n in result["notes"])
    assert any("@moi" in n for n in result["notes"])


def test_analyze_network_failure_is_reported_not_raised(tmp_path):
    def boom(*_):
        raise NetworkError("TikTok ne répond pas (délai dépassé).")
    analyzer, _ = make_analyzer(tmp_path, {"https://vm.tiktok.com/": boom,
                                           "https://www.tiktok.com/oembed": boom})
    result = analyzer.analyze("https://vm.tiktok.com/ZZexemple1/", "exemple.createur")
    assert result["errors"] == ["Vidéo : TikTok ne répond pas (délai dépassé)."]
    assert result["profile"]["username"] == "exemple.createur"
    assert result["id"]  # l'analyse est quand même enregistrée
