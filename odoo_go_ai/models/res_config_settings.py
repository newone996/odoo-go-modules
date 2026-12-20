# Part of Odoo Go AI. See LICENSE file for full copyright and licensing details.
from odoo import _, api, fields, models

from . import odoo_go_ai_service as svc
from ..compat import set_param

EFFORTS = [("", "Model default"), ("none", "None"), ("minimal", "Minimal"), ("low", "Low"),
           ("medium", "Medium"), ("high", "High")]


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    odoo_go_ai_enabled = fields.Boolean("Enable Ask AI")
    # groups=base.group_system: only administrators can read or write the key, even through RPC
    odoo_go_ai_api_key = fields.Char("OpenAI API key", config_parameter=svc.PARAM_API_KEY,
                                     groups="base.group_system")
    odoo_go_ai_model = fields.Char("AI model", config_parameter=svc.PARAM_MODEL, default=svc.DEFAULT_MODEL,
                                   groups="base.group_system")
    odoo_go_ai_effort = fields.Selection(EFFORTS, "Reasoning effort", groups="base.group_system")
    odoo_go_ai_group_ids = fields.Many2many(
        "res.groups", "odoo_go_ai_settings_group_rel", "settings_id", "group_id",
        string="Who may use Ask AI", groups="base.group_system")
    odoo_go_ai_log_usage = fields.Boolean("Keep a usage log", groups="base.group_system")
    odoo_go_ai_store_questions = fields.Boolean("Store questions in the usage log",
                                                config_parameter=svc.PARAM_STORE_QUESTIONS,
                                                groups="base.group_system")
    odoo_go_ai_key_set = fields.Boolean(compute="_compute_odoo_go_ai_key_set", groups="base.group_system")

    @api.depends("odoo_go_ai_api_key")
    def _compute_odoo_go_ai_key_set(self):
        for settings in self:
            settings.odoo_go_ai_key_set = bool(settings.odoo_go_ai_api_key)

    @api.model
    def get_values(self):
        res = super().get_values()
        service = self.env["odoo_go.ai.service"]
        conf = service._get_config()
        res.update(
            odoo_go_ai_enabled=conf["enabled"],
            odoo_go_ai_effort=conf["effort"] if conf["effort"] in dict(EFFORTS) else "",
            odoo_go_ai_log_usage=conf["log_usage"],
            odoo_go_ai_group_ids=[(6, 0, service._get_allowed_groups().ids)],
        )
        return res

    def set_values(self):
        super().set_values()
        if not self.env.user.has_group("base.group_system"):
            return
        icp = self.env["ir.config_parameter"].sudo()
        set_param(icp, svc.PARAM_ENABLED, "True" if self.odoo_go_ai_enabled else "False")
        set_param(icp, svc.PARAM_EFFORT, self.odoo_go_ai_effort or "")
        set_param(icp, svc.PARAM_LOG, "True" if self.odoo_go_ai_log_usage else "False")
        set_param(icp, svc.PARAM_GROUPS, ",".join(str(i) for i in self.odoo_go_ai_group_ids.ids))

    def action_odoo_go_ai_test(self):
        """Ask a tiny question as the current user to check the key and model."""
        self.ensure_one()
        result = self.env["odoo_go.ai.service"]._ask("Reply with the word OK.")
        if result.get("error"):
            message, kind = result["answer"], "danger"
        else:
            message, kind = _("OpenAI answered: %s", result["answer"][:200]), "success"
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Odoo Go AI"), "message": message, "type": kind, "sticky": False},
        }
