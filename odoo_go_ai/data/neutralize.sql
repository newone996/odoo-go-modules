-- Run by Odoo when a database is neutralized (odoo.sh staging/dev copies, `odoo-bin neutralize`):
-- a copy of production must not spend the company's OpenAI credit or keep its key.
DELETE FROM ir_config_parameter WHERE key = 'odoo_go_ai.api_key';
