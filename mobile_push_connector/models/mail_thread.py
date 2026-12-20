# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
import logging

from odoo import models

_logger = logging.getLogger(__name__)

# Context key set by the discuss.channel override below while it runs its super(): on 17-20 that super() goes through
# the mail.thread override, which must then leave the push to the channel override (one push per message).
CHANNEL_HOOK = "mobile_push_channel_hook"


def push_after_notify(records, message, msg_vals, kwargs, recipients_data):
    """Queue the pushes for a message Odoo just notified. A function, not a mail.thread method: from saas-20.1
    discuss.channel is no longer a mail.thread (it calls ``MailThread._notify_thread(self, …)`` directly)."""
    env = records.env
    if not recipients_data or env.context.get("mobile_push_skip"):
        return
    if kwargs.get("scheduled_date"):
        try:
            if env["mail.thread"]._is_notification_scheduled(kwargs["scheduled_date"]):
                return
        except Exception:  # noqa: BLE001
            pass
    try:
        with env.cr.savepoint():
            record = records[:1] if records else records
            env["mobile.push.service"]._notify_message(record, message, dict(msg_vals or {}), recipients_data)
    except Exception:  # noqa: BLE001 - push must never break posting a message
        _logger.exception("mobile_push: could not prepare push notifications for message %s", message.id)


class MailThread(models.AbstractModel):
    _inherit = "mail.thread"

    def _notify_thread(self, message, *args, **kwargs):
        """Hook point on Odoo 17-20 and saas-20.x (17-19: ``(message, msg_vals=False, **kwargs)``; 20 dropped
        ``msg_vals`` and rejects it, so it is passed through only when the caller gave it): ``_notify_thread``
        computes the recipients (``_notify_get_recipients``, overridden by discuss.channel for members, mute and
        per-channel notification settings), creates the Inbox notifications and returns ``recipients_data``.
        Channel messages are pushed by the discuss.channel override below, because saas-20.1's discuss.channel is
        no longer a mail.thread and calls ``MailThread._notify_thread(self, …)`` directly, skipping this override.
        Scheduled notifications are skipped here and pushed when ``mail.message.schedule`` calls
        ``_notify_thread`` again."""
        msg_vals = args[0] if args else kwargs.get("msg_vals")
        recipients_data = super()._notify_thread(message, *args, **kwargs)
        if not self.env.context.get(CHANNEL_HOOK):
            push_after_notify(self, message, msg_vals, kwargs, recipients_data)
        return recipients_data


class DiscussChannel(models.Model):
    _inherit = "discuss.channel"

    def _notify_thread(self, message, *args, **kwargs):
        msg_vals = args[0] if args else kwargs.get("msg_vals")
        recipients_data = super(DiscussChannel, self.with_context(**{CHANNEL_HOOK: True}))._notify_thread(
            message, *args, **kwargs)
        push_after_notify(self, message, msg_vals, kwargs, recipients_data)
        return recipients_data
