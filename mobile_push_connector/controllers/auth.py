# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
"""Single sign-on handoff to the Odoo Go app (docs/DESIGN.md §12.1).

The app opens ``/odoo_go/auth/start`` in the system browser (ASWebAuthenticationSession / Custom Tab). The person
signs in on Odoo's normal login page - password, 2FA, passkey or any OAuth button (Google, Microsoft, ...). Odoo
then sends the browser to ``/odoo_go/auth/finish``, which hands a one-time code to the app via ``odoogo://auth``;
the app trades it, with its PKCE verifier, for a NEW Odoo session at ``/odoo_go/auth/exchange``.

Nothing leaves the database: no third party is contacted by these routes. Codes, verifiers and cookies are never
logged."""
import html
import logging
import re
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urlencode

import werkzeug.utils

from odoo import http
from odoo.http import request

from ..compat import MAJOR, new_login_session

_logger = logging.getLogger(__name__)

JSON = "jsonrpc" if MAJOR >= 19 else "json"
API_VERSION = "1"
ALLOWED_REDIRECTS = ("odoogo://auth",)
BROWSER_COOKIE = "odoo_go_handoff"
COOKIE_PATH = "/odoo_go/auth"
CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")  # base64url(sha256), no padding
STATE_RE = re.compile(r"^[A-Za-z0-9._~-]{8,256}$")


class RateLimiter:
    """Per-process sliding window per (database, IP) - the same scope as Odoo's own login-failure limiter
    (``res.users._assert_can_auth`` keeps its counters in the registry, in memory)."""

    def __init__(self, limit, window):
        self.limit, self.window = limit, window
        self.hits = defaultdict(deque)
        self.lock = threading.Lock()

    def hit(self, key):
        """Record one event for ``key``; False once the limit is exceeded."""
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and q[0] <= now - self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            if len(self.hits) > 10000:  # bound memory: forget the oldest keys
                for stale in list(self.hits)[:5000]:
                    self.hits.pop(stale, None)
            return True

    def blocked(self, key):
        now = time.monotonic()
        with self.lock:
            q = self.hits.get(key)
            return bool(q) and len([t for t in q if t > now - self.window]) >= self.limit

    def reset(self):
        with self.lock:
            self.hits.clear()


# /start: 30 per IP per 10 min. /exchange: 60 attempts per minute, and after 10 failed ones in 10 min the IP is
# refused until the window slides.
START_LIMIT = RateLimiter(30, 600)
EXCHANGE_LIMIT = RateLimiter(60, 60)
EXCHANGE_FAILURES = RateLimiter(10, 600)


def _client_key():
    return (request.db, request.httprequest.remote_addr or "?")


def _page(title, text, status=400):
    body = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<title>%s</title></head><body style='font-family:system-ui,sans-serif;max-width:32em;margin:3em auto;"
        "padding:0 1em'><h1 style='font-size:1.3em'>%s</h1><p>%s</p></body></html>"
    ) % (html.escape(title), html.escape(title), html.escape(text))
    response = request.make_response(body, [("Content-Type", "text/html; charset=utf-8"),
                                            ("Cache-Control", "no-store")], status=status)
    return response


def _provider_auth_link(provider_id, finish):
    """The link Odoo's own login page shows for OAuth provider ``provider_id`` (auth_oauth's ``list_providers``,
    so the same state, redirect_uri and - via ``redirect`` - the same post-login target as clicking the button on
    ``/web/login?redirect=<finish>``), or None when auth_oauth is not installed or the provider is unknown/disabled.
    17-20: the provider's authorize URL (implicit flow); saas-20.1: the local ``/web/login-with/<id>?redirect=…``,
    which issues the authorization request (implicit or PKCE, signed state) and redirects to the provider."""
    if not (isinstance(provider_id, str) and provider_id.isdigit() and len(provider_id) < 10):
        return None
    if "auth.oauth.provider" not in request.env:
        return None
    try:
        from odoo.addons.auth_oauth.controllers.main import OAuthLogin
    except ImportError:
        return None
    saved = dict(request.params)
    try:
        request.params.clear()
        request.params["redirect"] = finish
        providers = OAuthLogin().list_providers()
    finally:
        request.params.clear()
        request.params.update(saved)
    for provider in providers:
        if provider.get("id") == int(provider_id) and provider.get("auth_link"):
            return provider["auth_link"]
    return None


def _failed_page():
    # One generic message for every failure: never tell a caller which check failed.
    return _page("Sign-in link expired",
                 "This sign-in link is no longer valid. Go back to the Odoo Go app and try again.")


class OdooGoAuthController(http.Controller):

    @http.route("/odoo_go/auth/info", type="http", auth="public", methods=["GET"], csrf=False, sitemap=False)
    def auth_info(self, **kw):
        return request.make_json_response({"version": API_VERSION, "handoff": True},
                                          headers={"Cache-Control": "no-store"})

    @http.route("/odoo_go/auth/start", type="http", auth="public", methods=["GET"], csrf=False, sitemap=False)
    def auth_start(self, challenge=None, state=None, redirect=None, provider=None, **kw):
        key = _client_key()
        if not START_LIMIT.hit(key):
            _logger.warning("Odoo Go sign-in: too many handoffs started from %s", key[1])
            return _page("Too many attempts", "Too many sign-in attempts. Wait a few minutes and try again.", 429)
        redirect = redirect or ALLOWED_REDIRECTS[0]
        if (not isinstance(challenge, str) or not CHALLENGE_RE.match(challenge)
                or not isinstance(state, str) or not STATE_RE.match(state)
                or redirect not in ALLOWED_REDIRECTS
                or kw.get("challenge_method", "S256") != "S256"):
            _logger.info("Odoo Go sign-in: malformed start request from %s", key[1])
            return _failed_page()
        Handoff = request.env["odoo.go.auth.handoff"].sudo()
        Handoff._gc_expired()
        _record, handoff_key, browser_token = Handoff._start(challenge, state, redirect, key[1])
        _logger.info("Odoo Go sign-in: handoff started from %s", key[1])
        finish = "/odoo_go/auth/finish?" + urlencode({"h": handoff_key})
        # optional provider=<auth.oauth.provider id>: skip Odoo's login page and go straight to that provider
        # (one tap from "Continue with Google" in the app); unknown/disabled provider → the login page as usual
        auth_link = _provider_auth_link(provider, finish) if provider else None
        if auth_link:
            response = request.redirect(auth_link, 303, local=False)
            response.autocorrect_location_header = False
        else:
            response = request.redirect("/web/login?" + urlencode({"redirect": finish}), 303)
        response.set_cookie(BROWSER_COOKIE, browser_token, max_age=600, path=COOKIE_PATH, httponly=True,
                            samesite="Lax", secure=request.httprequest.scheme == "https")
        response.headers["Cache-Control"] = "no-store"
        return response

    @http.route("/odoo_go/auth/finish", type="http", auth="user", methods=["GET"], csrf=False, sitemap=False)
    def auth_finish(self, h=None, **kw):
        Handoff = request.env["odoo.go.auth.handoff"].sudo()
        record = Handoff._find_open(h, request.httprequest.cookies.get(BROWSER_COOKIE))
        if not record:
            _logger.info("Odoo Go sign-in: finish refused for uid %s (unknown, expired, used or other browser)",
                         request.env.uid)
            return _failed_page()
        code = record._mint_code(request.env.user)
        _logger.info("Odoo Go sign-in: one-time code issued for uid %s", request.env.uid)
        target = "%s?%s" % (record.redirect_uri, urlencode({"code": code, "state": record.state, "db": request.db}))
        # werkzeug's redirect, not request.redirect: the target is the app's custom scheme, not a local URL
        response = werkzeug.utils.redirect(target, 302)
        response.autocorrect_location_header = False
        response.headers["Cache-Control"] = "no-store"
        response.delete_cookie(BROWSER_COOKIE, path=COOKIE_PATH)
        return response

    @http.route("/odoo_go/auth/exchange", type=JSON, auth="public", methods=["POST"], csrf=False, sitemap=False)
    def auth_exchange(self, code=None, verifier=None, **kw):
        key = _client_key()
        if EXCHANGE_FAILURES.blocked(key) or not EXCHANGE_LIMIT.hit(key):
            _logger.warning("Odoo Go sign-in: exchange rate limit hit from %s", key[1])
            return {"ok": False, "error": "rate_limited"}
        user, reason = request.env["odoo.go.auth.handoff"].sudo()._consume(code, verifier)
        if not user:
            EXCHANGE_FAILURES.hit(key)
            _logger.info("Odoo Go sign-in: exchange refused from %s (%s)", key[1], reason)
            return {"ok": False, "error": "invalid_grant"}
        new_login_session(request, user)
        _logger.info("Odoo Go sign-in: new session created for uid %s from %s", user.id, key[1])
        return {"ok": True, "uid": user.id, "db": request.db}
