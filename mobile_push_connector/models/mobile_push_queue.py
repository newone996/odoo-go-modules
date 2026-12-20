# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
import json
import logging
from datetime import timedelta

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

RETRY_BATCH = 500
KEEP_FAILED_DAYS = 7


class MobilePushQueue(models.Model):
    """Notifications whose first delivery attempt failed (relay unreachable, 5xx, ...).

    The cron retries each row once; delivered rows are deleted straight away and failed
    rows lose their payload, so message content is not kept in the database."""
    _name = "mobile.push.queue"
    _description = "Mobile Push Retry Queue"
    _order = "id"

    device_id = fields.Many2one("mobile.push.device", required=True, ondelete="cascade", index=True)
    user_id = fields.Many2one(related="device_id.user_id", string="User")
    payload = fields.Text(help="Notification without device fields (JSON)")
    state = fields.Selection([("pending", "Pending"), ("failed", "Failed")], default="pending",
                             required=True, index=True)
    attempts = fields.Integer(default=0)
    last_error = fields.Char()

    @api.model
    def _cron_retry(self):
        """Retry pending rows once. Safe with several workers/cron threads:
        rows are claimed with FOR UPDATE SKIP LOCKED."""
        self.env.cr.execute(
            "SELECT id FROM mobile_push_queue WHERE state = 'pending' ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED",
            [RETRY_BATCH],
        )
        rows = self.browse([r[0] for r in self.env.cr.fetchall()])
        notifications, queue_rows = [], []
        for row in rows:
            device = row.device_id.sudo()
            if not device.active or not row.payload:
                row.unlink()
                continue
            try:
                notif = json.loads(row.payload)
            except ValueError:
                row.unlink()
                continue
            notif.update(device._to_notification_target())
            notif["_device_id"] = device.id
            notifications.append(notif)
            queue_rows.append(row)
        if notifications:
            self.env["mobile.push.service"]._send(notifications, queue_rows=queue_rows)
            _logger.info("mobile_push: retried %s queued notification(s)", len(notifications))
        # housekeeping
        limit = fields.Datetime.now() - timedelta(days=KEEP_FAILED_DAYS)
        self.search([("state", "=", "failed"), ("create_date", "<", limit)]).unlink()

    @api.model
    def _fix_cron_for_version(self):
        """Odoo 17's ir.cron has ``numbercall`` (default 1 = run once). 18+ removed the field,
        so it cannot be set in XML that must load on all versions."""
        cron = self.env.ref("mobile_push_connector.ir_cron_mobile_push_retry", raise_if_not_found=False)
        if cron and "numbercall" in cron._fields:
            cron.sudo().write({"numbercall": -1})
