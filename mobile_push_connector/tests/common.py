# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
from contextlib import contextmanager
from unittest.mock import patch

from odoo.tests.common import new_test_user

from ..models import mobile_push_service as svc
from ..compat import set_param

APP_ID = "uk.co.neostechnologies.odoogo"
RELAY = "https://relay.test/"


class FakeRelay:
    """Stands in for mobile_push_service._relay_post."""

    def __init__(self):
        self.calls = []
        self.sent = []  # notifications received by /v1/send
        self.mode = "ok"  # ok | raise | http500 | invalid | http401
        self.key = "test-relay-key"

    def __call__(self, url, payload, headers=None, timeout=None):
        self.calls.append((url, payload, headers or {}, timeout))
        if self.mode == "raise":
            raise ConnectionError("relay down")
        if url.endswith("/v1/register"):
            return 200, {"relay_key": self.key}
        if self.mode == "http500":
            return 500, {"error": "boom"}
        if self.mode == "http401":
            return 401, {"error": "unknown_key"}
        self.sent += payload["notifications"]
        status = "invalid_token" if self.mode == "invalid" else "ok"
        return 200, {"results": [{"token": n["token"], "status": status} for n in payload["notifications"]]}

    @property
    def send_calls(self):
        return [c for c in self.calls if c[0].endswith("/v1/send")]


class PushTestMixin:
    """Shared fixtures: two internal users with one device each, fake relay."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        icp = env["ir.config_parameter"].sudo()
        set_param(icp, "mobile_push.relay_url", RELAY)
        set_param(icp, "mobile_push.relay_enabled", "True")  # opt-in (test_opt_in.py covers "off")
        set_param(icp, "mobile_push.hide_content", "False")
        set_param(icp, "web.base.url", "https://mycompany.example.com")
        cls.alice = new_test_user(env, "mp_alice", groups="base.group_user,base.group_partner_manager", name="Alice Author",
                                  notification_type="inbox", email="alice@example.com")
        cls.bob = new_test_user(env, "mp_bob", groups="base.group_user,base.group_partner_manager", name="Bob Receiver",
                                notification_type="inbox", email="bob@example.com")
        Device = env["mobile.push.device"].sudo()
        cls.alice_dev = Device.create({"user_id": cls.alice.id, "token": "tok-alice-0123456789", "platform": "ios",
                                       "app_id": APP_ID, "environment": "production", "device_name": "Alice phone"})
        cls.bob_dev = Device.create({"user_id": cls.bob.id, "token": "tok-bob-0123456789", "platform": "android",
                                     "app_id": APP_ID, "environment": "production", "device_name": "Bob phone"})

    def setUp(self):
        super().setUp()
        self.env.cr.postcommit.clear()
        self.relay = FakeRelay()
        patcher = patch.object(svc, "_relay_post", self.relay)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.env.cr.postcommit.clear)

    def pending(self):
        """Notifications waiting for the commit (and forget them)."""
        items = list(self.env.cr.postcommit.data.get(svc.PENDING_KEY, []))
        self.env.cr.postcommit.clear()
        return items

    def pending_for(self, user):
        return [n for n in self.pending() if n["data"]["uid"] == user.id]

    @contextmanager
    def relay_mode(self, mode):
        old, self.relay.mode = self.relay.mode, mode
        try:
            yield
        finally:
            self.relay.mode = old
