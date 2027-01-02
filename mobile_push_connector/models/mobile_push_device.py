# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
from odoo import api, fields, models
from ..compat import MAJOR, setup_access

PLATFORMS = [("ios", "iOS"), ("android", "Android")]
ENVIRONMENTS = [("production", "Production"), ("sandbox", "Sandbox (development)")]


class MobilePushDevice(models.Model):
    _name = "mobile.push.device"
    _description = "Mobile Push Device"
    _order = "last_seen desc, id desc"
    _rec_name = "device_name"

    user_id = fields.Many2one(
        "res.users", string="User", required=True, index=True, ondelete="cascade",
        default=lambda self: self.env.user,
    )
    partner_id = fields.Many2one(related="user_id.partner_id", string="Partner", store=True, index=True)
    token = fields.Char("Push token", required=True, index=True, copy=False, groups="base.group_system")
    token_preview = fields.Char("Token (preview)", compute="_compute_token_preview")
    platform = fields.Selection(PLATFORMS, required=True)
    app_id = fields.Char("App ID", required=True, help="iOS bundle id / Android application id")
    environment = fields.Selection(ENVIRONMENTS, required=True, default="production")
    device_name = fields.Char("Device")
    app_version = fields.Char("App Version")
    locale = fields.Char()
    active = fields.Boolean(default=True)
    last_seen = fields.Datetime(default=fields.Datetime.now)
    last_error = fields.Char(readonly=True)

    if MAJOR >= 19:
        _token_uniq = models.Constraint("unique(token)", "A push token can only be registered once.")
    else:
        _sql_constraints = [("token_uniq", "unique(token)", "A push token can only be registered once.")]

    @api.depends("token")
    def _compute_token_preview(self):
        # Never show full tokens in the UI; sudo because `token` is restricted to admins.
        for device in self:
            token = device.sudo().token or ""
            device.token_preview = (token[:6] + "…" + token[-4:]) if len(token) > 12 else token

    def _to_notification_target(self):
        """Fields the relay needs for one device (sudo record)."""
        self.ensure_one()
        return {
            "token": self.token,
            "platform": self.platform,
            "app_id": self.app_id,
            "environment": self.environment,
        }

    @api.model
    def _setup_access(self):
        """ACLs + record rules on 16-19, ir.access on 20+ (compat.setup_access). Called from security/access.xml."""
        setup_access(self.env, "mobile_push_connector", [
            {"id": "access_mobile_push_device_user", "legacy_rule_id": "rule_mobile_push_device_own",
             "name": "Mobile push device: own devices only", "model": "mobile.push.device",
             "group": "base.group_user", "operation": "rd", "domain": "[('user_id', '=', user.id)]"},
            {"id": "access_mobile_push_device_system", "legacy_rule_id": "rule_mobile_push_device_admin",
             "name": "Mobile push device: administrators see all", "model": "mobile.push.device",
             "group": "base.group_system", "operation": "crud"},
            {"id": "access_mobile_push_queue_system", "name": "mobile.push.queue system",
             "model": "mobile.push.queue", "group": "base.group_system", "operation": "crud"},
            # sign-in handoffs (DESIGN §12.1) are only touched by the routes, with sudo; admins may look
            {"id": "access_odoo_go_auth_handoff_system", "name": "odoo.go.auth.handoff system (read only)",
             "model": "odoo.go.auth.handoff", "group": "base.group_system", "operation": "r"},
            # connect-your-phone codes (DESIGN §14.1): routes only, with sudo; admins may look
            {"id": "access_odoo_go_connect_code_system", "name": "odoo.go.connect.code system (read only)",
             "model": "odoo.go.connect.code", "group": "base.group_system", "operation": "r"},
            {"id": "access_odoo_go_rollout_system", "name": "odoo.go.rollout system",
             "model": "odoo.go.rollout", "group": "base.group_system", "operation": "crud"},
        ])
        return True

    @api.model
    def _load_version_specific_views(self):
        """Create the list views and window actions with XML ids owned by this module.

        Odoo 16/17 use ``<tree>`` / view_mode "tree"; 18+ only accept ``<list>`` /
        "list". 16 hides list columns with ``invisible="1"`` (17 ``column_invisible``). Called from views/mobile_push_views.xml on install and upgrade."""
        tag = "list" if MAJOR >= 18 else "tree"
        module = "mobile_push_connector"
        views = [
            {
                "xml_id": module + ".view_mobile_push_device_list",
                "values": {
                    "name": "mobile.push.device.list",
                    "model": "mobile.push.device",
                    "type": tag,
                    "arch": (
                        '<%s string="Mobile Devices" create="false">'
                        '<field name="user_id"/><field name="device_name"/><field name="platform"/>'
                        '<field name="app_version"/><field name="environment" optional="hide"/>'
                        '<field name="locale" optional="hide"/><field name="last_seen"/>'
                        '<field name="last_error" optional="show"/><field name="active" %s="1"/>'
                        '</%s>' % (tag, "column_invisible" if MAJOR >= 17 else "invisible", tag)
                    ),
                },
                "noupdate": False,
            },
            {
                "xml_id": module + ".view_mobile_push_queue_list",
                "values": {
                    "name": "mobile.push.queue.list",
                    "model": "mobile.push.queue",
                    "type": tag,
                    "arch": (
                        '<%s string="Push Retry Queue" create="false">'
                        '<field name="create_date"/><field name="device_id"/><field name="user_id"/>'
                        '<field name="state"/><field name="attempts"/><field name="last_error"/>'
                        '</%s>' % (tag, tag)
                    ),
                },
                "noupdate": False,
            },
        ]
        view_records = self.env["ir.ui.view"].sudo()._load_records(views, update=True)
        device_list, queue_list = view_records
        actions = [
            {
                "xml_id": module + ".action_mobile_push_device",
                "values": {
                    "name": "Mobile Devices",
                    "res_model": "mobile.push.device",
                    "view_mode": "%s,form" % tag,
                    "view_id": device_list.id,
                    "context": "{'active_test': False}",
                    "help": "<p class='o_view_nocontent_smiling_face'>No device yet</p>"
                            "<p>Devices appear here when people sign in to the Odoo Go app.</p>",
                },
                "noupdate": False,
            },
            {
                "xml_id": module + ".action_mobile_push_queue",
                "values": {
                    "name": "Push Retry Queue",
                    "res_model": "mobile.push.queue",
                    "view_mode": "%s,form" % tag,
                    "view_id": queue_list.id,
                },
                "noupdate": False,
            },
        ]
        self.env["ir.actions.act_window"].sudo()._load_records(actions, update=True)
        return True
