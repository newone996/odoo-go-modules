# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
import json

from odoo import Command
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from .common import RELAY, PushTestMixin
from ..compat import CHANNEL_MODEL, get_param, set_param


@tagged("post_install", "-at_install", "mobile_push")
class TestDelivery(PushTestMixin, TransactionCase):

    def _dm_notifications(self, body="Hello"):
        Channel = self.env[CHANNEL_MODEL].with_user(self.alice).sudo()
        # Odoo 20 allows one chat per set of members (unique discuss_channel.member_indices): reuse it
        chat = Channel.search([("channel_type", "=", "chat"),
                               ("channel_member_ids.partner_id", "=", self.alice.partner_id.id),
                               ("channel_member_ids.partner_id", "=", self.bob.partner_id.id)], limit=1)
        chat = chat or Channel.create({
            "name": "dm", "channel_type": "chat",
            "channel_member_ids": [Command.create({"partner_id": u.partner_id.id}) for u in (self.alice | self.bob)],
        })
        chat.with_user(self.alice).message_post(body=body, message_type="comment", subtype_xmlid="mail.mt_comment")
        return self.pending()

    @property
    def Service(self):
        return self.env["mobile.push.service"]

    def test_register_then_send(self):
        notifs = self._dm_notifications()
        results = self.Service._send(notifs)
        self.assertEqual([r["status"] for r in results], ["ok"])
        register, send = self.relay.calls
        self.assertEqual(register[0], RELAY + "v1/register")
        self.assertEqual(set(register[1]), {"database_uuid", "base_url", "odoo_version", "addon_version"})
        self.assertEqual(register[1]["base_url"], "https://mycompany.example.com")
        self.assertEqual(send[0], RELAY + "v1/send")
        self.assertEqual(send[2]["Authorization"], "Bearer test-relay-key")
        self.assertLessEqual(send[3], 5, "5 s timeout")
        sent = send[1]["notifications"][0]
        self.assertNotIn("_device_id", sent, "internal keys are stripped")
        self.assertEqual(sent["token"], self.bob_dev.token)
        icp = self.env["ir.config_parameter"].sudo()
        self.assertEqual(get_param(icp, "mobile_push.relay_key"), "test-relay-key")
        # second send reuses the stored key
        self.relay.calls.clear()
        self.Service._send(self._dm_notifications())
        self.assertEqual(len(self.relay.calls), 1)

    def test_new_key_when_database_copied(self):
        self.Service._send(self._dm_notifications())
        icp = self.env["ir.config_parameter"].sudo()
        set_param(icp, "web.base.url", "https://staging.example.com")
        self.relay.calls.clear()
        self.relay.key = "staging-key"
        self.Service._send(self._dm_notifications())
        self.assertTrue(self.relay.calls[0][0].endswith("/v1/register"))
        self.assertEqual(get_param(icp, "mobile_push.relay_key"), "staging-key")

    def test_invalid_token_deactivates_device(self):
        notifs = self._dm_notifications()
        with self.relay_mode("invalid"):
            results = self.Service._send(notifs)
        self.assertEqual(results[0]["status"], "invalid_token")
        self.assertFalse(self.bob_dev.active)
        self.assertEqual(self.bob_dev.last_error, "invalid_token")
        self.assertFalse(self.env["mobile.push.queue"].search([]))

    def test_failure_is_queued_and_retried_once(self):
        Queue = self.env["mobile.push.queue"]
        self.Service._send(self._dm_notifications("first try"))  # registers the key
        with self.relay_mode("raise"):
            results = self.Service._send(self._dm_notifications("relay is down"))
        self.assertEqual(results[0]["status"], "error")
        row = Queue.search([])
        self.assertEqual(len(row), 1)
        self.assertEqual(row.state, "pending")
        self.assertEqual(row.device_id, self.bob_dev)
        payload = json.loads(row.payload)
        self.assertNotIn("token", payload, "tokens are not copied into the queue")
        self.assertEqual(payload["body"], "relay is down")
        # retry succeeds -> row removed, relay got the original notification with the device token
        self.relay.sent.clear()
        Queue._cron_retry()
        self.assertFalse(row.exists())
        self.assertEqual(self.relay.sent[0]["body"], "relay is down")
        self.assertEqual(self.relay.sent[0]["token"], self.bob_dev.token)

    def test_retry_failure_marks_failed_without_content(self):
        Queue = self.env["mobile.push.queue"]
        with self.relay_mode("http500"):
            self.Service._send(self._dm_notifications("x"))
            row = Queue.search([])
            Queue._cron_retry()
        self.assertEqual(row.state, "failed")
        self.assertEqual(row.attempts, 1)
        self.assertFalse(row.payload)
        # failed rows are not retried again
        self.relay.calls.clear()
        Queue._cron_retry()
        self.assertFalse(self.relay.send_calls)

    def test_retry_skips_deactivated_device(self):
        Queue = self.env["mobile.push.queue"]
        with self.relay_mode("raise"):
            self.Service._send(self._dm_notifications())
        self.bob_dev.active = False
        self.relay.calls.clear()
        Queue._cron_retry()
        self.assertFalse(Queue.search([]))
        self.assertFalse(self.relay.send_calls)

    def test_unknown_key_is_forgotten(self):
        self.Service._send(self._dm_notifications())
        with self.relay_mode("http401"):
            self.Service._send(self._dm_notifications())
        self.assertFalse(get_param(self.env["ir.config_parameter"].sudo(), "mobile_push.relay_key"))

    def test_postcommit_flush_registered(self):
        """The real path: a callback in cr.postcommit sends the batch after commit."""
        self._dm_notifications()  # pending() cleared it; post again without clearing
        chat = self.env[CHANNEL_MODEL].sudo().search([("name", "=", "dm")], limit=1)
        chat.with_user(self.alice).message_post(body="after commit", message_type="comment",
                                                subtype_xmlid="mail.mt_comment")
        self.assertTrue(self.env.cr.postcommit._funcs)
        # The callback opens a new cursor (registry.cursor()); in test mode that is a
        # TestCursor on this transaction, so this exercises the whole flush.
        if hasattr(self, "registry_test_mode"):  # Odoo 20 (context manager)
            self.enterContext(self.registry_test_mode(cr=self.env.cr))
        elif hasattr(self, "registry_enter_test_mode"):  # Odoo 19
            self.registry_enter_test_mode(cr=self.env.cr)
        else:  # Odoo 17/18
            self.registry.enter_test_mode(self.env.cr)
            self.addCleanup(self.registry.leave_test_mode)
        self.env.flush_all()
        self.env.cr.postcommit.run()
        self.assertEqual([n["body"] for n in self.relay.sent], ["after commit"])

    def test_test_notification(self):
        result = self.Service._send_test(self.bob)
        self.assertTrue(result["ok"])
        self.assertEqual(result["sent"], 1)
        n = self.relay.sent[0]
        self.assertEqual(n["category"], "test")
        self.assertEqual(n["data"]["type"], "test")
        result = self.Service._send_test(self.env["res.users"].browse(self.env.ref("base.user_admin").id))
        self.assertEqual(result["error"], "no_devices")

    def test_settings_and_menus_load(self):
        arch = self.env["res.config.settings"].get_views([(False, "form")])["views"]["form"]["arch"]
        self.assertIn("mobile_push_relay_url", arch)
        self.assertIn("action_mobile_push_test", arch)
        action = self.env.ref("mobile_push_connector.action_mobile_push_device")
        self.assertIn(action.view_mode.split(",")[0], ("list", "tree"))
        views = self.env["mobile.push.device"].get_views([(False, action.view_mode.split(",")[0]), (False, "form")])
        self.assertIn("device_name", views["views"][action.view_mode.split(",")[0]]["arch"])
        self.assertTrue(self.env.ref("mobile_push_connector.menu_mobile_push_device").action)
        cron = self.env.ref("mobile_push_connector.ir_cron_mobile_push_retry")
        if "numbercall" in cron._fields:
            self.assertEqual(cron.numbercall, -1)
