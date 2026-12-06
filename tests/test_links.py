import pytest

from tests.conftest import FakeHttp, FakeResponse
from tiktool import links
from tiktool.errors import ApiError, InvalidInput


@pytest.mark.parametrize("raw", [
    "https://www.tiktok.com/@exemple.createur/video/7312345678901234567",
    "www.tiktok.com/@exemple.createur/video/7312345678901234567?is_from_webapp=1",
    "https://m.tiktok.com/@exemple.createur/video/7312345678901234567/",
])
def test_parse_full_video_url(raw):
    ref = links.parse_video_url(raw)
    assert ref.username == "exemple.createur"
    assert ref.video_id == "7312345678901234567"
    assert ref.url == "https://www.tiktok.com/@exemple.createur/video/7312345678901234567"
    assert not ref.is_short


@pytest.mark.parametrize("raw", ["https://vm.tiktok.com/ZZexemple1/", "vt.tiktok.com/ZSabc/",
                                 "https://www.tiktok.com/t/ZTabc123/"])
def test_parse_short_links(raw):
    ref = links.parse_video_url(raw)
    assert ref.is_short and ref.video_id is None


@pytest.mark.parametrize("raw", ["https://zefame-free.com/x", "https://evil.com/@a/video/12345678",
                                 "https://tiktok.com.evil.com/@a/video/12345678", "ftp://tiktok.com/x",
                                 "https://www.tiktok.com/@abc", ""])
def test_rejects_non_video_or_non_tiktok(raw):
    with pytest.raises(InvalidInput):
        links.parse_video_url(raw)


@pytest.mark.parametrize("raw,expected", [
    ("exemple.createur", "exemple.createur"), ("@exemple.createur", "exemple.createur"),
    ("https://www.tiktok.com/@exemple.createur", "exemple.createur"),
    ("tiktok.com/@exemple.createur?lang=fr", "exemple.createur"),
])
def test_normalize_profile(raw, expected):
    assert links.normalize_profile(raw) == expected


@pytest.mark.parametrize("raw", ["", "a", "nom avec espaces", "x" * 25, "https://evil.com/@abc"])
def test_normalize_profile_invalid(raw):
    with pytest.raises(InvalidInput):
        links.normalize_profile(raw)


def test_resolve_short_link_follows_tiktok_redirects():
    http = FakeHttp({
        "https://vm.tiktok.com/ZZexemple1/": FakeResponse(
            301, headers={"Location": "https://www.tiktok.com/@exemple.createur/video/7312345678901234567?_r=1"}),
    })
    ref = links.resolve_short_link(http, links.parse_video_url("https://vm.tiktok.com/ZZexemple1/"))
    assert ref.video_id == "7312345678901234567"
    assert http.calls[0][2]["allow_redirects"] is False


def test_resolve_short_link_refuses_leaving_tiktok():
    http = FakeHttp({"https://vm.tiktok.com/": FakeResponse(
        302, headers={"Location": "https://phishing.example/login"})})
    with pytest.raises(InvalidInput):
        links.resolve_short_link(http, links.parse_video_url("https://vm.tiktok.com/abc/"))


def test_resolve_short_link_without_redirect():
    http = FakeHttp({"https://vm.tiktok.com/": FakeResponse(200, body={})})
    with pytest.raises(ApiError):
        links.resolve_short_link(http, links.parse_video_url("https://vm.tiktok.com/abc/"))
