# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
from odoo import fields, models

PUSH_PREF_FIELDS = [
    "mobile_push_chat",
    "mobile_push_mentions",
    "mobile_push_inbox",
    "mobile_push_activities",
    "mobile_push_hide_content",
]


class ResUsers(models.Model):
    _inherit = "res.users"

    mobile_push_chat = fields.Boolean("Push: Discuss messages", default=True)
    mobile_push_mentions = fields.Boolean("Push: @mentions", default=True)
    mobile_push_inbox = fields.Boolean("Push: Inbox notifications", default=True)
    mobile_push_activities = fields.Boolean("Push: activities assigned to me", default=True)
    mobile_push_hide_content = fields.Boolean(
        "Push: hide message content",
        help="Show only the sender and 'New message' on the lock screen; the text is not sent to the push relay.",
    )
    mobile_push_device_ids = fields.One2many("mobile.push.device", "user_id", string="Mobile devices")

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + PUSH_PREF_FIELDS

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + PUSH_PREF_FIELDS
