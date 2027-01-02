# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
"""Opt-in (apps.odoo.com: "get a user opt-in before transmitting data"): with "Send notifications to phones via the
Odoo Go relay" off — the default after installation — nothing at all reaches the relay, while phones can still
register and the sign-in handoff keeps working."""
import json

from odoo import Command
from odoo.tests import tagged
from odoo.tests.common import HttpCase, new_test_user

from .common import APP_ID, PushTestMixin
from ..compat import CHANNEL_MODEL, get_param, set_param


@tagged("post_install", "-at_install", "mobile_push")
class TestOptIn(PushTestMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.alice.password = "alice-pw-123"
        cls.admin_user = new_test_user(cls.env, "mp_optin_admin", groups="base.group_user,base.group_system",
                                       password="admin-pw-123")

    def setUp(self):
        super().setUp()
        self.icp = self.env["ir.config_parameter"].sudo()
        set_param(self.icp, "mobile_push.relay_enabled", False)

    @property
    def Service(self):
        return self.env["mobile.push.service"]

    def rpc(self, route, params=None):
        response = self.url_open(
            route, data=json.dumps({"jsonrpc": "2.0", "method": "call", "params": params or {}, "id": 1}),
            headers={"Content-Type": "application/json"})
        body = response.json()
        self.assertNotIn("error", body, body.get("error"))
        return body["result"]

    def _chat(self):
        Channel = self.env[CHANNEL_MODEL].with_user(self.alice).sudo()
        chat = Channel.search([("channel_type", "=", "chat"),
                               ("channel_member_ids.partner_id", "=", self.alice.partner_id.id),
                               ("channel_member_ids.partner_id", "=", self.bob.partner_id.id)], limit=1)
        return chat or Channel.create({
            "name": "optin-dm", "channel_type": "chat",
            "channel_member_ids": [Command.create({"partner_id": u.partner_id.id}) for u in (self.alice | self.bob)],
        })

    def test_off_by_default_after_install(self):
        # the module never sets the parameter itself: a fresh install starts with it unset (= off)
        self.assertFalse(self.env["ir.model.data"].search([("module", "=", "mobile_push_connector"),
                                                           ("model", "=", "ir.config_parameter")]))
        settings = self.env["res.config.settings"].create({})
        self.assertFalse(settings.mobile_push_relay_enabled)

    def test_nothing_built_or_sent_when_off(self):
        self._chat().with_user(self.alice).message_post(body="secret", message_type="comment",
                                                         subtype_xmlid="mail.mt_comment")
        activity_type = self.env.ref("mail.mail_activity_data_todo")
        self.env["mail.activity"].with_user(self.alice).create({
            "res_model_id": self.env["ir.model"]._get_id("res.partner"), "res_id": self.bob.partner_id.id,
            "activity_type_id": activity_type.id, "user_id": self.bob.id, "summary": "call"})
        self.assertEqual(self.pending(), [])
        self.assertEqual(self.relay.calls, [])

    def test_send_and_test_refused_without_any_http_call(self):
        result = self.Service._send_test(self.bob)
        self.assertEqual(result, {"ok": False, "sent": 0, "error": "relay_disabled", "results": []})
        results = self.Service._send([{"token": "t", "_device_id": self.bob_dev.id, "data": {}}])
        self.assertEqual(results[0]["error"], "relay_disabled")
        self.assertEqual(self.relay.calls, [], "no registration, no send")
        self.assertFalse(get_param(self.icp, "mobile_push.relay_key"))

    def test_queued_rows_dropped_not_sent_when_off(self):
        Queue = self.env["mobile.push.queue"].sudo()
        Queue.create({"device_id": self.bob_dev.id, "payload": json.dumps({"title": "x", "body": "y", "data": {}})})
        Queue._cron_retry()
        self.assertFalse(Queue.search([]))
        self.assertEqual(self.relay.calls, [])

    def test_switching_off_in_settings_purges_queue(self):
        set_param(self.icp, "mobile_push.relay_enabled", "True")
        Queue = self.env["mobile.push.queue"].sudo()
        Queue.create({"device_id": self.bob_dev.id, "payload": "{}"})
        self.env["res.config.settings"].create({"mobile_push_relay_enabled": False}).execute()
        self.assertFalse(self.Service._relay_enabled())
        self.assertFalse(Queue.search([]))
        self.env["res.config.settings"].create({"mobile_push_relay_enabled": True}).execute()
        self.assertTrue(self.Service._relay_enabled())

    def test_settings_test_button_explains(self):
        action = self.env["res.config.settings"].with_user(self.admin_user).create({}).action_mobile_push_test()
        self.assertEqual(action["params"]["type"], "warning")
        self.assertIn("Send notifications to phones via the Odoo Go relay", action["params"]["message"])

    def test_settings_view_explains_data(self):
        arch = self.env["res.config.settings"].get_views([(False, "form")])["views"]["form"]["arch"]
        self.assertIn("mobile_push_relay_enabled", arch)
        self.assertIn("mobile_push_data_notice", arch)
        self.assertIn("push token", arch)

    def test_info_and_register_when_off(self):
        self.authenticate("mp_alice", "alice-pw-123")
        info = self.rpc("/mobile_push/info")
        self.assertFalse(info["relay_enabled"])
        self.assertTrue(info["needs_admin_opt_in"])
        self.assertFalse(info["can_enable"])
        result = self.rpc("/mobile_push/register", {"token": "tok-optin-aaaaaaaaaa", "platform": "ios",
                                                    "app_id": APP_ID, "environment": "sandbox"})
        self.assertTrue(result["ok"])
        self.assertFalse(result["relay_enabled"])
        self.assertEqual(self.rpc("/mobile_push/test")["error"], "relay_disabled")
        self.assertEqual(self.relay.calls, [])
        self.authenticate("mp_optin_admin", "admin-pw-123")
        self.assertTrue(self.rpc("/mobile_push/info")["can_enable"])

    def test_sign_in_handoff_needs_no_opt_in(self):
        response = self.url_open("/odoo_go/auth/info")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["handoff"])
        self.assertEqual(self.relay.calls, [])

    def test_settings_show_device_count(self):
        expected = self.env["mobile.push.device"].sudo().search_count([("active", "=", True)])
        self.assertGreaterEqual(expected, 2)
        vals = self.env["res.config.settings"].default_get(["mobile_push_device_count"])
        self.assertEqual(vals["mobile_push_device_count"], expected)
