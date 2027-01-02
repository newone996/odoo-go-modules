# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
from datetime import timedelta

from markupsafe import Markup

from odoo import Command, fields
from ..compat import CHANNEL_MODEL, MAJOR, set_param
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger

from .common import APP_ID, PushTestMixin

V = MAJOR


@tagged("post_install", "-at_install", "mobile_push")
class TestTriggers(PushTestMixin, TransactionCase):

    def _channel(self, channel_type, name=None, members=None):
        members = members or (self.alice | self.bob)
        vals = {
            "name": name or "test-%s" % channel_type,
            "channel_type": channel_type,
            "channel_member_ids": [Command.create({"partner_id": u.partner_id.id}) for u in members],
        }
        if V >= 18 and channel_type == "channel":
            vals["group_public_id"] = self.env.ref("base.group_user").id
        # created as Alice (Odoo always adds the creator as a member)
        return self.env[CHANNEL_MODEL].with_user(self.alice).sudo().create(vals)

    def _post(self, record, user, body, partner_ids=None):
        return record.with_user(user).message_post(
            body=body, message_type="comment", subtype_xmlid="mail.mt_comment",
            partner_ids=partner_ids or [],
        )

    # -- Discuss -----------------------------------------------------------
    def test_direct_message(self):
        chat = self._channel("chat", name="Alice, Bob")
        message = self._post(chat, self.alice, Markup("<p>Can you check the <b>delivery</b> date?</p>"))
        notifs = self.pending()
        self.assertEqual(len(notifs), 1, "only Bob, never the author")
        n = notifs[0]
        self.assertEqual(n["token"], self.bob_dev.token)
        self.assertEqual(n["platform"], "android")
        self.assertEqual(n["app_id"], APP_ID)
        self.assertEqual(n["category"], "chat")
        self.assertEqual(n["title"], "Alice Author")
        self.assertEqual(n["subtitle"], "")
        self.assertEqual(n["body"], "Can you check the delivery date?")
        self.assertEqual(n["thread_id"], CHANNEL_MODEL + ":%s" % chat.id)
        self.assertEqual(n["collapse_key"], "msg-%s" % message.id)
        self.assertEqual(n["data"], {
            "base_url": "https://mycompany.example.com", "db": self.env.cr.dbname, "uid": self.bob.id,
            "type": "chat", "model": CHANNEL_MODEL, "res_id": chat.id, "message_id": message.id,
            "activity_id": None,
        })
        self.assertIsInstance(n["badge"], int)

    def test_group_chat(self):
        carol = self.env["res.users"].browse(self.env.ref("base.user_admin").id)
        group = self._channel("group", name="Project team", members=self.alice | self.bob | carol)
        self._post(group, self.alice, "Hello team")
        notifs = self.pending()
        self.assertEqual([n["data"]["uid"] for n in notifs], [self.bob.id])
        self.assertEqual(notifs[0]["category"], "chat")
        self.assertEqual(notifs[0]["subtitle"], "Project team")

    def test_muted_chat_skipped(self):
        if V < 17:
            self.skipTest("Odoo 16 channel members cannot be muted (no mute_until_dt)")
        chat = self._channel("chat")
        member = chat.channel_member_ids.filtered(lambda m: m.partner_id == self.bob.partner_id)
        member.mute_until_dt = fields.Datetime.now() + timedelta(days=1)
        self._post(chat, self.alice, "Muted?")
        self.assertEqual(self.pending(), [])

    def test_chat_no_notif_setting_skipped(self):
        if V < 17:
            self.skipTest("Odoo 16 channel members have no notification setting (custom_notifications)")
        chat = self._channel("chat")
        member = chat.channel_member_ids.filtered(lambda m: m.partner_id == self.bob.partner_id)
        member.custom_notifications = "no_notif"
        self._post(chat, self.alice, "Anyone?")
        self.assertEqual(self.pending(), [])

    def test_channel_plain_message_default_no_push(self):
        # Odoo's own default for public channels: notify on mentions only
        channel = self._channel("channel", name="general")
        self._post(channel, self.alice, "Morning all")
        self.assertEqual(self.pending(), [])

    def test_channel_all_messages_setting(self):
        if V < 18:
            self.skipTest("Odoo 17 has no per-channel 'All messages' push for public channels")
        channel = self._channel("channel", name="general")
        member = channel.channel_member_ids.filtered(lambda m: m.partner_id == self.bob.partner_id)
        member.custom_notifications = "all"
        self._post(channel, self.alice, "Morning all")
        notifs = self.pending()
        self.assertEqual(len(notifs), 1)
        self.assertEqual(notifs[0]["category"], "chat")
        self.assertEqual(notifs[0]["subtitle"], "#general")

    def test_channel_mention(self):
        channel = self._channel("channel", name="general")
        self._post(channel, self.alice, "Hi @Bob Receiver", partner_ids=[self.bob.partner_id.id])
        notifs = self.pending()
        self.assertEqual(len(notifs), 1)
        self.assertEqual(notifs[0]["category"], "mention")
        self.assertEqual(notifs[0]["data"]["type"], "mention")
        self.assertEqual(notifs[0]["data"]["uid"], self.bob.id)

    def test_author_never_notified(self):
        chat = self._channel("chat")
        self._post(chat, self.alice, "Note to self", partner_ids=[self.alice.partner_id.id])
        self.assertFalse([n for n in self.pending() if n["data"]["uid"] == self.alice.id])

    # -- Chatter / Inbox -----------------------------------------------------
    def test_record_mention(self):
        record = self.env["res.partner"].create({"name": "S00042 Customer"})
        message = self._post(record, self.alice, "@Bob please call", partner_ids=[self.bob.partner_id.id])
        notifs = self.pending()
        self.assertEqual(len(notifs), 1, "one push per message even if also an Inbox notification")
        n = notifs[0]
        self.assertEqual(n["category"], "mention")
        self.assertEqual(n["subtitle"], "S00042 Customer")
        self.assertEqual(n["data"]["model"], "res.partner")
        self.assertEqual(n["data"]["res_id"], record.id)
        self.assertEqual(n["data"]["message_id"], message.id)
        self.assertGreaterEqual(n["badge"], 1, "badge = Inbox (needaction) count")

    def test_inbox_follower(self):
        record = self.env["res.partner"].create({"name": "Followed Co"})
        record.message_subscribe(partner_ids=[self.bob.partner_id.id])
        self._post(record, self.alice, "Update for followers")
        notifs = self.pending()
        self.assertEqual(len(notifs), 1)
        self.assertEqual(notifs[0]["category"], "inbox")
        self.assertEqual(notifs[0]["data"]["uid"], self.bob.id)

    def test_email_users_get_no_inbox_push(self):
        self.bob.notification_type = "email"
        record = self.env["res.partner"].create({"name": "Followed Co"})
        record.message_subscribe(partner_ids=[self.bob.partner_id.id])
        self._post(record, self.alice, "Update for followers")
        self.assertEqual(self.pending(), [])

    # -- Preferences / privacy ----------------------------------------------
    def test_preferences_honoured(self):
        record = self.env["res.partner"].create({"name": "Followed Co"})
        record.message_subscribe(partner_ids=[self.bob.partner_id.id])
        self.bob.mobile_push_mentions = False
        # mention disabled but Bob still follows: falls back to the inbox push
        self._post(record, self.alice, "@Bob", partner_ids=[self.bob.partner_id.id])
        self.assertEqual([n["category"] for n in self.pending()], ["inbox"])
        self.bob.mobile_push_inbox = False
        self._post(record, self.alice, "@Bob again", partner_ids=[self.bob.partner_id.id])
        self.assertEqual(self.pending(), [])
        self.bob.mobile_push_chat = False
        self._post(self._channel("chat"), self.alice, "DM")
        self.assertEqual(self.pending(), [])

    def test_hide_content_user(self):
        self.bob.mobile_push_hide_content = True
        record = self.env["res.partner"].create({"name": "Secret deal"})
        self._post(record, self.alice, "Price is 1M", partner_ids=[self.bob.partner_id.id])
        n = self.pending()[0]
        self.assertEqual(n["title"], "Alice Author")
        self.assertEqual(n["body"], "New message")
        self.assertEqual(n["subtitle"], "")
        self.assertNotIn("1M", str(n))
        self.assertNotIn("Secret deal", str(n))

    def test_hide_content_database(self):
        set_param(self.env["ir.config_parameter"].sudo(), "mobile_push.hide_content", "True")
        self._post(self._channel("chat"), self.alice, "Top secret")
        n = self.pending()[0]
        self.assertEqual(n["body"], "New message")
        prefs = self.env["mobile.push.service"]._get_preferences(self.bob)
        self.assertTrue(prefs["hide_content"])
        self.assertTrue(prefs["hide_content_enforced"])

    def test_inactive_device_ignored(self):
        self.bob_dev.active = False
        self._post(self._channel("chat"), self.alice, "Hello?")
        self.assertEqual(self.pending(), [])

    # -- Activities ------------------------------------------------------------
    def _activity_vals(self, record, user, **kw):
        vals = {
            "res_model_id": self.env["ir.model"]._get_id("res.partner"),
            "res_id": record.id,
            "user_id": user.id,
            "summary": "Call back",
            "activity_type_id": self.env.ref("mail.mail_activity_data_call").id,
            "date_deadline": fields.Date.today() + timedelta(days=2),
        }
        vals.update(kw)
        return vals

    def test_activity_assigned_by_someone_else(self):
        record = self.env["res.partner"].sudo().create({"name": "Lead Co"})
        activity = self.env["mail.activity"].with_user(self.alice).create(self._activity_vals(record, self.bob))
        notifs = self.pending()
        self.assertEqual(len(notifs), 1, "activity push only, not an extra Inbox push for 'assigned to you'")
        n = notifs[0]
        self.assertEqual(n["category"], "activity")
        self.assertEqual(n["title"], "Alice Author")
        self.assertEqual(n["subtitle"], "Lead Co")
        self.assertTrue(n["body"].startswith("Call: Call back"))
        self.assertEqual(n["data"]["activity_id"], activity.id)
        self.assertEqual(n["data"]["model"], "res.partner")
        self.assertEqual(n["data"]["res_id"], record.id)
        self.assertIsNone(n["data"]["message_id"])
        self.assertEqual(n["thread_id"], "res.partner:%s" % record.id)

    def test_activity_self_assigned_no_push(self):
        record = self.env["res.partner"].sudo().create({"name": "Lead Co"})
        self.env["mail.activity"].with_user(self.bob).create(self._activity_vals(record, self.bob))
        self.assertEqual(self.pending(), [])

    def test_activity_reassigned(self):
        record = self.env["res.partner"].sudo().create({"name": "Lead Co"})
        activity = self.env["mail.activity"].with_user(self.alice).create(self._activity_vals(record, self.alice))
        self.assertEqual(self.pending(), [])
        activity.with_user(self.alice).write({"user_id": self.bob.id})
        notifs = self.pending()
        self.assertEqual([(n["category"], n["data"]["uid"]) for n in notifs], [("activity", self.bob.id)])

    def test_activity_preference_and_hide(self):
        record = self.env["res.partner"].sudo().create({"name": "Lead Co"})
        self.bob.mobile_push_hide_content = True
        self.env["mail.activity"].with_user(self.alice).create(self._activity_vals(record, self.bob))
        n = self.pending()[0]
        self.assertEqual(n["body"], "New activity")
        self.assertEqual(n["subtitle"], "")
        self.bob.mobile_push_activities = False
        self.env["mail.activity"].with_user(self.alice).create(self._activity_vals(record, self.bob))
        self.assertEqual(self.pending(), [])

    # -- Transaction safety ----------------------------------------------------------
    def test_failure_does_not_break_posting(self):
        from unittest.mock import patch
        Service = type(self.env["mobile.push.service"])
        with patch.object(Service, "_notify_message", side_effect=RuntimeError("bug")), \
                mute_logger("odoo.addons.mobile_push_connector.models.mail_thread"):
            message = self._post(self._channel("chat"), self.alice, "still posted")
        self.assertTrue(message.exists())

    def test_batched_single_postcommit_callback(self):
        chat = self._channel("chat")
        self._post(chat, self.alice, "one")
        self._post(chat, self.alice, "two")
        # both land in the one per-transaction batch, sent by a single postcommit callback
        self.assertEqual(len(self.pending()), 2)
