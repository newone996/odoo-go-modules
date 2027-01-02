-- Run by Odoo when a database is neutralized (odoo.sh staging/dev copies, `odoo-bin neutralize`):
-- a copy of production must never push to production users' phones.
UPDATE mobile_push_device SET active = false;
DELETE FROM mobile_push_queue;
DELETE FROM ir_config_parameter WHERE key IN ('mobile_push.relay_key', 'mobile_push.relay_key_scope');
DELETE FROM odoo_go_auth_handoff;
DELETE FROM ir_config_parameter WHERE key = 'mobile_push.relay_enabled';
DELETE FROM odoo_go_connect_code;
