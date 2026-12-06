"""Tests de l'interface web avec le client de test Flask."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.conftest import FakeHttp, FakeResponse
from tiktool.web import create_app, fmt_num

OEMBED = {"title": "Ma vidéo <script>", "author_name": "Exemple",
          "thumbnail_url": "https://p16.tiktokcdn.com/x.jpg"}
VIDEO = "https://www.tiktok.com/@exemple.createur/video/7312345678901234567"


@pytest.fixture
def app(config_path):
    http = FakeHttp({"https://www.tiktok.com/oembed": FakeResponse(200, OEMBED)})
    app = create_app(config_path, http=http)
    app.config["TESTING"] = True
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def csrf(client, path="/"):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def test_pages_render(client):
    for path in ("/", "/history", "/settings"):
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert "Content-Security-Policy" in resp.headers
    assert 'name="viewport"' in client.get("/").get_data(as_text=True)


def test_post_without_csrf_is_refused(client):
    assert client.post("/analyze", data={"video": VIDEO}).status_code == 400


def test_analyze_flow_and_history(client):
    token = csrf(client)
    resp = client.post("/analyze", data={"csrf": token, "video": VIDEO, "profile": ""})
    assert resp.status_code == 302
    page = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert "Ma vidéo &lt;script&gt;" in page  # contenu échappé
    assert "Connecte ton compte TikTok" in page
    assert "Ma vidéo" in client.get("/history").get_data(as_text=True)
    assert client.get("/history/1.json").get_json()["video"]["video_id"] == "7312345678901234567"
    assert client.post("/history/1/delete", data={"csrf": token}).status_code == 302
    assert client.get("/history/1").status_code == 404


def test_analyze_invalid_input_shows_error(client):
    resp = client.post("/analyze", data={"csrf": csrf(client), "video": "https://evil.com/x"})
    assert resp.status_code == 400
    assert "lien TikTok" in resp.get_data(as_text=True)


def test_settings_save_and_validation(client, config_path):
    token = csrf(client, "/settings")
    form = {"csrf": token, "host": "127.0.0.1", "port": "8000", "request_timeout": "15",
            "max_retries": "1", "history_limit": "100", "theme": "dark", "log_level": "INFO",
            "client_key": "ck2", "client_secret": "", "redirect_uri": "http://127.0.0.1:8000/auth/callback"}
    assert client.post("/settings", data=form).status_code == 302
    saved = config_path.read_text()
    assert '"theme": "dark"' in saved and '"client_secret": "cs"' in saved  # secret conservé
    assert client.post("/settings", data=dict(form, port="abc")).status_code == 400


def test_oauth_login_and_callback(client, app):
    app.extensions["tiktool"]["http"].routes["https://open.tiktokapis.com/v2/oauth/token/"] = FakeResponse(
        200, {"access_token": "a", "refresh_token": "r", "open_id": "o", "expires_in": 3600,
              "refresh_expires_in": 86400})
    resp = client.post("/auth/login", data={"csrf": csrf(client, "/settings")})
    target = urlsplit(resp.headers["Location"])
    assert target.netloc == "www.tiktok.com"
    state = parse_qs(target.query)["state"][0]

    assert client.get("/auth/callback?code=C&state=WRONG").status_code == 302
    assert not app.extensions["tiktool"]["api"].is_connected()

    resp = client.post("/auth/login", data={"csrf": csrf(client, "/settings")})
    state = parse_qs(urlsplit(resp.headers["Location"]).query)["state"][0]
    client.get(f"/auth/callback?code=C&state={state}")
    assert app.extensions["tiktool"]["api"].is_connected()


def test_number_format():
    assert fmt_num(None) == "—" and fmt_num(950) == "950"
    assert fmt_num(15400) == "15,4 k" and fmt_num(2_000_000) == "2 M"
