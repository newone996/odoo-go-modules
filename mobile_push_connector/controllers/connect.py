# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
""""Connect your phone" (docs/DESIGN.md §14.1).

- ``GET /odoo_go/connect`` (internal users): a page with a QR code (SVG drawn on the server) that signs the Odoo Go
  app in as the person looking at it. It refreshes every 90 s; each code is single use and expires after 120 s.
- ``GET /odoo_go/connect/code``: the page's refresh call (JSON: new QR SVG + timings).
- ``GET /odoo_go/connect/team`` (administrators): printable "Get your team on Odoo Go" page with the invite QR code
  (database address only, no sign-in code).
- ``POST /odoo_go/auth/exchange_qr`` (public, JSON-RPC) ``{code}`` → a NEW Odoo session for the code's user, like
  /odoo_go/auth/exchange but without PKCE: the code is short-lived, single-use and shown only to its signed-in user.
  The caller must send the app's User-Agent marker ``OdooGo/``. Shares the sign-in rate limits.

Nothing here contacts a third party; the QR code is generated locally and its link's details stay in the URL fragment.
"""
import html
import logging

from odoo import _, http
from odoo.http import request

from ..compat import get_param, new_login_session
from ..models.odoo_go_connect import CONNECT_CODE_LIFETIME, CONNECT_REFRESH_SECONDS, landing_link
from ..qr import qr_svg
from . import auth as auth_ctrl
from .auth import JSON, RateLimiter, _client_key, _page

_logger = logging.getLogger(__name__)

APP_UA_MARKER = "OdooGo/"
# A page open in a browser mints one code per 90 s; allow reloads, stop scripted minting.
MINT_LIMIT = RateLimiter(40, 600)

PAGE_CSS = """
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#1d1f23;
background:#f4f2ee}main{max-width:880px;margin:0 auto;padding:32px 20px}h1{font-size:28px;margin:0 0 6px}
.sub{color:#5c5f66;margin:0 0 24px}.card{background:#fff;border-radius:16px;padding:28px;display:flex;gap:32px;
flex-wrap:wrap;box-shadow:0 2px 12px rgba(0,0,0,.06)}.qr{width:300px;max-width:100%}.qr svg{width:100%;height:auto;
display:block}.steps{flex:1;min-width:260px}ol{padding-left:20px;margin:0 0 16px}li{margin:0 0 12px;line-height:1.45}
.meta{font-size:14px;color:#5c5f66;border-top:1px solid #eee;padding-top:12px;margin-top:8px}
.meta b{color:#1d1f23}.timer{font-size:14px;color:#5c5f66;margin-top:10px;text-align:center}
.warn{font-size:13px;color:#8f0c25;margin-top:12px}.err{color:#8f0c25}code{font-size:13px;word-break:break-all}
.print{margin-top:16px}button{font:inherit;padding:8px 16px;border-radius:8px;border:1px solid #c31432;
background:#c31432;color:#fff;cursor:pointer}@media print{.print,.timer{display:none}body{background:#fff}
.card{box-shadow:none;border:1px solid #ddd}}
"""


def _html_page(title, body, script=""):
    return request.make_response(
        "<!DOCTYPE html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width, "
        "initial-scale=1'><meta name='robots' content='noindex'><title>%s</title><style>%s</style></head>"
        "<body><main>%s</main>%s</body></html>" % (html.escape(title), PAGE_CSS, body, script),
        [("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store"),
         ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer")])


def _base_url():
    return (get_param(request.env["ir.config_parameter"].sudo(), "web.base.url") or "").rstrip("/")


def _new_qr():
    """Mint a code for the current user; returns the QR SVG for its landing link."""
    user = request.env.user
    code = request.env["odoo.go.connect.code"].sudo()._mint(user)
    link = request.env["odoo.go.connect.code"].sudo()._connect_link(user, code)
    return qr_svg(link, title=_("QR code to connect the Odoo Go app"))


class OdooGoConnectController(http.Controller):

    def _internal_only(self):
        user = request.env.user
        if user._is_public() or user.share:
            return _page(_("Not available"), _("Connect your phone is for internal users of this database."), 403)
        if not MINT_LIMIT.hit((request.db, user.id)):
            _logger.warning("Odoo Go connect: code rate limit hit for uid %s", user.id)
            return _page(_("Too many codes"), _("Too many codes were created. Wait a few minutes and try again."),
                         429)
        return None

    @http.route("/odoo_go/connect", type="http", auth="user", methods=["GET"], sitemap=False)
    def connect_page(self, **kw):
        refused = self._internal_only()
        if refused:
            return refused
        user = request.env.user
        svg = _new_qr()
        body = """
<h1>%(title)s</h1><p class="sub">%(sub)s</p>
<div class="card"><div class="qr"><div id="qr">%(svg)s</div>
<div class="timer" id="timer">%(refresh)s</div></div>
<div class="steps"><ol>
<li>%(s1)s</li><li>%(s2)s</li><li>%(s3)s</li></ol>
<div class="meta">%(as_label)s <b>%(name)s</b><br/>%(server_label)s <b>%(server)s</b><br/>%(db_label)s <b>%(db)s</b></div>
<p class="warn">%(warn)s</p></div></div>""" % {
            "title": html.escape(_("Connect your phone")),
            "sub": html.escape(_("Sign in to the Go for Odoo app on your phone without typing anything.")),
            "svg": svg,
            "refresh": html.escape(_("The code refreshes every 90 seconds.")),
            "s1": html.escape(_("Open your phone's camera (or, in the app: Add account › Scan the QR code from Odoo).")),
            "s2": html.escape(_("Point it at this code and tap the link that appears.")),
            "s3": html.escape(_("Confirm in the app. If the app is not installed yet, the link takes you to it: "
                                "install it, then scan the code again.")),
            "as_label": html.escape(_("Signs in as")), "name": html.escape(user.name or ""),
            "server_label": html.escape(_("Odoo address")), "server": html.escape(_base_url()),
            "db_label": html.escape(_("Database")), "db": html.escape(request.db or ""),
            "warn": html.escape(_("This code signs in as you. Don't share or photograph it for others: it works once "
                                  "and expires after 2 minutes.")),
        }
        script = """<script>
(function(){var left=%(refresh)d,t=document.getElementById('timer'),q=document.getElementById('qr'),busy=false;
var fmt=%(fmt)s,err=%(err)s;
function tick(){left-=1;if(left<=0){refresh();return;}t.textContent=fmt.replace('%%s',left);}
function refresh(){if(busy)return;busy=true;fetch('/odoo_go/connect/code',{credentials:'same-origin',cache:'no-store'})
.then(function(r){if(!r.ok)throw r;return r.json();}).then(function(d){q.innerHTML=d.svg;left=d.refresh_in;busy=false;
t.textContent=fmt.replace('%%s',left);}).catch(function(){busy=false;clearInterval(iv);q.style.opacity='.15';
t.className='timer err';t.textContent=err;});}
var iv=setInterval(tick,1000);t.textContent=fmt.replace('%%s',left);})();
</script>""" % {
            "refresh": CONNECT_REFRESH_SECONDS,
            "fmt": _js_string(_("New code in %s s")),
            "err": _js_string(_("This page has expired. Reload it to get a new code.")),
        }
        return _html_page(_("Connect your phone"), body, script)

    @http.route("/odoo_go/connect/code", type="http", auth="user", methods=["GET"], sitemap=False)
    def connect_code(self, **kw):
        refused = self._internal_only()
        if refused:
            return refused
        return request.make_json_response(
            {"svg": _new_qr(), "refresh_in": CONNECT_REFRESH_SECONDS,
             "expires_in": int(CONNECT_CODE_LIFETIME.total_seconds())},
            headers={"Cache-Control": "no-store"})

    @http.route("/odoo_go/connect/team", type="http", auth="user", methods=["GET"], sitemap=False)
    def team_page(self, **kw):
        if not request.env.user.has_group("base.group_system"):
            return _page(_("Not available"), _("This page is for administrators."), 403)
        link = landing_link(_base_url(), request.db)
        body = """
<h1>%(title)s</h1><p class="sub">%(sub)s</p>
<div class="card"><div class="qr">%(svg)s</div><div class="steps"><ol>
<li>%(s1)s</li><li>%(s2)s</li><li>%(s3)s</li></ol>
<div class="meta">%(server_label)s <b>%(server)s</b><br/>%(db_label)s <b>%(db)s</b><br/>%(link_label)s
<code>%(link)s</code></div>
<div class="print"><button type="button" onclick="window.print()">%(print)s</button></div></div></div>""" % {
            "title": html.escape(_("Get your team on Go for Odoo")),
            "sub": html.escape(_("Print this page or share the link: it fills in this database's address in the app.")),
            "svg": qr_svg(link, title=_("Invite QR code")),
            "s1": html.escape(_("Scan this code with your phone camera to install Go for Odoo (iPhone or Android).")),
            "s2": html.escape(_("Open the app: this database's address is filled in for you.")),
            "s3": html.escape(_("Fastest: in Odoo on a computer, open your user menu (your picture, top right) › "
                                "Connect your phone, and scan that code to sign in without typing.")),
            "server_label": html.escape(_("Odoo address")), "server": html.escape(_base_url()),
            "db_label": html.escape(_("Database")), "db": html.escape(request.db or ""),
            "link_label": html.escape(_("Invite link:")), "link": html.escape(link),
            "print": html.escape(_("Print")),
        }
        return _html_page(_("Get your team on Go for Odoo"), body)

    @http.route("/odoo_go/auth/exchange_qr", type=JSON, auth="public", methods=["POST"], csrf=False, sitemap=False)
    def exchange_qr(self, code=None, **kw):
        key = _client_key()
        if auth_ctrl.EXCHANGE_FAILURES.blocked(key) or not auth_ctrl.EXCHANGE_LIMIT.hit(key):
            _logger.warning("Odoo Go connect: exchange rate limit hit from %s", key[1])
            return {"ok": False, "error": "rate_limited"}
        if APP_UA_MARKER not in (request.httprequest.headers.get("User-Agent") or ""):
            auth_ctrl.EXCHANGE_FAILURES.hit(key)
            _logger.info("Odoo Go connect: exchange refused from %s (not the app's User-Agent)", key[1])
            return {"ok": False, "error": "invalid_grant"}
        user, reason = request.env["odoo.go.connect.code"].sudo()._consume(code)
        if not user:
            auth_ctrl.EXCHANGE_FAILURES.hit(key)
            _logger.info("Odoo Go connect: exchange refused from %s (%s)", key[1], reason)
            return {"ok": False, "error": "invalid_grant"}
        new_login_session(request, user)
        _logger.info("Odoo Go connect: new session created for uid %s from %s", user.id, key[1])
        return {"ok": True, "uid": user.id, "db": request.db, "name": user.name}


def _js_string(text):
    import json
    return json.dumps(text).replace("</", "<\\/")
