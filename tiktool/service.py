"""Analyse d'une vidéo et/ou d'un profil TikTok.

Comme le script original, la vidéo et le profil sont traités en parallèle
(ThreadPoolExecutor), mais chaque analyse fait un nombre fixe de requêtes
de lecture et se termine : il n'y a plus de boucle infinie.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from . import links
from .errors import InvalidInput, NotConnected, TiktoolError
from .logging_setup import get_logger
from .providers import oembed

# Libellés des compteurs (l'original avait une table `names` du même genre).
VIDEO_METRICS = (("views", "Vues"), ("likes", "J'aime"),
                 ("comments", "Commentaires"), ("shares", "Partages"))
PROFILE_METRICS = (("followers", "Abonnés"), ("following", "Abonnements"),
                   ("likes", "J'aime reçus"), ("videos", "Vidéos"))

NOT_CONNECTED_NOTE = ("Connecte ton compte TikTok dans les réglages pour voir les vues, "
                      "likes, commentaires et partages de tes propres vidéos.")

log = get_logger("service")


class Analyzer:
    def __init__(self, http, api, history):
        self.http = http
        self.api = api
        self.history = history

    def analyze(self, video_input: str = "", profile_input: str = "") -> dict:
        video_input = (video_input or "").strip()
        profile_input = (profile_input or "").strip()
        if not video_input and not profile_input:
            raise InvalidInput("Colle un lien de vidéo ou saisis un profil TikTok.")

        # Validation locale avant toute requête réseau (lève InvalidInput).
        video_ref = links.parse_video_url(video_input) if video_input else None
        username = links.normalize_profile(profile_input) if profile_input else None

        connected = self.api.is_connected()
        result = {
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "inputs": {"video": video_input, "profile": profile_input},
            "connected": connected,
            "video": None, "profile": None, "notes": [], "errors": [],
        }
        log.info("Analyse : vidéo=%s profil=%s", video_ref.url if video_ref else "-",
                 username or "-")

        jobs = {}
        with ThreadPoolExecutor(max_workers=2) as pool:
            if video_ref:
                jobs["video"] = pool.submit(self._video, video_ref, connected)
            if username:
                jobs["profile"] = pool.submit(self._profile, username, connected)
        labels = {"video": "Vidéo", "profile": "Profil"}
        for key, job in jobs.items():
            try:
                section, notes = job.result()
                result[key] = section
                result["notes"].extend(notes)
            except TiktoolError as exc:
                log.warning("%s : %s %s", labels[key], exc.message, exc.detail or "")
                result["errors"].append(f"{labels[key]} : {exc.message}")
            except Exception:
                log.exception("Erreur inattendue pendant l'analyse (%s)", key)
                result["errors"].append(f"{labels[key]} : erreur inattendue, "
                                        "voir le journal pour les détails.")

        if not connected and NOT_CONNECTED_NOTE not in result["notes"]:
            result["notes"].append(NOT_CONNECTED_NOTE)
        result["id"] = self.history.add(result)
        return result

    # --- vidéo -------------------------------------------------------------
    def _video(self, ref: links.VideoRef, connected: bool):
        notes = []
        if ref.is_short:
            ref = links.resolve_short_link(self.http, ref)
        section = {"url": ref.url, "video_id": ref.video_id, "username": ref.username,
                   "title": None, "author_name": None, "thumbnail_url": None,
                   "stats": None, "stats_source": None}
        try:
            section.update(oembed.fetch(self.http, ref.url))
        except TiktoolError as exc:
            notes.append(f"Aperçu de la vidéo indisponible : {exc.message}")

        if connected and ref.video_id:
            try:
                videos = self.api.query_videos([ref.video_id])
            except NotConnected as exc:
                notes.append(exc.message)
            else:
                if videos:
                    found = videos[0]
                    section["stats"] = found["stats"]
                    section["stats_source"] = "API officielle TikTok"
                    section["title"] = section["title"] or found["title"]
                    section["thumbnail_url"] = section["thumbnail_url"] or found["thumbnail_url"]
                else:
                    notes.append("Cette vidéo n'appartient pas au compte connecté : l'API "
                                 "officielle de TikTok ne donne ses statistiques qu'à son auteur.")
        return section, notes

    # --- profil ------------------------------------------------------------
    def _profile(self, username: str, connected: bool):
        notes = []
        url = f"https://www.tiktok.com/@{username}"
        section = {"username": username, "url": url, "display_name": None,
                   "avatar_url": None, "stats": None, "stats_source": None}
        try:
            meta = oembed.fetch(self.http, url)
            section["display_name"] = meta["author_name"]
            section["avatar_url"] = meta["thumbnail_url"]
        except TiktoolError as exc:
            log.debug("oEmbed profil indisponible : %s", exc.message)

        if connected:
            try:
                me = self.api.get_user()
            except NotConnected as exc:
                notes.append(exc.message)
            else:
                if not me.get("username"):
                    notes.append("TikTok n'a pas fourni ton nom de profil : reconnecte ton "
                                 "compte en acceptant l'autorisation « profil ».")
                elif me["username"].lower() == username.lower():
                    section.update(display_name=me["display_name"] or section["display_name"],
                                   avatar_url=me["avatar_url"] or section["avatar_url"],
                                   stats=me["stats"], stats_source="API officielle TikTok")
                else:
                    notes.append(f"Les statistiques d'un profil ne sont disponibles que pour "
                                 f"le compte connecté (@{me['username']}).")
        return section, notes
