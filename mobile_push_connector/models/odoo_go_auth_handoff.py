# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
"""Sign-in handoff from the system browser to the Odoo Go app (docs/DESIGN.md §12.1).

One record per sign-in attempt. Secrets are never stored in clear: the one-time code and the browser binding cookie
are kept as SHA-256 hashes; the PKCE challenge is public by design."""
import base64
import hashlib
import hmac
import secrets
from datetime import timedelta

from odoo import api, fields, models
from ..compat import MAJOR

HANDOFF_LIFETIME = timedelta(minutes=10)
CODE_LIFETIME = timedelta(seconds=120)


def sha256_hex(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def pkce_s256(verifier):
    """RFC 7636 S256: BASE64URL-ENCODE(SHA256(ASCII(code_verifier))) without padding."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class OdooGoAuthHandoff(models.Model):
    _name = "odoo.go.auth.handoff"
    _description = "Odoo Go sign-in handoff"
    _order = "id desc"

    handoff_key = fields.Char(required=True, index=True, copy=False, readonly=True)
    challenge = fields.Char(required=True, readonly=True)
    state = fields.Char(required=True, readonly=True)
    redirect_uri = fields.Char(required=True, readonly=True)
    browser_hash = fields.Char(required=True, readonly=True)
    expires_at = fields.Datetime(required=True, readonly=True)
    remote_addr = fields.Char(readonly=True)
    user_id = fields.Many2one("res.users", ondelete="cascade", readonly=True)
    code_hash = fields.Char(index=True, copy=False, readonly=True)
    code_expires = fields.Datetime(readonly=True)

    if MAJOR >= 19:
        _handoff_key_uniq = models.Constraint("unique(handoff_key)", "Handoff ids are unique.")
        _code_hash_uniq = models.Constraint("unique(code_hash)", "Codes are unique.")
    else:
        _sql_constraints = [
            ("handoff_key_uniq", "unique(handoff_key)", "Handoff ids are unique."),
            ("code_hash_uniq", "unique(code_hash)", "Codes are unique."),
        ]

    @api.model
    def _start(self, challenge, state, redirect_uri, remote_addr):
        """Create a handoff. Returns ``(record, handoff_key, browser_token)``; the browser token goes into a cookie
        so only the browser that started the sign-in can finish it."""
        handoff_key = secrets.token_urlsafe(24)
        browser_token = secrets.token_urlsafe(32)
        record = self.sudo().create({
            "handoff_key": handoff_key,
            "challenge": challenge,
            "state": state,
            "redirect_uri": redirect_uri,
            "browser_hash": sha256_hex(browser_token),
            "expires_at": fields.Datetime.now() + HANDOFF_LIFETIME,
            "remote_addr": (remote_addr or "")[:64],
        })
        return record, handoff_key, browser_token

    @api.model
    def _find_open(self, handoff_key, browser_token):
        """The handoff ``handoff_key`` if it is still open (not expired, no code minted yet) and was started by the
        browser holding ``browser_token``; else an empty recordset."""
        if not handoff_key or not isinstance(handoff_key, str) or len(handoff_key) > 64:
            return self.browse()
        record = self.sudo().search([("handoff_key", "=", handoff_key)], limit=1)
        if not record or record.user_id or record.code_hash:
            return self.browse()
        if record.expires_at < fields.Datetime.now():
            return self.browse()
        if not browser_token or not hmac.compare_digest(record.browser_hash, sha256_hex(browser_token)):
            return self.browse()
        return record

    def _mint_code(self, user):
        """One-time code (random, 120 s, single use) bound to ``user`` and this handoff."""
        self.ensure_one()
        code = secrets.token_urlsafe(32)
        self.sudo().write({
            "user_id": user.id,
            "code_hash": sha256_hex(code),
            "code_expires": fields.Datetime.now() + CODE_LIFETIME,
        })
        return code

    @api.model
    def _consume(self, code, verifier):
        """Redeem ``code`` with the PKCE ``verifier``. Returns the user, or an empty recordset and a reason (for the
        server log only). The code is burnt by the first attempt, right or wrong: the row is deleted with one
        ``DELETE … RETURNING`` so two concurrent requests can never both redeem it."""
        Users = self.env["res.users"].sudo()
        if not isinstance(code, str) or not isinstance(verifier, str) or not (20 <= len(code) <= 128):
            return Users, "malformed request"
        if not (43 <= len(verifier) <= 128):
            return Users, "malformed verifier"
        self.env.flush_all()
        self.env.cr.execute(
            "DELETE FROM odoo_go_auth_handoff WHERE code_hash = %s "
            "RETURNING id, challenge, user_id, code_expires",
            [sha256_hex(code)],
        )
        row = self.env.cr.fetchone()
        self.invalidate_model()
        if not row:
            return Users, "unknown or already used code"
        _id, challenge, user_id, code_expires = row
        if not code_expires or code_expires < fields.Datetime.now():
            return Users, "expired code"
        try:
            expected = pkce_s256(verifier)
        except UnicodeEncodeError:
            return Users, "malformed verifier"
        if not hmac.compare_digest(expected, challenge):
            return Users, "verifier does not match"
        user = Users.browse(user_id).exists()
        if not user or not user.active:
            return Users, "user gone or archived"
        return user, None

    @api.autovacuum
    def _gc_expired(self):
        """Forget handoffs whose code (or, before a code was minted, the handoff itself) has expired."""
        now = fields.Datetime.now()
        self.sudo().search(["|", ("expires_at", "<", now - HANDOFF_LIFETIME),
                            ("code_expires", "<", now - CODE_LIFETIME)]).unlink()
