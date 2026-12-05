"""API oEmbed publique de TikTok : aperçu d'une vidéo ou d'un profil.

Ne nécessite aucun compte. Fournit titre, auteur et miniature, mais pas les
compteurs (vues, likes…) : ceux-ci passent par l'API Display (display_api.py).
"""

from __future__ import annotations

from ..errors import ApiError
from ..logging_setup import get_logger

OEMBED_URL = "https://www.tiktok.com/oembed"

log = get_logger("oembed")


def fetch(http, url: str) -> dict:
    resp = http.get(OEMBED_URL, params={"url": url})
    if resp.status_code == 404:
        raise ApiError("TikTok ne trouve pas ce contenu (supprimé ou privé ?).")
    if resp.status_code != 200:
        raise ApiError(f"Aperçu TikTok indisponible (code {resp.status_code}).",
                       resp.text[:300])
    try:
        data = resp.json()
    except ValueError:
        raise ApiError("Réponse TikTok illisible.", resp.text[:300]) from None
    return {
        "title": data.get("title") or None,
        "author_name": data.get("author_name") or None,
        "author_url": data.get("author_url") or None,
        "thumbnail_url": data.get("thumbnail_url") or None,
    }
