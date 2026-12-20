# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
from odoo import _, api, fields, models

from .mobile_push_service import DEFAULT_RELAY_URL, PARAM_RELAY_ENABLED, PARAM_RELAY_URL
from ..compat import get_param


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    # Opt-in: nothing leaves the database until an administrator ticks this (apps.odoo.com data rules).
    mobile_push_relay_enabled = fields.Boolean(
        "Send notifications to phones via the Odoo Go relay", config_parameter=PARAM_RELAY_ENABLED)
    mobile_push_relay_url = fields.Char(
        "Push relay URL", config_parameter=PARAM_RELAY_URL, default=DEFAULT_RELAY_URL)
    mobile_push_hide_content = fields.Boolean(
        "Hide message content in push notifications", config_parameter="mobile_push.hide_content")
    # filled by get_values: a non-stored compute stays 0 in the settings form's onchange (new record)
    mobile_push_device_count = fields.Integer("Registered devices", readonly=True)

    @api.model
    def get_values(self):
        res = super().get_values()
        res["mobile_push_device_count"] = self.env["mobile.push.device"].sudo().search_count([("active", "=", True)])
        return res

    def set_values(self):
        icp = self.env["ir.config_parameter"].sudo()
        old_url = get_param(icp, PARAM_RELAY_URL)
        was_enabled = self.env["mobile.push.service"]._relay_enabled()
        super().set_values()
        if get_param(icp, PARAM_RELAY_URL) != old_url:
            self.env["mobile.push.service"]._forget_relay_key()
        if was_enabled and not self.env["mobile.push.service"]._relay_enabled():
            # switched off: drop anything waiting for a retry so it is never sent later
            self.env["mobile.push.queue"].sudo().search([]).unlink()

    def action_mobile_push_test(self):
        self.ensure_one()
        result = self.env["mobile.push.service"]._send_test(self.env.user)
        if result.get("error") == "relay_disabled":
            message, kind = _("Push notifications are switched off. Tick \"Send notifications to phones via the "
                              "Odoo Go relay\" and save first."), "warning"
        elif result.get("error") == "no_devices":
            message, kind = _("You have no registered device. Sign in to the Odoo Go app on your phone first."), "warning"
        elif result.get("ok"):
            message, kind = _("Test notification sent to %s device(s).", result["sent"]), "success"
        else:
            errors = ", ".join(sorted({r.get("error") or r.get("status") for r in result["results"]}))
            message, kind = _("The push relay did not deliver the test notification: %s", errors), "danger"
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Odoo Go Connector"), "message": message, "type": kind, "sticky": False},
        }
