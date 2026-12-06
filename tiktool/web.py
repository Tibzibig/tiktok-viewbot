"""Interface web (Flask), pensée d'abord pour le téléphone."""

from __future__ import annotations

import hmac
import secrets
from datetime import datetime
from pathlib import Path

from flask import (Flask, abort, flash, jsonify, redirect, render_template,
                   request, session, url_for)

from . import __version__
from .config import LOG_LEVELS, THEMES, Config
from .errors import InvalidInput, TiktoolError
from .history import History
from .http import HttpClient
from .logging_setup import get_logger, setup_logging
from .providers.display_api import DisplayAPI, TokenStore
from .service import PROFILE_METRICS, VIDEO_METRICS, Analyzer

log = get_logger("web")


def _secret_key(data_dir: Path) -> str:
    path = data_dir / "secret_key"
    if not path.exists():
        path.write_text(secrets.token_hex(32), encoding="utf-8")
        path.chmod(0o600)
    return path.read_text(encoding="utf-8").strip()


def fmt_num(value) -> str:
    """1234 -> « 1,2 k », 2500000 -> « 2,5 M » ; None -> « — »."""
    if value is None:
        return "—"
    value = int(value)
    for limit, suffix in ((1_000_000_000, " Md"), (1_000_000, " M"), (1_000, " k")):
        if abs(value) >= limit:
            text = f"{value / limit:.1f}".rstrip("0").rstrip(".").replace(".", ",")
            return text + suffix
    return str(value)


def fmt_full(value) -> str:
    return "—" if value is None else f"{int(value):,}".replace(",", " ")


def fmt_date(value: str) -> str:
    try:
        return datetime.fromisoformat(value).astimezone().strftime("%d/%m/%Y %H:%M")
    except (TypeError, ValueError):
        return value or ""


def create_app(config_path: str | Path = "config.json", http: HttpClient | None = None) -> Flask:
    config = Config(config_path)
    values = config.values
    data_dir = config.data_dir
    setup_logging(data_dir / "logs", values["log_level"])

    http = http or HttpClient(values["request_timeout"], values["max_retries"])
    api = DisplayAPI(http, config, TokenStore(data_dir / "tokens.json"))
    history = History(data_dir / "history.db", values["history_limit"])
    analyzer = Analyzer(http, api, history)

    app = Flask(__name__)
    app.config.update(SECRET_KEY=_secret_key(data_dir), SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=64 * 1024)
    app.extensions["tiktool"] = {"config": config, "api": api, "history": history,
                                 "analyzer": analyzer, "http": http}
    app.jinja_env.filters.update(num=fmt_num, full=fmt_full, date=fmt_date)

    def apply_runtime_settings() -> None:
        current = config.values
        http.timeout = current["request_timeout"]
        http.retries = current["max_retries"]
        history.limit = current["history_limit"]
        get_logger().setLevel(current["log_level"])

    # --- protection CSRF des formulaires ---------------------------------
    def csrf_token() -> str:
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return session["csrf"]

    @app.before_request
    def check_csrf():
        if request.method == "POST":
            sent = request.form.get("csrf", "") or request.headers.get("X-CSRF-Token", "")
            expected = session.get("csrf", "")
            if not expected or not hmac.compare_digest(sent, expected):
                log.warning("Requête refusée : jeton CSRF invalide (%s)", request.path)
                abort(400, "Session expirée : recharge la page et réessaie.")

    @app.context_processor
    def inject_globals():
        return {"csrf_token": csrf_token, "theme": config["theme"], "version": __version__,
                "connected": api.is_connected(), "configured": api.is_configured(),
                "VIDEO_METRICS": VIDEO_METRICS, "PROFILE_METRICS": PROFILE_METRICS}

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' https: data:; style-src 'self'; "
            "script-src 'self'; form-action 'self' https://www.tiktok.com; "
            "frame-ancestors 'none'")
        return resp

    # --- pages -------------------------------------------------------------
    @app.get("/")
    def index():
        return render_template("index.html", recent=history.list(limit=5),
                               form={"video": request.args.get("video", ""),
                                     "profile": request.args.get("profile", "")})

    @app.post("/analyze")
    def analyze():
        form = {"video": request.form.get("video", ""), "profile": request.form.get("profile", "")}
        try:
            result = analyzer.analyze(form["video"], form["profile"])
        except TiktoolError as exc:
            flash(exc.message, "error")
            return render_template("index.html", recent=history.list(limit=5), form=form), 400
        return redirect(url_for("history_entry", entry_id=result["id"]))

    @app.get("/history")
    def history_page():
        page = max(1, request.args.get("page", 1, type=int))
        per_page = 20
        entries = history.list(limit=per_page, offset=(page - 1) * per_page)
        total = history.count()
        return render_template("history.html", entries=entries, page=page,
                               has_next=page * per_page < total, total=total)

    @app.get("/history/<int:entry_id>")
    def history_entry(entry_id: int):
        entry = history.get(entry_id) or abort(404)
        return render_template("result.html", result=entry)

    @app.get("/history/<int:entry_id>.json")
    def history_entry_json(entry_id: int):
        return jsonify(history.get(entry_id) or abort(404))

    @app.post("/history/<int:entry_id>/delete")
    def history_delete(entry_id: int):
        if history.delete(entry_id):
            flash("Analyse supprimée de l'historique.", "info")
        return redirect(url_for("history_page"))

    @app.post("/history/clear")
    def history_clear():
        flash(f"Historique vidé ({history.clear()} analyse(s)).", "info")
        return redirect(url_for("history_page"))

    @app.get("/videos")
    def my_videos():
        if not api.is_connected():
            flash("Connecte ton compte TikTok pour voir tes vidéos.", "error")
            return redirect(url_for("settings"))
        try:
            data = api.list_videos(20, request.args.get("cursor", type=int))
            user = api.get_user()
        except TiktoolError as exc:
            log.warning("Liste des vidéos : %s %s", exc.message, exc.detail or "")
            flash(exc.message, "error")
            return redirect(url_for("index"))
        return render_template("videos.html", data=data, user=user)

    @app.route("/settings", methods=["GET", "POST"])
    def settings():
        if request.method == "POST":
            f = request.form
            changes = {
                "host": f.get("host", "").strip(),
                "port": f.get("port", ""),
                "request_timeout": f.get("request_timeout", ""),
                "max_retries": f.get("max_retries", ""),
                "history_limit": f.get("history_limit", ""),
                "theme": f.get("theme", ""),
                "log_level": f.get("log_level", ""),
                "tiktok": {"redirect_uri": f.get("redirect_uri", "").strip()},
            }
            if not config.secret_from_env("client_key"):
                changes["tiktok"]["client_key"] = f.get("client_key", "").strip()
            # Champ secret laissé vide = on garde la valeur actuelle.
            if f.get("client_secret", "").strip() and not config.secret_from_env("client_secret"):
                changes["tiktok"]["client_secret"] = f["client_secret"].strip()
            try:
                config.update(changes)
            except InvalidInput as exc:
                flash(exc.message, "error")
                return render_template("settings.html", values=config.values, themes=THEMES,
                                       levels=LOG_LEVELS, config=config), 400
            apply_runtime_settings()
            log.info("Réglages enregistrés.")
            flash("Réglages enregistrés. L'adresse et le port s'appliquent au prochain "
                  "démarrage.", "info")
            return redirect(url_for("settings"))
        return render_template("settings.html", values=config.values, themes=THEMES,
                               levels=LOG_LEVELS, config=config)

    # --- connexion TikTok (OAuth officiel) --------------------------------
    @app.post("/auth/login")
    def auth_login():
        state = secrets.token_urlsafe(24)
        session["oauth_state"] = state
        try:
            return redirect(api.authorize_url(state))
        except TiktoolError as exc:
            flash(exc.message, "error")
            return redirect(url_for("settings"))

    @app.get("/auth/callback")
    def auth_callback():
        expected = session.pop("oauth_state", None)
        if request.args.get("error"):
            flash("Connexion TikTok annulée : "
                  f"{request.args.get('error_description') or request.args['error']}.", "error")
            return redirect(url_for("settings"))
        state = request.args.get("state", "")
        if not expected or not hmac.compare_digest(state, expected):
            log.warning("Retour OAuth refusé : paramètre state invalide.")
            flash("Connexion refusée (vérification de sécurité échouée). Réessaie.", "error")
            return redirect(url_for("settings"))
        try:
            api.exchange_code(request.args.get("code", ""))
        except TiktoolError as exc:
            log.warning("Échange du code OAuth : %s %s", exc.message, exc.detail or "")
            flash(exc.message, "error")
            return redirect(url_for("settings"))
        flash("Compte TikTok connecté.", "info")
        return redirect(url_for("index"))

    @app.post("/auth/logout")
    def auth_logout():
        api.disconnect()
        flash("Compte TikTok déconnecté.", "info")
        return redirect(url_for("settings"))

    # --- erreurs -----------------------------------------------------------
    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(405)
    def http_error(err):
        messages = {404: "Page introuvable.", 405: "Action non autorisée."}
        message = messages.get(err.code) or getattr(err, "description", "Requête invalide.")
        return render_template("error.html", code=err.code, message=message), err.code

    @app.errorhandler(500)
    def server_error(err):
        log.exception("Erreur interne : %s", err)
        return render_template("error.html", code=500,
                               message="Erreur interne. Les détails sont dans le journal."), 500

    return app
