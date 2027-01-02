# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
"""App-facing JSON routes (docs/DESIGN.md §6.1). All need a signed-in session."""
from odoo import fields, http
from odoo.http import request
from ..compat import MAJOR, get_param

from ..models.mobile_push_service import API_VERSION
from ..models.res_config_settings import PARAM_PARTNER_REF, valid_partner_ref

# Odoo 19 renamed type="json" to type="jsonrpc" (the old name still works but warns).
JSON = "jsonrpc" if MAJOR >= 19 else "json"

MAX_TOKEN = 4096
MAX_TEXT = 128


def _text(value, size=MAX_TEXT):
    return str(value)[:size] if value not in (None, False) else False


class MobilePushController(http.Controller):

    @http.route("/mobile_push/info", type=JSON, auth="user", methods=["POST"])
    def info(self, **kw):
        service = request.env["mobile.push.service"]
        conf = service._get_config()
        result = {
            "version": API_VERSION,
            "relay_configured": bool(conf["relay_url"]),
            # Opt-in (DESIGN §6.1): until an administrator switches on "Send notifications to phones via the
            # Odoo Go relay" in Settings, devices can register but nothing is sent.
            "relay_enabled": conf["relay_enabled"],
            "needs_admin_opt_in": not conf["relay_enabled"],
            "can_enable": request.env.user.has_group("base.group_system"),
            "preferences": service._get_preferences(request.env.user),
        }
        # Odoo Go partner programme (DESIGN §10.3): the key is present only when a valid reference is set (a value
        # typed straight into System Parameters is normalised and re-checked; an invalid one is left out).
        partner_ref = valid_partner_ref(get_param(request.env["ir.config_parameter"].sudo(), PARAM_PARTNER_REF))
        if partner_ref:
            result["partner_ref"] = partner_ref
        return result

    @http.route("/mobile_push/register", type=JSON, auth="user", methods=["POST"])
    def register(self, token=None, platform=None, app_id=None, environment="production",
                 device_name=None, app_version=None, locale=None, **kw):
        if not token or not isinstance(token, str) or len(token) > MAX_TOKEN:
            return {"ok": False, "error": "invalid_token"}
        if platform not in ("ios", "android"):
            return {"ok": False, "error": "invalid_platform"}
        if not app_id or not isinstance(app_id, str):
            return {"ok": False, "error": "invalid_app_id"}
        if environment not in ("sandbox", "production"):
            return {"ok": False, "error": "invalid_environment"}
        user = request.env.user
        vals = {
            "user_id": user.id,
            "platform": platform,
            "app_id": _text(app_id),
            "environment": environment,
            "device_name": _text(device_name),
            "app_version": _text(app_version, 32),
            "locale": _text(locale, 32),
            "active": True,
            "last_seen": fields.Datetime.now(),
            "last_error": False,
        }
        # sudo: a token may belong to another user (same phone, other account signed out
        # without unregistering); it moves to the current user.
        Device = request.env["mobile.push.device"].sudo().with_context(active_test=False)
        device = Device.search([("token", "=", token)], limit=1)
        if device:
            device.write(vals)
        else:
            device = Device.create(dict(vals, token=token))
        return {"ok": True, "device_id": device.id,
                "relay_enabled": request.env["mobile.push.service"]._relay_enabled()}

    @http.route("/mobile_push/unregister", type=JSON, auth="user", methods=["POST"])
    def unregister(self, token=None, **kw):
        if token and isinstance(token, str):
            Device = request.env["mobile.push.device"].sudo().with_context(active_test=False)
            # only the caller's own registration; another user's is left alone
            Device.search([("token", "=", token), ("user_id", "=", request.env.uid)]).unlink()
        return {"ok": True}

    @http.route("/mobile_push/preferences", type=JSON, auth="user", methods=["POST"])
    def preferences(self, **kw):
        service = request.env["mobile.push.service"]
        values = kw.get("set")
        if isinstance(values, dict):
            return service._set_preferences(request.env.user, values)
        return service._get_preferences(request.env.user)

    @http.route("/mobile_push/test", type=JSON, auth="user", methods=["POST"])
    def test(self, **kw):
        return request.env["mobile.push.service"]._send_test(request.env.user)
