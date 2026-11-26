"""Flask application factory."""
import logging
import secrets

from flask import Flask, flash, jsonify, redirect, request, url_for
from flask_wtf.csrf import CSRFError, CSRFProtect

from . import auth, chat, documents, processing
from .config import Config
from .db import close_db, init_db

csrf = CSRFProtect()


def _secret_key(app):
    if app.config.get("SECRET_KEY"):
        return app.config["SECRET_KEY"]
    path = app.config["STORAGE_DIR"] / "secret_key"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    key = secrets.token_hex(32)
    path.write_text(key, encoding="utf-8")
    return key


def create_app(config_class=Config, start_worker=True):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = Flask(__name__)
    app.config.from_object(config_class)

    for key in ("STORAGE_DIR", "UPLOAD_DIR", "INDEX_DIR"):
        app.config[key].mkdir(parents=True, exist_ok=True)
    app.config["DATABASE_PATH"].parent.mkdir(parents=True, exist_ok=True)
    app.config["SECRET_KEY"] = _secret_key(app)

    init_db(app.config["DATABASE_PATH"])
    app.teardown_appcontext(close_db)

    csrf.init_app(app)
    auth.login_manager.init_app(app)
    app.register_blueprint(auth.bp)
    app.register_blueprint(documents.bp)
    app.register_blueprint(chat.bp)

    @app.errorhandler(CSRFError)
    def csrf_error(err):
        if request.path.startswith("/api/") or request.is_json:
            return jsonify(error="Your session expired. Reload the page and try again."), 400
        flash("Your session expired. Please try again.", "error")
        return redirect(request.referrer or url_for("chat.index"))

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    if start_worker:
        processing.start_worker(app.config)
    return app
