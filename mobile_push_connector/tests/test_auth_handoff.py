# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
"""Sign-in handoff (docs/DESIGN.md §12.1): /odoo_go/auth/info, /start, /finish, /exchange."""
import json
import re
import secrets
from datetime import timedelta
from unittest.mock import patch
import unittest
from urllib.parse import parse_qs, unquote_plus, urlsplit

from odoo import fields
from odoo.tests import tagged
from odoo.tests.common import HttpCase, new_test_user

from ..controllers import auth as auth_ctrl
from ..models.odoo_go_auth_handoff import pkce_s256


def new_pkce():
    verifier = secrets.token_urlsafe(48)  # 64 chars, RFC 7636 §4.1
    return verifier, pkce_s256(verifier)


@tagged("post_install", "-at_install", "mobile_push", "odoo_go_auth")
class TestAuthHandoff(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.alice = new_test_user(cls.env, "go_alice", groups="base.group_user", password="alice-pw-123",
                                  name="Alice Handoff")
        cls.bob = new_test_user(cls.env, "go_bob", groups="base.group_user", password="bob-pw-123",
                                name="Bob Handoff")

    def setUp(self):
        super().setUp()
        for limiter in (auth_ctrl.START_LIMIT, auth_ctrl.EXCHANGE_LIMIT, auth_ctrl.EXCHANGE_FAILURES):
            limiter.reset()
            self.addCleanup(limiter.reset)

    # ----------------------------------------------------------------------------------------------- helpers
    def _jar_swap(self, sid):
        """Put ``sid`` (or nothing) as the opener's session cookie; return the previous one."""
        jar = self.opener.cookies
        previous = None
        for cookie in jar:
            if cookie.name == "session_id":
                previous = cookie.value
        jar.set("session_id", None)
        if sid:
            jar.set("session_id", sid)
        return previous

    def as_client(self, sid, func):
        """Run ``func`` with only ``sid`` as session cookie (the app's own cookie jar), restore the browser's
        cookie afterwards. Returns ``(response, session cookie set by the response or None)``."""
        browser_sid = self._jar_swap(sid)
        try:
            response = func()
            new_sid = response.cookies.get("session_id")
        finally:
            self._jar_swap(browser_sid)
        return response, new_sid

    def rpc(self, route, params=None):
        return self.url_open(
            route, data=json.dumps({"jsonrpc": "2.0", "method": "call", "params": params or {}, "id": 1}),
            headers={"Content-Type": "application/json"},
        )

    def start(self, challenge, state="st-" + "x" * 16, **extra):
        query = dict(challenge=challenge, state=state, redirect="odoogo://auth", **extra)
        response = self.url_open("/odoo_go/auth/start?" + "&".join("%s=%s" % kv for kv in query.items()),
                                 allow_redirects=False)
        return response

    def handoff_from(self, start_response):
        self.assertEqual(start_response.status_code, 303, start_response.text[:300])
        location = urlsplit(start_response.headers["Location"])
        self.assertEqual(location.path, "/web/login")
        redirect = parse_qs(location.query)["redirect"][0]
        self.assertTrue(redirect.startswith("/odoo_go/auth/finish?h="), redirect)
        return parse_qs(urlsplit(redirect).query)["h"][0]

    def finish(self, handoff):
        return self.url_open("/odoo_go/auth/finish?h=" + handoff, allow_redirects=False)

    def code_from(self, finish_response, state="st-" + "x" * 16):
        self.assertEqual(finish_response.status_code, 302, finish_response.text[:300])
        location = finish_response.headers["Location"]
        self.assertTrue(location.startswith("odoogo://auth?"), location)
        query = parse_qs(urlsplit(location).query)
        self.assertEqual(query["state"], [state])
        self.assertEqual(query["db"], [self.env.cr.dbname])
        return query["code"][0]

    def browser_handoff(self, login="go_alice", password="alice-pw-123"):
        """Signed-in browser runs start + finish. Returns (code, verifier, handoff)."""
        verifier, challenge = new_pkce()
        self.opener.cookies.set(auth_ctrl.BROWSER_COOKIE, None)
        handoff = self.handoff_from(self.start(challenge))
        if login:
            # authenticate() replaces the opener (and its cookies): keep the binding cookie
            binding = self.binding()
            self.authenticate(login, password)
            self.set_binding(binding)
        return self.code_from(self.finish(handoff)), verifier, handoff

    def exchange(self, code, verifier, sid=None):
        response, new_sid = self.as_client(sid, lambda: self.rpc("/odoo_go/auth/exchange",
                                                                  {"code": code, "verifier": verifier}))
        self.assertEqual(response.status_code, 200, response.text[:300])
        body = response.json()
        self.assertNotIn("error", body, body.get("error"))
        return body["result"], new_sid

    def session_info(self, sid):
        response, _ = self.as_client(sid, lambda: self.rpc("/web/session/get_session_info"))
        return response.json()

    def assertExpired(self, body):
        self.assertIn("error", body, body)
        self.assertEqual(body["error"]["code"], 100)
        self.assertTrue(body["error"]["data"]["name"].endswith(".SessionExpiredException"),
                        body["error"]["data"]["name"])

    def binding(self):
        return next((c.value for c in self.opener.cookies if c.name == auth_ctrl.BROWSER_COOKIE), None)

    def set_binding(self, value):
        self.opener.cookies.set(auth_ctrl.BROWSER_COOKIE, None)
        self.opener.cookies.set(auth_ctrl.BROWSER_COOKIE, value, path=auth_ctrl.COOKIE_PATH)

    def assertNotSignedIn(self, sid):
        """A failed exchange may leave Odoo's usual anonymous session cookie, never a signed-in one."""
        if sid:
            self.assertExpired(self.session_info(sid))

    def browser_sid(self):
        return next((c.value for c in self.opener.cookies if c.name == "session_id"), None)

    # ----------------------------------------------------------------------------------------------- tests
    def test_info(self):
        response = self.url_open("/odoo_go/auth/info")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"version": "1", "handoff": True})

    def test_happy_path_with_real_login_form(self):
        """start → Odoo's own login form (unauthenticated browser) → finish → odoogo:// → exchange."""
        verifier, challenge = new_pkce()
        start = self.start(challenge)
        handoff = self.handoff_from(start)
        self.assertIn(auth_ctrl.BROWSER_COOKIE, start.headers.get("Set-Cookie", ""))
        login_url = start.headers["Location"]
        page = self.url_open(login_url)
        self.assertEqual(page.status_code, 200)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        redirect = parse_qs(urlsplit(login_url).query)["redirect"][0]
        login = self.url_open("/web/login", data={"csrf_token": csrf, "login": "go_alice",
                                                  "password": "alice-pw-123", "redirect": redirect},
                              allow_redirects=False)
        self.assertIn(login.status_code, (302, 303), login.text[:300])
        self.assertIn("/odoo_go/auth/finish?h=" + handoff, login.headers["Location"])
        browser_sid = self.browser_sid()
        code = self.code_from(self.finish(handoff))

        result, app_sid = self.exchange(code, verifier)
        self.assertEqual(result, {"ok": True, "uid": self.alice.id, "db": self.env.cr.dbname})
        self.assertTrue(app_sid, "exchange sets a session cookie")
        self.assertNotEqual(app_sid, browser_sid, "a new session, not the browser's")
        info = self.session_info(app_sid)
        self.assertNotIn("error", info, info)
        self.assertEqual(info["result"]["uid"], self.alice.id)
        self.assertEqual(info["result"]["db"], self.env.cr.dbname)
        # the browser's own session is untouched
        self.assertEqual(self.session_info(browser_sid)["result"]["uid"], self.alice.id)
        # the app session works for the addon's own auth=user routes too
        response, _ = self.as_client(app_sid, lambda: self.rpc("/mobile_push/info"))
        self.assertEqual(response.json()["result"]["version"], "1.0")
        # one-time: the handoff row is gone
        self.assertFalse(self.env["odoo.go.auth.handoff"].sudo().search([("handoff_key", "=", handoff)]))

    def test_already_signed_in_browser(self):
        code, verifier, _h = self.browser_handoff()
        result, app_sid = self.exchange(code, verifier)
        self.assertTrue(result["ok"])
        self.assertEqual(self.session_info(app_sid)["result"]["uid"], self.alice.id)

    def test_wrong_verifier_burns_code(self):
        code, verifier, _h = self.browser_handoff()
        other, _ = new_pkce()
        result, sid = self.exchange(code, other)
        self.assertEqual(result, {"ok": False, "error": "invalid_grant"})
        self.assertNotSignedIn(sid)
        result, _ = self.exchange(code, verifier)
        self.assertEqual(result, {"ok": False, "error": "invalid_grant"}, "a code is burnt by a failed attempt")

    def test_reused_code(self):
        code, verifier, _h = self.browser_handoff()
        self.assertTrue(self.exchange(code, verifier)[0]["ok"])
        result, sid = self.exchange(code, verifier)
        self.assertEqual(result, {"ok": False, "error": "invalid_grant"})
        self.assertNotSignedIn(sid)

    def test_expired_code(self):
        code, verifier, handoff = self.browser_handoff()
        record = self.env["odoo.go.auth.handoff"].sudo().search([("handoff_key", "=", handoff)])
        record.write({"code_expires": fields.Datetime.now() - timedelta(seconds=1)})
        self.assertEqual(self.exchange(code, verifier)[0], {"ok": False, "error": "invalid_grant"})

    def test_code_lifetime_is_120s(self):
        before = fields.Datetime.now()
        _code, _verifier, handoff = self.browser_handoff()
        record = self.env["odoo.go.auth.handoff"].sudo().search([("handoff_key", "=", handoff)])
        self.assertEqual(record.user_id, self.alice)
        self.assertLessEqual(record.code_expires, before + timedelta(seconds=122))
        self.assertGreaterEqual(record.code_expires, before + timedelta(seconds=118))
        self.assertNotIn(_code, json.dumps(record.read()[0], default=str), "the code is stored hashed only")

    def test_code_for_another_handoff(self):
        code_a, verifier_a, _ = self.browser_handoff()
        code_b, verifier_b, _ = self.browser_handoff()
        self.assertEqual(self.exchange(code_a, verifier_b)[0], {"ok": False, "error": "invalid_grant"})
        result, sid = self.exchange(code_b, verifier_b)
        self.assertTrue(result["ok"])
        self.assertEqual(self.session_info(sid)["result"]["uid"], self.alice.id)

    def test_expired_handoff(self):
        verifier, challenge = new_pkce()
        handoff = self.handoff_from(self.start(challenge))
        self.env["odoo.go.auth.handoff"].sudo().search([("handoff_key", "=", handoff)]).write(
            {"expires_at": fields.Datetime.now() - timedelta(seconds=1)})
        binding = self.binding()
        self.authenticate("go_alice", "alice-pw-123")
        self.set_binding(binding)
        response = self.finish(handoff)
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("odoogo://", response.text)

    def test_finish_needs_the_browser_that_started(self):
        verifier, challenge = new_pkce()
        handoff = self.handoff_from(self.start(challenge))
        self.authenticate("go_alice", "alice-pw-123")  # fresh opener: no binding cookie
        response = self.finish(handoff)
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("Location", response.headers)

    def test_finish_only_once(self):
        verifier, challenge = new_pkce()
        handoff = self.handoff_from(self.start(challenge))
        binding = self.binding()
        self.authenticate("go_alice", "alice-pw-123")
        self.set_binding(binding)
        self.code_from(self.finish(handoff))
        self.set_binding(binding)
        self.assertEqual(self.finish(handoff).status_code, 400)

    def test_unauthenticated_finish_redirects_to_login(self):
        verifier, challenge = new_pkce()
        handoff = self.handoff_from(self.start(challenge))
        response = self.finish(handoff)
        self.assertIn(response.status_code, (302, 303))
        location = urlsplit(response.headers["Location"])
        self.assertEqual(location.path, "/web/login")
        self.assertIn("/odoo_go/auth/finish?h=" + handoff, parse_qs(location.query)["redirect"][0])

    def test_start_validation(self):
        _verifier, challenge = new_pkce()
        self.assertEqual(self.start("short").status_code, 400)
        self.assertEqual(self.start(challenge, state="a").status_code, 400)
        self.assertEqual(self.start(challenge, challenge_method="plain").status_code, 400)
        bad = self.url_open("/odoo_go/auth/start?challenge=%s&state=%s&redirect=https://evil.example/x"
                            % (challenge, "s" * 16), allow_redirects=False)
        self.assertEqual(bad.status_code, 400)
        self.assertFalse(self.env["odoo.go.auth.handoff"].sudo().search_count([]))

    def test_exchange_malformed(self):
        for params in ({}, {"code": 1, "verifier": 2}, {"code": "x" * 40, "verifier": "short"},
                       {"code": "x" * 40, "verifier": "é" * 50}):
            result, sid = self.as_client(None, lambda: self.rpc("/odoo_go/auth/exchange", params))
            self.assertEqual(result.json()["result"], {"ok": False, "error": "invalid_grant"}, params)
            self.assertNotSignedIn(sid)

    def test_exchange_rate_limit(self):
        with patch.object(auth_ctrl, "EXCHANGE_FAILURES", auth_ctrl.RateLimiter(3, 600)):
            for _i in range(3):
                self.assertEqual(self.exchange("y" * 43, "z" * 43)[0]["error"], "invalid_grant")
            code, verifier, _h = self.browser_handoff()
            self.assertEqual(self.exchange(code, verifier)[0], {"ok": False, "error": "rate_limited"})

    def test_start_rate_limit(self):
        with patch.object(auth_ctrl, "START_LIMIT", auth_ctrl.RateLimiter(2, 600)):
            _v, challenge = new_pkce()
            self.assertEqual(self.start(challenge).status_code, 303)
            self.assertEqual(self.start(challenge).status_code, 303)
            self.assertEqual(self.start(challenge).status_code, 429)

    def test_browser_logout_keeps_app_session(self):
        code, verifier, _h = self.browser_handoff()
        browser_sid = self.browser_sid()
        _result, app_sid = self.exchange(code, verifier)
        self.assertEqual(self.rpc("/web/session/destroy").status_code, 200)  # browser signs out
        self.assertExpired(self.session_info(browser_sid))
        self.assertEqual(self.session_info(app_sid)["result"]["uid"], self.alice.id)

    def test_app_logout_keeps_browser_session(self):
        code, verifier, _h = self.browser_handoff()
        browser_sid = self.browser_sid()
        _result, app_sid = self.exchange(code, verifier)
        self.as_client(app_sid, lambda: self.rpc("/web/session/destroy"))  # app signs out
        self.assertExpired(self.session_info(app_sid))
        self.assertEqual(self.session_info(browser_sid)["result"]["uid"], self.alice.id)

    def test_password_change_invalidates_app_session(self):
        code, verifier, _h = self.browser_handoff()
        _result, app_sid = self.exchange(code, verifier)
        self.assertEqual(self.session_info(app_sid)["result"]["uid"], self.alice.id)
        self.alice.password = "alice-new-pw-456"
        self.assertExpired(self.session_info(app_sid))

    def test_archived_user_cannot_exchange(self):
        code, verifier, _h = self.browser_handoff()
        self.alice.active = False
        self.assertEqual(self.exchange(code, verifier)[0], {"ok": False, "error": "invalid_grant"})

    def test_exchange_ignores_existing_app_cookie(self):
        """A stale/other session cookie sent along is neither reused nor modified."""
        code_b, verifier_b, _ = self.browser_handoff("go_bob", "bob-pw-123")
        _result, bob_app_sid = self.exchange(code_b, verifier_b)
        code, verifier, _h = self.browser_handoff()
        result, app_sid = self.exchange(code, verifier, sid=bob_app_sid)
        self.assertEqual(result["uid"], self.alice.id)
        self.assertNotEqual(app_sid, bob_app_sid)
        self.assertEqual(self.session_info(app_sid)["result"]["uid"], self.alice.id)
        self.assertEqual(self.session_info(bob_app_sid)["result"]["uid"], self.bob.id)

    def test_gc(self):
        _verifier, challenge = new_pkce()
        handoff = self.handoff_from(self.start(challenge))
        Handoff = self.env["odoo.go.auth.handoff"].sudo()
        record = Handoff.search([("handoff_key", "=", handoff)])
        record.write({"expires_at": fields.Datetime.now() - timedelta(hours=1)})
        Handoff._gc_expired()
        self.assertFalse(record.exists())


@tagged("post_install", "-at_install", "mobile_push", "odoo_go_auth")
class TestAuthHandoffProvider(HttpCase):
    """/odoo_go/auth/start?provider=<auth.oauth.provider id>: straight to the provider, like the login button."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "auth.oauth.provider" not in cls.env:
            raise unittest.SkipTest("auth_oauth not installed")
        cls.provider = cls.env["auth.oauth.provider"].sudo().create({
            "name": "Test SSO", "body": "Sign in with Test SSO", "client_id": "test-client",
            "auth_endpoint": "https://sso.example.test/authorize", "validation_endpoint": "https://sso.example.test/ui",
            "scope": "openid email", "enabled": True,
        })
        cls.sso_user = new_test_user(cls.env, "sso_jane", groups="base.group_user", name="Jane SSO")
        cls.sso_user.sudo().write({"oauth_provider_id": cls.provider.id, "oauth_uid": "jane-sub-1"})

    def setUp(self):
        super().setUp()
        for limiter in (auth_ctrl.START_LIMIT, auth_ctrl.EXCHANGE_LIMIT, auth_ctrl.EXCHANGE_FAILURES):
            limiter.reset()

    def start(self, provider):
        verifier, challenge = new_pkce()
        response = self.url_open("/odoo_go/auth/start?challenge=%s&state=%s&redirect=odoogo://auth&provider=%s"
                                 % (challenge, "st-" + "x" * 16, provider), allow_redirects=False)
        self.assertEqual(response.status_code, 303, response.text[:300])
        self.assertIn(auth_ctrl.BROWSER_COOKIE, response.headers.get("Set-Cookie", ""))
        return verifier, response.headers["Location"]

    def provider_url(self, location):
        """saas-20.1 links to /web/login-with/<id>, which redirects to the provider; 17-20 link directly."""
        if "/web/login-with/" in location:
            self.assertIn("/web/login-with/%s" % self.provider.id, location)
            response = self.url_open(location, allow_redirects=False)
            self.assertEqual(response.status_code, 303, response.text[:300])
            location = response.headers["Location"]
        return location

    def test_provider_goes_straight_to_provider(self):
        _verifier, location = self.start(self.provider.id)
        url = urlsplit(self.provider_url(location))
        self.assertEqual("%s://%s%s" % (url.scheme, url.netloc, url.path), "https://sso.example.test/authorize")
        query = parse_qs(url.query)
        self.assertEqual(query["client_id"], ["test-client"])
        self.assertEqual(query["redirect_uri"], [self.base_url() + "/auth_oauth/signin"])
        state = json.loads(query["state"][0])
        self.assertEqual(state["p"], self.provider.id)
        self.assertIn("/odoo_go/auth/finish?h=", unquote_plus(state["r"]))

    def test_provider_full_flow(self):
        """Provider callback → auth_oauth signs the browser in → finish → odoogo:// → exchange → app session."""
        verifier, location = self.start(self.provider.id)
        query = parse_qs(urlsplit(self.provider_url(location)).query)
        ResUsers = type(self.env["res.users"])
        with patch.object(ResUsers, "_auth_oauth_validate",
                          lambda self_, provider, token: {"user_id": "jane-sub-1", "email": "sso_jane@x.test"}):
            signin = self.url_open("/auth_oauth/signin?" + "&".join(
                ["access_token=fake-token", "token_type=Bearer", "state=" + query["state"][0].replace("&", "%26")
                 .replace("#", "%23").replace("+", "%2B").replace(" ", "%20")]), allow_redirects=False)
        self.assertIn(signin.status_code, (302, 303), signin.text[:300])
        finish = signin.headers["Location"]
        self.assertIn("/odoo_go/auth/finish?h=", finish)
        response = self.url_open(finish, allow_redirects=False)
        self.assertEqual(response.status_code, 302, response.text[:300])
        code = parse_qs(urlsplit(response.headers["Location"]).query)["code"][0]
        self.opener.cookies.set("session_id", None)
        result = self.url_open("/odoo_go/auth/exchange", data=json.dumps(
            {"jsonrpc": "2.0", "method": "call", "params": {"code": code, "verifier": verifier}, "id": 1}),
            headers={"Content-Type": "application/json"})
        self.assertEqual(result.json()["result"], {"ok": True, "uid": self.sso_user.id, "db": self.env.cr.dbname})
        sid = result.cookies.get("session_id")
        self.opener.cookies.set("session_id", None)
        self.opener.cookies.set("session_id", sid)
        info = self.url_open("/web/session/get_session_info", data=json.dumps(
            {"jsonrpc": "2.0", "method": "call", "params": {}, "id": 1}), headers={"Content-Type": "application/json"})
        self.assertEqual(info.json()["result"]["uid"], self.sso_user.id)

    def test_unknown_or_disabled_provider_shows_login_page(self):
        for provider in (999999, "abc"):
            _v, location = self.start(provider)
            self.assertEqual(urlsplit(location).path, "/web/login", provider)
        self.provider.enabled = False
        _v, location = self.start(self.provider.id)
        self.assertEqual(urlsplit(location).path, "/web/login")
