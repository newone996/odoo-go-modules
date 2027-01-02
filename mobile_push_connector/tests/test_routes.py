# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
import json

from odoo.tests import tagged
from odoo.tests.common import HttpCase, new_test_user

from .common import APP_ID, PushTestMixin
from ..compat import set_param


@tagged("post_install", "-at_install", "mobile_push")
class TestRoutes(PushTestMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # HttpCase.authenticate needs a known password
        cls.alice.password = "alice-pw-123"
        cls.bob.password = "bob-pw-123"
        cls.admin_user = new_test_user(cls.env, "mp_admin", groups="base.group_user,base.group_system",
                                       password="admin-pw-123")

    def rpc(self, route, params=None):
        response = self.url_open(
            route,
            data=json.dumps({"jsonrpc": "2.0", "method": "call", "params": params or {}, "id": 1}),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(response.status_code, 200, response.text[:500])
        body = response.json()
        self.assertNotIn("error", body, body.get("error"))
        return body["result"]

    def register(self, token, **kw):
        params = {"token": token, "platform": "ios", "app_id": APP_ID, "environment": "sandbox",
                  "device_name": "iPhone 16", "app_version": "1.0 (42)", "locale": "en_GB"}
        params.update(kw)
        return self.rpc("/mobile_push/register", params)

    def test_requires_login(self):
        response = self.url_open(
            "/mobile_push/info",
            data=json.dumps({"jsonrpc": "2.0", "method": "call", "params": {}, "id": 1}),
            headers={"Content-Type": "application/json"},
        )
        body = response.json()
        self.assertIn("error", body)
        # 17-19 "odoo.http.SessionExpiredException"; 20 "odoo.http.session.SessionExpiredException"; code 100 in all
        self.assertTrue(body["error"]["data"]["name"].endswith(".SessionExpiredException"), body["error"]["data"]["name"])
        self.assertEqual(body["error"]["code"], 100)

    def test_info(self):
        self.authenticate("mp_alice", "alice-pw-123")
        info = self.rpc("/mobile_push/info")
        self.assertEqual(info["version"], "1.0")
        self.assertTrue(info["relay_configured"])
        self.assertTrue(info["relay_enabled"])
        self.assertFalse(info["needs_admin_opt_in"])
        self.assertFalse(info["can_enable"])
        self.assertEqual(info["preferences"], {
            "chat": True, "mentions": True, "inbox": True, "activities": True,
            "hide_content": False, "hide_content_enforced": False,
        })

    def test_info_partner_ref(self):
        # DESIGN §10.3: "partner_ref" only when a valid reference is set; the key is absent otherwise
        icp = self.env["ir.config_parameter"].sudo()
        set_param(icp, "odoo_go.partner_ref", False)
        self.authenticate("mp_alice", "alice-pw-123")
        self.assertNotIn("partner_ref", self.rpc("/mobile_push/info"))
        set_param(icp, "odoo_go.partner_ref", "acme-erp")
        self.assertEqual(self.rpc("/mobile_push/info")["partner_ref"], "acme-erp")
        # typed straight into System Parameters: normalised like the setting, an invalid one is left out
        set_param(icp, "odoo_go.partner_ref", "  Acme-ERP ")
        self.assertEqual(self.rpc("/mobile_push/info")["partner_ref"], "acme-erp")
        set_param(icp, "odoo_go.partner_ref", "acme erp!")
        self.assertNotIn("partner_ref", self.rpc("/mobile_push/info"))

    def test_register_idempotent(self):
        self.authenticate("mp_alice", "alice-pw-123")
        first = self.register("tok-new-aaaaaaaaaaaa")
        self.assertTrue(first["ok"])
        second = self.register("tok-new-aaaaaaaaaaaa", app_version="1.1 (43)")
        self.assertEqual(first["device_id"], second["device_id"])
        Device = self.env["mobile.push.device"].sudo().with_context(active_test=False)
        devices = Device.search([("token", "=", "tok-new-aaaaaaaaaaaa")])
        self.assertEqual(len(devices), 1)
        self.assertEqual(devices.app_version, "1.1 (43)")
        self.assertEqual(devices.environment, "sandbox")
        self.assertEqual(devices.user_id, self.alice)

    def test_register_reactivates_and_moves_token(self):
        self.bob_dev.write({"active": False, "last_error": "invalid_token"})
        self.authenticate("mp_alice", "alice-pw-123")
        result = self.register(self.bob_dev.token)
        self.assertEqual(result["device_id"], self.bob_dev.id)
        self.bob_dev.invalidate_recordset()
        self.assertEqual(self.bob_dev.user_id, self.alice, "token moved to the signed-in user")
        self.assertTrue(self.bob_dev.active)
        self.assertFalse(self.bob_dev.last_error)

    def test_register_validation(self):
        self.authenticate("mp_alice", "alice-pw-123")
        self.assertEqual(self.register("")["error"], "invalid_token")
        self.assertEqual(self.register("tok-x", platform="windows")["error"], "invalid_platform")
        self.assertEqual(self.register("tok-x", environment="dev")["error"], "invalid_environment")

    def test_unregister_only_own(self):
        self.authenticate("mp_alice", "alice-pw-123")
        self.assertEqual(self.rpc("/mobile_push/unregister", {"token": self.bob_dev.token}), {"ok": True})
        self.assertTrue(self.bob_dev.exists(), "cannot remove another user's device")
        self.assertEqual(self.rpc("/mobile_push/unregister", {"token": self.alice_dev.token}), {"ok": True})
        self.assertFalse(self.alice_dev.exists())

    def test_preferences(self):
        self.authenticate("mp_bob", "bob-pw-123")
        prefs = self.rpc("/mobile_push/preferences", {"set": {"chat": False, "hide_content": True,
                                                              "bogus": True, "inbox": "yes"}})
        self.assertFalse(prefs["chat"])
        self.assertTrue(prefs["hide_content"])
        self.assertTrue(prefs["inbox"], "non-bool values are ignored")
        self.bob.invalidate_recordset()
        self.assertFalse(self.bob.mobile_push_chat)
        self.assertEqual(self.rpc("/mobile_push/preferences", {}), prefs)

    def test_test_route(self):
        self.authenticate("mp_bob", "bob-pw-123")
        result = self.rpc("/mobile_push/test")
        self.assertTrue(result["ok"])
        self.assertEqual(result["results"][0]["device_id"], self.bob_dev.id)
        self.assertNotIn("token", json.dumps(result))
        self.assertEqual(self.relay.sent[0]["category"], "test")

    def test_device_access_rules(self):
        Device = self.env["mobile.push.device"]
        self.assertEqual(Device.with_user(self.alice).search([]), self.alice_dev)
        self.assertEqual(Device.with_user(self.admin_user).search([]) & (self.alice_dev | self.bob_dev),
                         self.alice_dev | self.bob_dev)
        self.assertTrue(self.alice_dev.with_user(self.alice).token_preview.startswith("tok-al"))
        self.assertNotIn(self.alice_dev.token, self.alice_dev.with_user(self.alice).token_preview)

    def test_settings_test_button(self):
        settings = self.env["res.config.settings"].with_user(self.admin_user).create({})
        action = settings.action_mobile_push_test()
        self.assertEqual(action["tag"], "display_notification")
        self.assertEqual(action["params"]["type"], "warning")  # admin has no device

    def test_user_cannot_hand_device_to_someone_else(self):
        from odoo.exceptions import AccessError
        with self.assertRaises(AccessError):
            self.alice_dev.with_user(self.alice).write({"user_id": self.bob.id})
        with self.assertRaises(AccessError):
            self.bob_dev.with_user(self.alice).unlink()
        self.alice_dev.with_user(self.alice).unlink()  # own device: allowed
