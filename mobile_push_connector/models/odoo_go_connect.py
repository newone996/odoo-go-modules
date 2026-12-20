# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
""""Connect your phone" (docs/DESIGN.md §14.1).

``odoo.go.connect.code``: one-time codes shown in the QR code of /odoo_go/connect. Random (32 bytes), 120 s,
single use, bound to the user who opened the page; stored only as SHA-256. The app trades a code for a new session at
/odoo_go/auth/exchange_qr. Nothing leaves the database.

``odoo.go.rollout``: the administrator's "Roll out to your team" wizard: a printable page and an optional Discuss
message to chosen users/groups, sent only when the administrator presses Send."""
import secrets
from datetime import timedelta
from urllib.parse import quote, urlencode

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.mail import plaintext2html

from ..compat import get_or_create_chat, get_param, group_users
from .odoo_go_auth_handoff import sha256_hex

CONNECT_CODE_LIFETIME = timedelta(seconds=120)
CONNECT_REFRESH_SECONDS = 90
LANDING_URL = "https://odoo.neos-technologies.co.uk/c"


def landing_link(base_url, db, code=None, name=None):
    """``https://odoo.neos-technologies.co.uk/c#v=1&u=<base url>&d=<db>[&c=<code>&n=<name>]``. Everything is in the
    fragment, which browsers never send to the landing page's server."""
    params = [("v", "1"), ("u", (base_url or "").rstrip("/")), ("d", db or "")]
    if code:
        params += [("c", code), ("n", name or "")]
    return LANDING_URL + "#" + urlencode(params, quote_via=quote)


class OdooGoConnectCode(models.Model):
    _name = "odoo.go.connect.code"
    _description = "Odoo Go connect-your-phone code"
    _order = "id desc"

    code_hash = fields.Char(required=True, index=True, readonly=True, copy=False)
    user_id = fields.Many2one("res.users", required=True, ondelete="cascade", readonly=True, index=True)
    expires_at = fields.Datetime(required=True, readonly=True)

    @api.model
    def _mint(self, user):
        """A new one-time code for ``user`` (str). Older unused codes of that user stay valid until they expire
        (the page refreshes every 90 s, codes live 120 s, so a scan just before a refresh still works)."""
        code = secrets.token_urlsafe(32)
        self.sudo().create({
            "code_hash": sha256_hex(code),
            "user_id": user.id,
            "expires_at": fields.Datetime.now() + CONNECT_CODE_LIFETIME,
        })
        return code

    @api.model
    def _consume(self, code):
        """Redeem ``code``: returns ``(user, None)`` or ``(empty, reason)``. The first attempt burns it (one
        ``DELETE … RETURNING``), so two requests can never both redeem the same code."""
        Users = self.env["res.users"].sudo()
        if not isinstance(code, str) or not (20 <= len(code) <= 128):
            return Users, "malformed code"
        self.env.flush_all()
        self.env.cr.execute(
            "DELETE FROM odoo_go_connect_code WHERE code_hash = %s RETURNING user_id, expires_at",
            [sha256_hex(code)],
        )
        row = self.env.cr.fetchone()
        self.invalidate_model()
        if not row:
            return Users, "unknown or already used code"
        user_id, expires_at = row
        if expires_at < fields.Datetime.now():
            return Users, "expired code"
        user = Users.browse(user_id).exists()
        if not user or not user.active or user.share:
            return Users, "user gone, archived or not internal"
        return user, None

    @api.model
    def _connect_link(self, user, code):
        icp = self.env["ir.config_parameter"].sudo()
        return landing_link(get_param(icp, "web.base.url"), self.env.cr.dbname, code, user.name)

    @api.autovacuum
    def _gc_expired(self):
        self.sudo().search([("expires_at", "<", fields.Datetime.now())]).unlink()


class OdooGoRollout(models.TransientModel):
    _name = "odoo.go.rollout"
    _description = "Odoo Go: roll out to your team"

    def _default_message(self):
        return _("Our company uses the Go for Odoo app on phones (iPhone and Android) for Odoo messages, activities "
                 "and records on the go.\n\nTo connect your phone: in Odoo, open your user menu (your picture, top "
                 "right) and choose \"Connect your phone\", then scan the code with your phone's camera. If the app "
                 "is not installed yet, the code takes you to it; scan again after installing.")

    user_ids = fields.Many2many("res.users", "odoo_go_rollout_user_rel", "rollout_id", "user_id", string="People",
                                domain=[("share", "=", False)])
    group_ids = fields.Many2many("res.groups", "odoo_go_rollout_group_rel", "rollout_id", "group_id",
                                 string="Groups")
    message = fields.Text(default=_default_message, required=True)
    invite_link = fields.Char(compute="_compute_invite_link", string="Invite link")
    recipient_count = fields.Integer(compute="_compute_recipients")

    def _compute_invite_link(self):
        icp = self.env["ir.config_parameter"].sudo()
        link = landing_link(get_param(icp, "web.base.url"), self.env.cr.dbname)
        for wizard in self:
            wizard.invite_link = link

    @api.depends("user_ids", "group_ids")
    def _compute_recipients(self):
        for wizard in self:
            wizard.recipient_count = len(wizard._recipients())

    def _recipients(self):
        users = self.user_ids | group_users(self.group_ids)
        return users.filtered(lambda u: u.active and not u.share and u != self.env.user)

    def action_open_team_page(self):
        return {"type": "ir.actions.act_url", "url": "/odoo_go/connect/team", "target": "new"}

    def action_send(self):
        """Post the message in a direct chat with each recipient. Only ever called by the administrator's button."""
        self.ensure_one()
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(_("Only administrators can send the Odoo Go roll-out message."))
        recipients = self._recipients()
        if not recipients:
            raise UserError(_("Choose at least one person or group (other than yourself)."))
        body = plaintext2html(self.message)
        for user in recipients:
            chat = get_or_create_chat(self.env, [user.partner_id.id])
            chat.message_post(body=body, message_type="comment", subtype_xmlid="mail.mt_comment")
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Odoo Go Connector"), "type": "success", "sticky": False,
                       "message": _("Message sent to %s people in Discuss.", len(recipients)),
                       "next": {"type": "ir.actions.act_window_close"}},
        }
