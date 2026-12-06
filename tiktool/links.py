"""Lecture des liens TikTok et des noms de profil.

Le script original envoyait le lien à un site tiers pour obtenir l'identifiant
de la vidéo. Ici l'identifiant est extrait localement ; seuls les liens courts
(vm.tiktok.com, vt.tiktok.com, tiktok.com/t/...) sont résolus en suivant leurs
redirections, et uniquement vers des domaines TikTok.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from .errors import ApiError, InvalidInput

ALLOWED_HOSTS = {"tiktok.com", "www.tiktok.com", "m.tiktok.com",
                 "vm.tiktok.com", "vt.tiktok.com"}
SHORT_HOSTS = {"vm.tiktok.com", "vt.tiktok.com"}
USERNAME_PATTERN = r"[A-Za-z0-9._]{2,24}"
VIDEO_PATH_RE = re.compile(rf"^/@({USERNAME_PATTERN})/(video|photo)/(\d{{8,25}})/?$")
PROFILE_PATH_RE = re.compile(rf"^/@({USERNAME_PATTERN})/?$")
USERNAME_RE = re.compile(rf"^@?({USERNAME_PATTERN})$")
REDIRECT_CODES = {301, 302, 303, 307, 308}
MAX_HOPS = 5


@dataclass(frozen=True)
class VideoRef:
    url: str
    username: str | None = None
    video_id: str | None = None
    kind: str = "video"
    is_short: bool = False


def _split(raw: str):
    raw = raw.strip()
    if not re.match(r"^https?://", raw, re.IGNORECASE):
        raw = "https://" + raw
    parts = urlsplit(raw)
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() not in ("http", "https") or host not in ALLOWED_HOSTS:
        raise InvalidInput("Le lien doit être un lien TikTok (tiktok.com).")
    return host, parts.path or "/"


def parse_video_url(raw: str) -> VideoRef:
    """Transforme un lien de vidéo en VideoRef. Lève InvalidInput si ce n'en est pas un."""
    if not raw or not raw.strip():
        raise InvalidInput("Le lien de la vidéo est vide.")
    host, path = _split(raw)
    if host in SHORT_HOSTS or path.startswith("/t/"):
        return VideoRef(url=f"https://{host}{path}", is_short=True)
    match = VIDEO_PATH_RE.match(path)
    if not match:
        raise InvalidInput("Lien de vidéo non reconnu. Format attendu : "
                           "https://www.tiktok.com/@pseudo/video/123… ou un lien court vm.tiktok.com.")
    username, kind, video_id = match.groups()
    return VideoRef(url=f"https://www.tiktok.com/@{username}/{kind}/{video_id}",
                    username=username, video_id=video_id, kind=kind)


def normalize_profile(raw: str) -> str:
    """Accepte « pseudo », « @pseudo » ou « https://www.tiktok.com/@pseudo »."""
    if not raw or not raw.strip():
        raise InvalidInput("Le profil est vide.")
    raw = raw.strip()
    if "/" in raw or raw.lower().startswith(("http", "www.", "tiktok.com")):
        _, path = _split(raw)
        match = PROFILE_PATH_RE.match(path) or VIDEO_PATH_RE.match(path)
        if not match:
            raise InvalidInput("Lien de profil non reconnu. Format attendu : https://www.tiktok.com/@pseudo")
        return match.group(1)
    match = USERNAME_RE.match(raw)
    if not match:
        raise InvalidInput("Nom de profil invalide : 2 à 24 caractères parmi lettres, "
                           "chiffres, points et tirets bas.")
    return match.group(1)


def resolve_short_link(http, ref: VideoRef) -> VideoRef:
    """Suit les redirections d'un lien court, sans jamais quitter les domaines TikTok."""
    current = ref.url
    for _ in range(MAX_HOPS):
        resp = http.get(current, allow_redirects=False, stream=True)
        resp.close()
        location = resp.headers.get("Location")
        if resp.status_code not in REDIRECT_CODES or not location:
            break
        target = urljoin(current, location)
        try:
            parsed = parse_video_url(target)
        except InvalidInput:
            raise InvalidInput("Ce lien court ne mène pas à une vidéo TikTok.") from None
        if not parsed.is_short:
            return parsed
        current = parsed.url
    raise ApiError("Impossible de résoudre ce lien court TikTok.")
