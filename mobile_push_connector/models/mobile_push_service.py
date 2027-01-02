# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
"""Builds push notifications and sends them to the Neos push relay.

Design rules (see README.md "How it hooks into Odoo"):

* Notifications are *built* inside the user's transaction (we need the ORM) and only
  *sent* after a successful commit, through ``cr.postcommit``. A rolled back
  transaction therefore never sends anything.
* Nothing here may raise into the user's transaction: builders run in a savepoint and
  every failure is logged; the HTTP call has a 5 s timeout.
* No in-memory state between requests (odoo.sh runs several workers): pending
  notifications live in ``cr.postcommit.data`` of the current cursor only, the relay key
  lives in ``ir.config_parameter``, retries live in ``mobile.push.queue``.
"""
import hashlib
import json
import logging
import re
from datetime import datetime

import requests
from lxml import html as lxml_html

from odoo import _, api, fields, models, release
from ..compat import CHANNEL_MEMBER_MODEL, CHANNEL_MODEL, get_param, set_param

_logger = logging.getLogger(__name__)

ADDON_VERSION = "1.1.0"
API_VERSION = "1.0"
DEFAULT_RELAY_URL = "https://push.neos-technologies.co.uk/"
TIMEOUT = 5  # seconds, per HTTP call to the relay
BATCH_SIZE = 100  # notifications per /v1/send request
PENDING_KEY = "mobile_push_connector.pending"
# pg_advisory lock id used while obtaining the relay key (arbitrary constant)
REGISTER_LOCK_ID = 0x6D6F6270  # "mobp"

PARAM_RELAY_URL = "mobile_push.relay_url"
PARAM_RELAY_KEY = "mobile_push.relay_key"
PARAM_RELAY_KEY_SCOPE = "mobile_push.relay_key_scope"
PARAM_HIDE_CONTENT = "mobile_push.hide_content"
# Opt-in (apps.odoo.com rule: get an opt-in before transmitting data to an external service). Until an administrator
# switches this on in Settings, nothing is sent to the relay: no registration, no notifications, no test, no retries.
PARAM_RELAY_ENABLED = "mobile_push.relay_enabled"

CATEGORIES = ("chat", "mention", "inbox", "activity", "test")
PREF_FIELDS = {
    "chat": "mobile_push_chat",
    "mention": "mobile_push_mentions",
    "inbox": "mobile_push_inbox",
    "activity": "mobile_push_activities",
}
MAX_TITLE = 100
MAX_BODY = 240


class RelayError(Exception):
    pass


def _relay_post(url, payload, headers=None, timeout=TIMEOUT):
    """The only place that talks HTTP. Tests patch this function.

    :return: (status_code, decoded JSON body or {})
    """
    response = requests.post(url, json=payload, headers=headers or {}, timeout=timeout)
    try:
        body = response.json()
    except ValueError:
        body = {}
    return response.status_code, body if isinstance(body, dict) else {}


def _truncate(text, size):
    text = (text or "").strip()
    return text if len(text) <= size else text[: size - 1].rstrip() + "…"


def _plain(html):
    """Readable one-line text of an HTML message body (no markdown-ish markers)."""
    if not html:
        return ""
    try:
        doc = lxml_html.fragment_fromstring(str(html), create_parent="div")
    except Exception:  # noqa: BLE001 - malformed html: fall back to stripping tags
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(html))).strip()
    for node in doc.iter("br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "blockquote"):
        node.tail = " " + (node.tail or "")
    return re.sub(r"\s+", " ", doc.text_content()).strip()


def _join_url(base, path):
    return base.rstrip("/") + "/" + path.lstrip("/")


class MobilePushService(models.AbstractModel):
    _name = "mobile.push.service"
    _description = "Mobile Push Service"

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------
    @api.model
    def _get_config(self):
        icp = self.env["ir.config_parameter"].sudo()
        return {
            "relay_url": (get_param(icp, PARAM_RELAY_URL) or DEFAULT_RELAY_URL).strip(),
            "hide_content": get_param(icp, PARAM_HIDE_CONTENT, "False") in ("True", "1", "true"),
            "relay_enabled": get_param(icp, PARAM_RELAY_ENABLED, "False") in ("True", "1", "true"),
            "database_uuid": get_param(icp, "database.uuid") or "",
            "base_url": get_param(self.env["ir.config_parameter"].sudo(), "web.base.url") or "",
            "db": self.env.cr.dbname,
        }

    @api.model
    def _relay_enabled(self):
        """True once an administrator opted in to sending notifications through the relay (Settings)."""
        return get_param(self.env["ir.config_parameter"].sudo(), PARAM_RELAY_ENABLED, "False") in ("True", "1", "true")

    @api.model
    def _key_scope(self, conf):
        """A relay key is valid for one (relay, database uuid, base url). A duplicated
        database (odoo.sh staging) or a changed relay URL gets a new key."""
        raw = "|".join([conf["relay_url"].rstrip("/"), conf["database_uuid"], conf["base_url"].rstrip("/")])
        return hashlib.sha256(raw.encode()).hexdigest()[:32]

    @api.model
    def _get_relay_key(self, conf, register=True, commit=False):
        icp = self.env["ir.config_parameter"].sudo()
        scope = self._key_scope(conf)
        key = get_param(icp, PARAM_RELAY_KEY)
        if key and get_param(icp, PARAM_RELAY_KEY_SCOPE) == scope:
            return key
        if not register:
            return None
        # Several workers may get here at once: serialise and re-read from SQL
        # (ir.config_parameter values are cached per worker).
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s)", [REGISTER_LOCK_ID])
        self.env.cr.execute(
            "SELECT key, value FROM ir_config_parameter WHERE key IN %s",
            [(PARAM_RELAY_KEY, PARAM_RELAY_KEY_SCOPE)],
        )
        stored = dict(self.env.cr.fetchall())
        if stored.get(PARAM_RELAY_KEY) and stored.get(PARAM_RELAY_KEY_SCOPE) == scope:
            return stored[PARAM_RELAY_KEY]
        payload = {
            "database_uuid": conf["database_uuid"],
            "base_url": conf["base_url"],
            "odoo_version": release.version,
            "addon_version": ADDON_VERSION,
        }
        try:
            status, body = _relay_post(_join_url(conf["relay_url"], "v1/register"), payload, timeout=TIMEOUT)
        except Exception as e:  # noqa: BLE001 - network errors must never propagate
            _logger.warning("mobile_push: relay registration failed: %s", e)
            return None
        key = body.get("relay_key") if status == 200 else None
        if not key:
            _logger.warning("mobile_push: relay registration refused (HTTP %s): %s", status, body.get("error"))
            return None
        set_param(icp, PARAM_RELAY_KEY, key)
        set_param(icp, PARAM_RELAY_KEY_SCOPE, scope)
        if commit:
            self.env.cr.commit()
        _logger.info("mobile_push: registered with relay %s", conf["relay_url"])
        return key

    @api.model
    def _forget_relay_key(self):
        icp = self.env["ir.config_parameter"].sudo()
        set_param(icp, PARAM_RELAY_KEY, False)
        set_param(icp, PARAM_RELAY_KEY_SCOPE, False)

    # ------------------------------------------------------------------
    # Preferences
    # ------------------------------------------------------------------
    @api.model
    def _get_preferences(self, user):
        user = user.sudo()
        conf_hide = self._get_config()["hide_content"]
        return {
            "chat": bool(user.mobile_push_chat),
            "mentions": bool(user.mobile_push_mentions),
            "inbox": bool(user.mobile_push_inbox),
            "activities": bool(user.mobile_push_activities),
            "hide_content": bool(user.mobile_push_hide_content) or conf_hide,
            "hide_content_enforced": conf_hide,
        }

    @api.model
    def _set_preferences(self, user, values):
        mapping = {
            "chat": "mobile_push_chat",
            "mentions": "mobile_push_mentions",
            "inbox": "mobile_push_inbox",
            "activities": "mobile_push_activities",
            "hide_content": "mobile_push_hide_content",
        }
        vals = {mapping[k]: bool(v) for k, v in (values or {}).items() if k in mapping and isinstance(v, bool)}
        if vals:
            user.sudo().write(vals)
        return self._get_preferences(user)

    # ------------------------------------------------------------------
    # Building notifications
    # ------------------------------------------------------------------
    @api.model
    def _active_devices(self, users=None, partner_ids=None):
        Device = self.env["mobile.push.device"].sudo()
        domain = [("active", "=", True)]
        if users is not None:
            domain.append(("user_id", "in", users.ids))
        if partner_ids is not None:
            domain.append(("partner_id", "in", list(partner_ids)))
        return Device.search(domain)

    @api.model
    def _build(self, devices, user, category, title, subtitle, body, hidden_body, thread_id, collapse_key, data,
               conf, force=False):
        """One notification dict per device of ``user`` (all sudo). Honours preferences."""
        user = user.sudo()
        if not force and category in PREF_FIELDS and not user[PREF_FIELDS[category]]:
            return []
        hide = conf["hide_content"] or user.mobile_push_hide_content
        if hide and category != "test":
            subtitle, body = "", hidden_body
        try:
            badge = int(user.partner_id._get_needaction_count() or 0)
        except Exception:  # noqa: BLE001 - best effort
            badge = 0
        payload_data = {
            "base_url": conf["base_url"],
            "db": conf["db"],
            "uid": user.id,
            "type": category,
            "model": data.get("model") or None,
            "res_id": data.get("res_id") or None,
            "message_id": data.get("message_id") or None,
            "activity_id": data.get("activity_id") or None,
        }
        out = []
        for device in devices.filtered(lambda d: d.user_id == user):
            notif = dict(device._to_notification_target())
            notif.update({
                "title": _truncate(title, MAX_TITLE),
                "subtitle": _truncate(subtitle, MAX_TITLE),
                "body": _truncate(body, MAX_BODY),
                "badge": badge,
                "category": category,
                "thread_id": thread_id,
                "collapse_key": collapse_key,
                "data": payload_data,
                "_device_id": device.id,  # internal, stripped before sending
            })
            out.append(notif)
        return out

    @api.model
    def _notify_message(self, record, message, msg_vals, recipients_data):
        """Called from mail.thread._notify_thread after Odoo computed its recipients."""
        if self.env.context.get("mobile_push_skip") or not recipients_data or not self._relay_enabled():
            return
        msg_vals = msg_vals or {}
        message = message.sudo()
        msg_type = msg_vals.get("message_type") or message.message_type
        if msg_type not in ("comment", "email", "email_outgoing", "notification", "user_notification",
                            "whatsapp_message", "auto_comment"):
            return
        author_id = msg_vals.get("author_id") if msg_vals.get("author_id") is not None else message.author_id.id
        pids = msg_vals.get("partner_ids")
        if not pids or not all(isinstance(p, int) for p in pids):
            pids = message.partner_ids.ids
        mentioned = set(pids)
        is_channel = record._name == CHANNEL_MODEL  # mail.channel on 16

        categories = {}  # partner id -> set of categories this message qualifies for
        for r in recipients_data:
            pid = r.get("id")
            if not pid or pid == author_id or r.get("active") is False:
                continue
            notif = r.get("notif")
            cats = categories.setdefault(pid, set())
            if is_channel:
                if pid in mentioned:
                    cats.add("mention")
                if notif == "web_push":
                    cats.add("chat")
                elif notif == "inbox":
                    cats.add("inbox")
            else:
                if pid in mentioned and msg_type == "comment":
                    cats.add("mention")
                if notif == "inbox":
                    cats.add("inbox")
        categories = {pid: cats for pid, cats in categories.items() if cats}
        if not categories:
            return
        devices = self._active_devices(partner_ids=categories.keys())
        if not devices:
            return
        if is_channel:
            categories = self._filter_channel_members(record, categories, mentioned)

        conf = self._get_config()
        author = message.author_id
        author_name = author.name or message.email_from or ""
        if not author and "author_guest_id" in message._fields and message.author_guest_id:
            author_name = message.author_guest_id.name
        body = _plain(message.body)
        if not body:
            if message.attachment_ids:
                body = _("Sent an attachment")
            else:
                body = message.subject or (message.subtype_id.name if message.subtype_id else "") or _("New message")
        if is_channel:
            channel = record.sudo()
            if channel.channel_type == "channel":
                subtitle = "#%s" % channel.name
            elif channel.channel_type == "group":
                subtitle = channel.name or ""
            else:
                subtitle = ""
        else:
            subtitle = message.record_name or (record.sudo().display_name if record else "") or ""
        model, res_id = message.model, message.res_id
        thread_id = "%s:%s" % (model, res_id) if model else "mail.message:%s" % message.id

        out = []
        users_by_partner = {}
        for device in devices:
            users_by_partner.setdefault(device.partner_id.id, set()).add(device.user_id)
        for pid, cats in categories.items():
            for user in users_by_partner.get(pid, ()):
                # one push per user and message: the most specific category they want
                cat = next((c for c in ("mention", "chat", "inbox")
                            if c in cats and user.sudo()[PREF_FIELDS[c]]), None)
                if not cat:
                    continue
                out += self._build(
                    devices, user, cat, author_name, subtitle, body, _("New message"),
                    thread_id, "msg-%s" % message.id,
                    {"model": model, "res_id": res_id, "message_id": message.id}, conf,
                )
        self._enqueue(out)

    @api.model
    def _filter_channel_members(self, channel, categories, mentioned):
        """Apply each member's own Discuss notification setting to 'chat' pushes.

        Odoo 18/19 already apply them when computing recipients; Odoo 17 only checks
        ``mute_until_dt`` for chats/groups, so we re-apply ``custom_notifications`` here
        for consistent behaviour on all versions."""
        chat_pids = [pid for pid, cats in categories.items() if "chat" in cats]
        if not chat_pids:
            return categories
        now = fields.Datetime.now()
        Member = self.env[CHANNEL_MEMBER_MODEL].sudo()
        if "custom_notifications" not in Member._fields:  # 16: no per-member mute or notification setting
            return categories
        members = Member.search([
            ("channel_id", "=", channel.id), ("partner_id", "in", chat_pids),
        ])
        allowed = set()
        for member in members:
            pid = member.partner_id.id
            muted = member.mute_until_dt and member.mute_until_dt > now
            setting = member.custom_notifications
            if not (muted or setting == "no_notif" or (setting == "mentions" and pid not in mentioned)):
                allowed.add(pid)
        result = {}
        for pid, cats in categories.items():
            if "chat" in cats and pid not in allowed:
                cats = cats - {"chat"}
            if cats:
                result[pid] = cats
        return result

    @api.model
    def _notify_activities(self, activities):
        """Activities just created or reassigned by the current user to someone else."""
        if self.env.context.get("mobile_push_skip_activity") or not self._relay_enabled():
            return
        activities = activities.sudo().filtered(lambda a: a.user_id and a.user_id != self.env.user)
        if not activities:
            return
        devices = self._active_devices(users=activities.user_id)
        if not devices:
            return
        conf = self._get_config()
        assigner = self.env.user
        out = []
        for activity in activities:
            if activity.user_id not in devices.user_id:
                continue
            type_name = activity.activity_type_id.name or _("To-Do")
            body = type_name + (": %s" % activity.summary if activity.summary else "")
            if activity.date_deadline:
                body += " · " + _("due %s", fields.Date.to_string(activity.date_deadline))
            if activity.res_model:
                model, res_id = activity.res_model, activity.res_id
            else:  # Odoo 19 allows activities without a document
                model, res_id = "mail.activity", activity.id
            out += self._build(
                devices, activity.user_id, "activity", assigner.name, activity.res_name or "", body,
                _("New activity"), "%s:%s" % (model, res_id), "activity-%s" % activity.id,
                {"model": model, "res_id": res_id, "activity_id": activity.id}, conf,
            )
        self._enqueue(out)

    # ------------------------------------------------------------------
    # Sending
    # ------------------------------------------------------------------
    @api.model
    def _enqueue(self, notifications):
        """Send after the current transaction commits (once per transaction, batched)."""
        if not notifications:
            return
        cr = self.env.cr
        data = cr.postcommit.data
        if PENDING_KEY not in data:
            data[PENDING_KEY] = pending = []
            registry = self.env.registry

            def _flush():
                if not pending:
                    return
                try:
                    with registry.cursor() as new_cr:
                        env = api.Environment(new_cr, 1, {})  # SUPERUSER_ID
                        env["mobile.push.service"]._send(list(pending), commit=True)
                except Exception:  # noqa: BLE001 - never propagate after commit
                    _logger.exception("mobile_push: sending after commit failed")

            cr.postcommit.add(_flush)
        data[PENDING_KEY].extend(notifications)

    @api.model
    def _send(self, notifications, commit=False, queue_rows=None):
        """Send notifications to the relay. Applies results (deactivate invalid tokens,
        queue failures for one retry). ``queue_rows`` (same length) when retrying.

        :return: list of result dicts {device_id, status, error}
        """
        results = []
        if not notifications:
            return results
        conf = self._get_config()
        if not conf["relay_enabled"]:
            # opt-in switched off (possibly after the notifications were queued): send nothing, keep nothing
            if queue_rows:
                for row in queue_rows:
                    row.unlink()
            return [{"device_id": n.get("_device_id"), "status": "error", "error": "relay_disabled"}
                    for n in notifications]
        key = self._get_relay_key(conf, commit=commit) if conf["relay_url"] else None
        for start in range(0, len(notifications), BATCH_SIZE):
            chunk = notifications[start:start + BATCH_SIZE]
            rows = queue_rows[start:start + BATCH_SIZE] if queue_rows is not None else None
            if not key:
                chunk_results = [{"status": "error", "error": "relay not configured or registration failed"}] * len(chunk)
            else:
                chunk_results = self._post_send(conf, key, chunk)
            self._apply_results(chunk, chunk_results, rows)
            results += [
                {"device_id": n.get("_device_id"), "status": r.get("status"), "error": r.get("error")}
                for n, r in zip(chunk, chunk_results)
            ]
        return results

    @api.model
    def _post_send(self, conf, key, chunk):
        body = {"notifications": [{k: v for k, v in n.items() if not k.startswith("_")} for n in chunk]}
        try:
            status, resp = _relay_post(
                _join_url(conf["relay_url"], "v1/send"), body,
                headers={"Authorization": "Bearer %s" % key}, timeout=TIMEOUT,
            )
        except Exception as e:  # noqa: BLE001
            _logger.warning("mobile_push: relay unreachable: %s", e)
            return [{"status": "error", "error": "relay unreachable"}] * len(chunk)
        if status == 401:
            # key unknown to the relay (e.g. relay data reset): get a new one next time
            self._forget_relay_key()
        if status != 200:
            error = resp.get("error") or "HTTP %s" % status
            _logger.warning("mobile_push: relay refused batch: %s", error)
            return [{"status": "error", "error": error, "_permanent": status in (400, 403, 413)}] * len(chunk)
        res = resp.get("results") or []
        by_token = {r.get("token"): r for r in res if isinstance(r, dict)}
        out = []
        for i, n in enumerate(chunk):
            r = res[i] if i < len(res) and isinstance(res[i], dict) and res[i].get("token") == n["token"] \
                else by_token.get(n["token"], {"status": "error", "error": "missing result"})
            out.append(r)
        return out

    @api.model
    def _apply_results(self, chunk, results, queue_rows=None):
        Device = self.env["mobile.push.device"].sudo()
        Queue = self.env["mobile.push.queue"].sudo()
        invalid_ids = set()
        to_queue = []
        for i, (notif, result) in enumerate(zip(chunk, results)):
            status = result.get("status")
            row = queue_rows[i] if queue_rows is not None else None
            if status == "invalid_token":
                if notif.get("_device_id"):
                    invalid_ids.add(notif["_device_id"])
                if row:
                    row.unlink()
            elif status == "ok":
                if row:
                    row.unlink()  # do not keep message content once delivered
            else:
                error = _truncate(str(result.get("error") or "error"), 200)
                if row:
                    row.write({"state": "failed", "attempts": row.attempts + 1, "last_error": error,
                               "payload": False})
                elif not result.get("_permanent") and notif.get("_device_id"):
                    to_queue.append({
                        "device_id": notif["_device_id"],
                        "payload": json.dumps({k: v for k, v in notif.items()
                                               if not k.startswith("_") and k not in ("token", "platform",
                                                                                     "app_id", "environment")}),
                        "last_error": error,
                    })
        if invalid_ids:
            Device.browse(list(invalid_ids)).exists().write({"active": False, "last_error": "invalid_token"})
        if to_queue:
            Queue.create(to_queue)

    @api.model
    def _send_test(self, user):
        if not self._relay_enabled():
            return {"ok": False, "sent": 0, "error": "relay_disabled", "results": []}
        devices = self._active_devices(users=user)
        if not devices:
            return {"ok": False, "sent": 0, "error": "no_devices", "results": []}
        conf = self._get_config()
        notifs = self._build(
            devices, user, "test", _("Test notification"), conf["base_url"],
            _("Push notifications are working for %s.", user.name), _("Test notification"),
            "test", "test-%s" % fields.Datetime.to_string(datetime.now()), {}, conf, force=True,
        )
        results = self._send(notifs)
        ok = any(r["status"] == "ok" for r in results)
        return {"ok": ok, "sent": sum(1 for r in results if r["status"] == "ok"), "results": results}
