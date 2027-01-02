# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
""""Connect your phone" (docs/DESIGN.md §14.1): QR page, refresh, exchange_qr, team page, roll-out wizard."""
import json
import re
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import HttpCase, new_test_user

from ..compat import CHANNEL_MODEL
from ..controllers import auth as auth_ctrl
from ..controllers import connect as connect_ctrl
from ..compat import get_param
from ..models.odoo_go_connect import landing_link
from ..qr import qr_matrix, qr_svg

APP_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) OdooGo/1.0"


@tagged("post_install", "-at_install", "mobile_push", "odoo_go_connect")
class TestConnect(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.alice = new_test_user(cls.env, "qr_alice", groups="base.group_user", password="alice-pw-123",
                                  name="Alice QR")
        cls.bob = new_test_user(cls.env, "qr_bob", groups="base.group_user", password="bob-pw-123", name="Bob QR")
        cls.admin_user = new_test_user(cls.env, "qr_admin", groups="base.group_user,base.group_system",
                                       password="admin-pw-123", name="Admin QR")
        cls.portal = new_test_user(cls.env, "qr_portal", groups="base.group_portal", password="portal-pw-123")

    def setUp(self):
        super().setUp()
        for limiter in (auth_ctrl.EXCHANGE_LIMIT, auth_ctrl.EXCHANGE_FAILURES, connect_ctrl.MINT_LIMIT):
            limiter.reset()
            self.addCleanup(limiter.reset)

    @property
    def Code(self):
        return self.env["odoo.go.connect.code"].sudo()

    def exchange(self, code, ua=APP_UA):
        self.opener.cookies.set("session_id", None)
        response = self.url_open("/odoo_go/auth/exchange_qr", data=json.dumps(
            {"jsonrpc": "2.0", "method": "call", "params": {"code": code}, "id": 1}),
            headers={"Content-Type": "application/json", "User-Agent": ua})
        self.assertEqual(response.status_code, 200, response.text[:300])
        return response.json()["result"], response.cookies.get("session_id")

    def session_uid(self, sid):
        self.opener.cookies.set("session_id", None)
        self.opener.cookies.set("session_id", sid)
        body = self.url_open("/web/session/get_session_info", data=json.dumps(
            {"jsonrpc": "2.0", "method": "call", "params": {}, "id": 1}),
            headers={"Content-Type": "application/json"}).json()
        return body.get("result", {}).get("uid")

    # ------------------------------------------------------------------ QR encoder
    def test_qr_svg(self):
        link = landing_link("https://mycompany.example.com/", "db1", "c" * 43, "Alice Q")
        self.assertTrue(link.startswith("https://odoo.neos-technologies.co.uk/c#v=1&u=https%3A%2F%2Fmycompany"
                                        ".example.com&d=db1&c=" + "c" * 43 + "&n=Alice%20Q"), link)
        matrix = qr_matrix(link)
        n = len(matrix)
        self.assertEqual((n - 17) % 4, 0, "QR sizes are 21, 25, 29, ...")
        # finder patterns: dark 7x7 ring in three corners
        for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):
            self.assertTrue(all(matrix[r0][c0 + i] and matrix[r0 + 6][c0 + i] for i in range(7)))
            self.assertFalse(matrix[r0 + 1][c0 + 1])
            self.assertTrue(matrix[r0 + 3][c0 + 3])
        svg = qr_svg(link, size=200, title="<x>")
        self.assertTrue(svg.startswith("<svg") and 'viewBox="0 0 %d %d"' % (n + 8, n + 8) in svg)
        self.assertIn("&lt;x&gt;", svg)

    # ------------------------------------------------------------------ page
    def test_page_requires_login(self):
        response = self.url_open("/odoo_go/connect", allow_redirects=False)
        self.assertIn(response.status_code, (302, 303))
        self.assertIn("/web/login", response.headers["Location"])

    def test_page_shows_qr_and_mints_code(self):
        self.authenticate("qr_alice", "alice-pw-123")
        before = self.Code.search_count([("user_id", "=", self.alice.id)])
        response = self.url_open("/odoo_go/connect")
        self.assertEqual(response.status_code, 200)
        self.assertIn("<svg", response.text)
        self.assertIn("Alice QR", response.text)
        self.assertIn(self.env.cr.dbname, response.text)
        self.assertEqual(response.headers.get("Cache-Control"), "no-store")
        self.assertEqual(self.Code.search_count([("user_id", "=", self.alice.id)]), before + 1)
        code = self.Code.search([("user_id", "=", self.alice.id)], limit=1)
        lifetime = code.expires_at - fields.Datetime.now()
        self.assertTrue(timedelta(seconds=100) < lifetime <= timedelta(seconds=120), lifetime)
        self.assertNotIn(code.code_hash, response.text)

    def test_refresh(self):
        self.authenticate("qr_alice", "alice-pw-123")
        response = self.url_open("/odoo_go/connect/code")
        data = response.json()
        self.assertTrue(data["svg"].startswith("<svg"))
        self.assertEqual(data["refresh_in"], 90)
        self.assertEqual(data["expires_in"], 120)

    def test_portal_user_refused(self):
        self.authenticate("qr_portal", "portal-pw-123")
        self.assertEqual(self.url_open("/odoo_go/connect").status_code, 403)
        self.assertFalse(self.Code.search([("user_id", "=", self.portal.id)]))

    def test_mint_rate_limit(self):
        self.authenticate("qr_alice", "alice-pw-123")
        with patch.object(connect_ctrl, "MINT_LIMIT", auth_ctrl.RateLimiter(2, 600)):
            self.assertEqual(self.url_open("/odoo_go/connect/code").status_code, 200)
            self.assertEqual(self.url_open("/odoo_go/connect/code").status_code, 200)
            self.assertEqual(self.url_open("/odoo_go/connect/code").status_code, 429)

    # ------------------------------------------------------------------ exchange
    def test_exchange_creates_session_once(self):
        code = self.Code._mint(self.alice)
        result, sid = self.exchange(code)
        self.assertEqual(result, {"ok": True, "uid": self.alice.id, "db": self.env.cr.dbname, "name": "Alice QR"})
        self.assertEqual(self.session_uid(sid), self.alice.id)
        self.assertEqual(self.exchange(code)[0], {"ok": False, "error": "invalid_grant"}, "single use")

    def test_exchange_code_from_page_link(self):
        """The code inside the page's QR link works (decode the link from the matrix's source text)."""
        self.authenticate("qr_alice", "alice-pw-123")
        with patch.object(connect_ctrl, "qr_svg", side_effect=lambda text, **kw: "<svg data-link='%s'/>" % text):
            page = self.url_open("/odoo_go/connect").text
        link = re.search(r"data-link='([^']+)'", page).group(1)
        fragment = parse_qs(link.split("#", 1)[1])
        self.assertEqual(fragment["d"], [self.env.cr.dbname])
        self.assertEqual(fragment["n"], ["Alice QR"])
        base = get_param(self.env["ir.config_parameter"].sudo(), "web.base.url").rstrip("/")
        self.assertEqual(fragment["u"], [base])
        result, _sid = self.exchange(fragment["c"][0])
        self.assertEqual(result["uid"], self.alice.id)

    def test_exchange_requires_app_user_agent(self):
        code = self.Code._mint(self.alice)
        self.assertEqual(self.exchange(code, ua="Mozilla/5.0 Chrome/140")[0], {"ok": False, "error": "invalid_grant"})
        self.assertEqual(self.exchange(code)[0]["ok"], True, "a refused UA does not burn the code")

    def test_exchange_expired_or_archived(self):
        code = self.Code._mint(self.alice)
        self.Code.search([("user_id", "=", self.alice.id)]).write({"expires_at": fields.Datetime.now() - timedelta(seconds=1)})
        self.assertEqual(self.exchange(code)[0]["error"], "invalid_grant")
        code = self.Code._mint(self.bob)
        self.bob.active = False
        self.assertEqual(self.exchange(code)[0]["error"], "invalid_grant")
        self.assertEqual(self.exchange("x")[0]["error"], "invalid_grant")

    def test_exchange_rate_limit(self):
        with patch.object(auth_ctrl, "EXCHANGE_FAILURES", auth_ctrl.RateLimiter(2, 600)):
            self.assertEqual(self.exchange("y" * 43)[0]["error"], "invalid_grant")
            self.assertEqual(self.exchange("y" * 43)[0]["error"], "invalid_grant")
            self.assertEqual(self.exchange(self.Code._mint(self.alice))[0]["error"], "rate_limited")

    def test_gc(self):
        self.Code._mint(self.alice)
        self.Code.search([]).write({"expires_at": fields.Datetime.now() - timedelta(seconds=1)})
        self.Code._gc_expired()
        self.assertFalse(self.Code.search([]))

    # ------------------------------------------------------------------ team page and roll-out
    def test_team_page_admin_only(self):
        self.authenticate("qr_alice", "alice-pw-123")
        self.assertEqual(self.url_open("/odoo_go/connect/team").status_code, 403)
        self.authenticate("qr_admin", "admin-pw-123")
        response = self.url_open("/odoo_go/connect/team")
        self.assertEqual(response.status_code, 200)
        self.assertIn("<svg", response.text)
        self.assertIn("odoo.neos-technologies.co.uk/c#v=1&amp;u=", response.text)
        self.assertNotIn("&amp;c=", response.text, "no sign-in code on the team page")

    def test_rollout_sends_only_on_action(self):
        Rollout = self.env["odoo.go.rollout"].with_user(self.admin_user)
        group = self.env["res.groups"].create({"name": "Odoo Go testers"})
        # a portal user in the group is skipped too (Odoo 20 already refuses linking one through user_ids' domain)
        group.write({("user_ids" if "user_ids" in group._fields else "users"): [(4, self.bob.id), (4, self.portal.id)]})
        Message = self.env["mail.message"].sudo()
        before = Message.search_count([("model", "=", CHANNEL_MODEL), ("author_id", "=", self.admin_user.partner_id.id)])
        wizard = Rollout.create({"user_ids": [(6, 0, [self.alice.id, self.admin_user.id])],
                                 "group_ids": [(6, 0, [group.id])]})
        self.assertEqual(wizard.recipient_count, 2, "Alice + Bob; never yourself or portal users")
        self.assertIn("odoo.neos-technologies.co.uk/c#v=1&u=", wizard.invite_link)
        self.assertEqual(Message.search_count([("model", "=", CHANNEL_MODEL),
                                               ("author_id", "=", self.admin_user.partner_id.id)]), before,
                         "creating the wizard sends nothing")
        action = wizard.action_send()
        self.assertEqual(action["params"]["type"], "success")
        sent = Message.search([("model", "=", CHANNEL_MODEL), ("author_id", "=", self.admin_user.partner_id.id)])
        self.assertEqual(len(sent) - before, 2)
        channels = self.env[CHANNEL_MODEL].sudo().browse(sent.mapped("res_id"))
        self.assertEqual(set(channels.mapped("channel_type")), {"chat"})
        self.assertIn("Connect your phone", sent[0].body)
        self.assertEqual(wizard.action_open_team_page()["url"], "/odoo_go/connect/team")

    def test_rollout_needs_recipients(self):
        wizard = self.env["odoo.go.rollout"].with_user(self.admin_user).create({})
        with self.assertRaises(UserError):
            wizard.action_send()

    def test_user_menu_asset_and_settings(self):
        arch = self.env["res.config.settings"].get_views([(False, "form")])["views"]["form"]["arch"]
        self.assertIn('name="%s"' % self.env.ref("mobile_push_connector.action_odoo_go_rollout").id, arch)
        self.authenticate("qr_alice", "alice-pw-123")
        self.assertEqual(self.url_open("/mobile_push_connector/static/src/js/user_menu.js").status_code, 200)
