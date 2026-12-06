"""API Display officielle de TikTok (Login Kit + OAuth 2.0).

Tu crées une application sur developers.tiktok.com, tu ajoutes son client_key
et son client_secret dans les réglages, puis tu cliques sur « Connecter mon
compte TikTok ». La connexion se fait sur le site de TikTok : l'outil ne voit
jamais ton mot de passe, il reçoit seulement un jeton d'accès limité aux
autorisations demandées, que tu peux révoquer à tout moment.

Limite officielle : l'API ne donne les statistiques (vues, likes, commentaires,
partages, abonnés) que pour le compte qui s'est connecté.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

from ..errors import ApiError, InvalidInput, NotConnected
from ..logging_setup import get_logger

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
REVOKE_URL = "https://open.tiktokapis.com/v2/oauth/revoke/"
USER_INFO_URL = "https://open.tiktokapis.com/v2/user/info/"
VIDEO_QUERY_URL = "https://open.tiktokapis.com/v2/video/query/"
VIDEO_LIST_URL = "https://open.tiktokapis.com/v2/video/list/"

SCOPES = ("user.info.basic", "user.info.profile", "user.info.stats", "video.list")
USER_FIELDS = ("open_id", "avatar_url", "display_name", "username", "is_verified",
               "follower_count", "following_count", "likes_count", "video_count")
VIDEO_FIELDS = ("id", "title", "video_description", "create_time", "cover_image_url",
                "share_url", "duration", "view_count", "like_count",
                "comment_count", "share_count")
EXPIRY_MARGIN = 60  # secondes : on rafraîchit le jeton un peu avant expiration

log = get_logger("display_api")


class TokenStore:
    """Jetons OAuth enregistrés localement (fichier lisible par toi seul)."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    def load(self) -> dict | None:
        if not self.path.exists():
            return None
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            log.warning("Fichier de jetons illisible, connexion à refaire.")
            return None

    def save(self, tokens: dict) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(tokens), encoding="utf-8")
            os.chmod(tmp, 0o600)
            tmp.replace(self.path)

    def clear(self) -> None:
        with self._lock:
            self.path.unlink(missing_ok=True)


class DisplayAPI:
    def __init__(self, http, config, store: TokenStore, clock=time.time):
        self.http = http
        self.config = config
        self.store = store
        self.clock = clock
        self._refresh_lock = threading.Lock()

    # --- état -------------------------------------------------------------
    @property
    def _app(self) -> dict:
        return self.config["tiktok"]

    def is_configured(self) -> bool:
        app = self._app
        return bool(app["client_key"] and app["client_secret"] and app["redirect_uri"])

    def is_connected(self) -> bool:
        tokens = self.store.load()
        return bool(tokens and tokens.get("refresh_expires_at", 0) > self.clock())

    # --- OAuth ------------------------------------------------------------
    def authorize_url(self, state: str) -> str:
        if not self.is_configured():
            raise InvalidInput("Renseigne d'abord le client_key, le client_secret et "
                               "l'URL de redirection dans les réglages.")
        params = {
            "client_key": self._app["client_key"],
            "scope": ",".join(SCOPES),
            "response_type": "code",
            "redirect_uri": self._app["redirect_uri"],
            "state": state,
        }
        return f"{AUTH_URL}?{urlencode(params)}"

    def exchange_code(self, code: str) -> dict:
        tokens = self._token_request({
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self._app["redirect_uri"],
        })
        log.info("Compte TikTok connecté (open_id %s…).", str(tokens.get("open_id", ""))[:6])
        return tokens

    def _refresh(self, refresh_token: str) -> dict:
        return self._token_request({"grant_type": "refresh_token",
                                    "refresh_token": refresh_token})

    def _token_request(self, fields: dict) -> dict:
        data = {"client_key": self._app["client_key"],
                "client_secret": self._app["client_secret"], **fields}
        resp = self.http.post(TOKEN_URL, data=data, headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Cache-Control": "no-cache"})
        body = _json(resp)
        if resp.status_code != 200 or "access_token" not in body:
            raise ApiError("TikTok a refusé la connexion : "
                           f"{body.get('error_description') or body.get('error') or resp.status_code}.",
                           f"log_id={body.get('log_id')}")
        now = self.clock()
        tokens = {
            "access_token": body["access_token"],
            "refresh_token": body.get("refresh_token", ""),
            "open_id": body.get("open_id", ""),
            "scope": body.get("scope", ""),
            "expires_at": now + int(body.get("expires_in", 0)),
            "refresh_expires_at": now + int(body.get("refresh_expires_in", 0)),
        }
        self.store.save(tokens)
        return tokens

    def disconnect(self) -> None:
        tokens = self.store.load()
        self.store.clear()
        if tokens and self.is_configured():
            try:  # révocation côté TikTok, au mieux
                self.http.post(REVOKE_URL, data={
                    "client_key": self._app["client_key"],
                    "client_secret": self._app["client_secret"],
                    "token": tokens["access_token"]})
            except Exception as exc:  # la déconnexion locale suffit
                log.warning("Révocation du jeton impossible : %s", exc)
        log.info("Compte TikTok déconnecté.")

    def _access_token(self) -> str:
        with self._refresh_lock:
            tokens = self.store.load()
            if not tokens or tokens.get("refresh_expires_at", 0) <= self.clock():
                raise NotConnected("Connecte ton compte TikTok dans les réglages.")
            if tokens["expires_at"] - EXPIRY_MARGIN <= self.clock():
                log.info("Jeton expiré, rafraîchissement.")
                tokens = self._refresh(tokens["refresh_token"])
            return tokens["access_token"]

    # --- appels API -------------------------------------------------------
    def _call(self, method: str, url: str, fields: tuple, body: dict | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self._access_token()}"}
        params = {"fields": ",".join(fields)}
        if method == "GET":
            resp = self.http.get(url, params=params, headers=headers)
        else:
            resp = self.http.post(url, params=params, headers=headers, json=body or {})
        payload = _json(resp)
        error = payload.get("error") or {}
        code = error.get("code", "ok") if isinstance(error, dict) else "unknown"
        if resp.status_code == 401 or code in ("access_token_invalid", "scope_not_authorized"):
            if code == "scope_not_authorized":
                raise ApiError("Autorisation TikTok manquante : reconnecte ton compte en "
                               "acceptant toutes les permissions demandées.")
            raise NotConnected("Ta connexion TikTok a expiré : reconnecte ton compte.")
        if resp.status_code != 200 or code != "ok":
            message = error.get("message") if isinstance(error, dict) else None
            raise ApiError(f"Erreur de l'API TikTok : {message or code or resp.status_code}.",
                           f"log_id={error.get('log_id') if isinstance(error, dict) else None}")
        return payload.get("data") or {}

    def get_user(self) -> dict:
        user = self._call("GET", USER_INFO_URL, USER_FIELDS).get("user", {})
        return {
            "open_id": user.get("open_id"),
            "username": user.get("username"),
            "display_name": user.get("display_name"),
            "avatar_url": user.get("avatar_url"),
            "is_verified": user.get("is_verified"),
            "stats": {
                "followers": user.get("follower_count"),
                "following": user.get("following_count"),
                "likes": user.get("likes_count"),
                "videos": user.get("video_count"),
            },
        }

    def query_videos(self, video_ids: list[str]) -> list[dict]:
        """Statistiques de vidéos du compte connecté (20 au maximum par appel)."""
        data = self._call("POST", VIDEO_QUERY_URL, VIDEO_FIELDS,
                          {"filters": {"video_ids": video_ids[:20]}})
        return [_video(v) for v in data.get("videos", [])]

    def list_videos(self, max_count: int = 20, cursor: int | None = None) -> dict:
        body = {"max_count": max(1, min(max_count, 20))}
        if cursor:
            body["cursor"] = cursor
        data = self._call("POST", VIDEO_LIST_URL, VIDEO_FIELDS, body)
        return {"videos": [_video(v) for v in data.get("videos", [])],
                "cursor": data.get("cursor"), "has_more": bool(data.get("has_more"))}


def _video(raw: dict) -> dict:
    return {
        "video_id": str(raw.get("id", "")),
        "title": raw.get("title") or raw.get("video_description") or None,
        "share_url": raw.get("share_url"),
        "thumbnail_url": raw.get("cover_image_url"),
        "create_time": raw.get("create_time"),
        "duration": raw.get("duration"),
        "stats": {
            "views": raw.get("view_count"),
            "likes": raw.get("like_count"),
            "comments": raw.get("comment_count"),
            "shares": raw.get("share_count"),
        },
    }


def _json(resp) -> dict:
    try:
        data = resp.json()
    except ValueError:
        raise ApiError(f"Réponse TikTok illisible (code {resp.status_code}).",
                       resp.text[:300]) from None
    return data if isinstance(data, dict) else {}
