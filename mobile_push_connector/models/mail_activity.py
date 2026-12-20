# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)


class MailActivity(models.Model):
    _inherit = "mail.activity"

    def _mobile_push_activities(self, activities):
        try:
            with self.env.cr.savepoint():
                self.env["mobile.push.service"]._notify_activities(activities)
        except Exception:  # noqa: BLE001 - push must never break the transaction
            _logger.exception("mobile_push: could not prepare activity push notifications")

    @api.model_create_multi
    def create(self, vals_list):
        activities = super().create(vals_list)
        self._mobile_push_activities(activities)
        return activities

    def write(self, vals):
        reassigned = self.env["mail.activity"]
        if vals.get("user_id"):
            reassigned = self.filtered(lambda a: a.user_id.id != vals["user_id"])
        res = super().write(vals)
        if reassigned:
            self._mobile_push_activities(reassigned)
        return res

    def action_notify(self):
        # Odoo posts an "assigned to you" message_notify for the assignee; it would create
        # an Inbox push on top of our activity push, so silence it.
        return super(MailActivity, self.with_context(mobile_push_skip=True)).action_notify()
