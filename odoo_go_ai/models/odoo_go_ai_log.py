# Part of Odoo Go AI. See LICENSE file for full copyright and licensing details.
from odoo import api, fields, models
from ..compat import MAJOR, setup_access


class OdooGoAiLog(models.Model):
    """One row per question asked (docs/DESIGN.md §9.2). The question text is kept only when the administrator
    turned on "Store questions" (off by default). Answers and data are never stored."""
    _name = "odoo_go.ai.log"
    _description = "Odoo Go AI usage"
    _order = "id desc"

    user_id = fields.Many2one("res.users", "User", required=True, index=True, ondelete="cascade")
    company_id = fields.Many2one("res.company", "Company", ondelete="set null")
    model_name = fields.Char("AI model")
    input_tokens = fields.Integer()
    output_tokens = fields.Integer()
    total_tokens = fields.Integer(compute="_compute_total_tokens", store=True)
    duration = fields.Float("Duration (s)", digits=(16, 2))
    tool_count = fields.Integer("Lookups")
    status = fields.Selection([
        ("ok", "Answered"), ("limited", "Answered (limit reached)"), ("upstream", "OpenAI error"),
        ("invalid_request", "Invalid request"), ("error", "Error"),
    ], default="ok")
    limited = fields.Boolean()
    error = fields.Char()
    question = fields.Text(help="Only stored when 'Store questions' is on in Settings › Odoo Go AI.")

    @api.depends("input_tokens", "output_tokens")
    def _compute_total_tokens(self):
        for log in self:
            log.total_tokens = (log.input_tokens or 0) + (log.output_tokens or 0)

    @api.model
    def _setup_access(self):
        """ACL on 17-19, ir.access on 20+ (compat.setup_access). Called from security/access.xml."""
        setup_access(self.env, "odoo_go_ai", [
            {"id": "access_odoo_go_ai_log_system", "name": "odoo_go.ai.log system", "model": "odoo_go.ai.log",
             "group": "base.group_system", "operation": "rd"},
        ])
        return True

    @api.model
    def _load_version_specific_views(self):
        """List view and window action: <tree>/"tree" on Odoo 17, <list>/"list" on 18+. Called from
        views/odoo_go_ai_log_views.xml on install and upgrade."""
        tag = "list" if MAJOR >= 18 else "tree"
        module = "odoo_go_ai"
        list_view = self.env["ir.ui.view"].sudo()._load_records([{
            "xml_id": module + ".view_odoo_go_ai_log_list",
            "values": {
                "name": "odoo_go.ai.log.list",
                "model": "odoo_go.ai.log",
                "type": tag,
                "arch": (
                    '<%s string="Ask AI usage" create="false" edit="false">'
                    '<field name="create_date" string="Date"/><field name="user_id"/>'
                    '<field name="company_id" optional="hide"/><field name="model_name" optional="hide"/>'
                    '<field name="status"/><field name="tool_count"/><field name="duration"/>'
                    '<field name="input_tokens" sum="Total"/><field name="output_tokens" sum="Total"/>'
                    '<field name="question" optional="show"/>'
                    '</%s>' % (tag, tag)
                ),
            },
            "noupdate": False,
        }], update=True)
        self.env["ir.actions.act_window"].sudo()._load_records([{
            "xml_id": module + ".action_odoo_go_ai_log",
            "values": {
                "name": "Ask AI usage",
                "res_model": "odoo_go.ai.log",
                "view_mode": "%s,pivot,form" % tag,
                "view_id": list_view.id,
                "help": "<p class='o_view_nocontent_smiling_face'>No questions yet</p>"
                        "<p>Each question asked from the Odoo Go app is logged here (without the question text "
                        "unless 'Store questions' is on).</p>",
            },
            "noupdate": False,
        }], update=True)
