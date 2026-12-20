# Part of Odoo Go AI. See LICENSE file for full copyright and licensing details.
{
    "name": "Odoo Go AI",
    "summary": "Ask your Odoo questions in plain language from the Go for Odoo mobile app and get answers from "
               "your live data, read-only. Uses an external service (OpenAI) with your own API key: the question and "
               "the records needed to answer it are sent to OpenAI once an admin adds a key",
    "description": """
Natural-language questions about the whole Odoo database from the Go for Odoo mobile app (iOS and Android,
shown as "Odoo Go" on the phone), e.g. "how much have we invoiced this month?".

* Uses an EXTERNAL SERVICE, OpenAI, with the company's own API key: nothing is sent until an administrator adds a
  key in Settings. Then each question (and the earlier turns of that conversation), the asking person's name,
  language, time zone and companies, the Odoo version and installed apps, and the record data the lookups return
  (only what that person may read) are sent to OpenAI under that key.
* Read-only; every lookup runs as the asking user with their own access rights.

Odoo Go is made by Neos Technologies Ltd and is not affiliated with or endorsed by Odoo S.A. or OpenAI.
""",
    # Odoo prefixes a bare version with the series (17.0/18.0/19.0) automatically.
    # scripts/make-release-branches.sh rewrites it to e.g. "18.0.1.0.0" for apps.odoo.com.
    "version": "20.0.1.0.1",
    "category": "Productivity",
    "author": "Neos Technologies Ltd",
    "maintainer": "Neos Technologies Ltd",
    "website": "https://odoo.neos-technologies.co.uk",
    "support": "hello@neos-technologies.co.uk",
    "license": "LGPL-3",
    "price": 0,
    "currency": "EUR",
    "depends": ["base_setup"],
    "external_dependencies": {"python": ["requests"]},
    "data": [
        # ACLs/record rules (17-19) or ir.access (20+) are written by code: see compat.py
        "security/access.xml",
        "views/odoo_go_ai_log_views.xml",
        "views/res_config_settings_views.xml",
        "views/menus.xml",
    ],
    # first image = cover (thumbnail); the first *_screenshot is the big screenshot on apps.odoo.com
    "images": [
        "static/description/cover.png",
        "static/description/ai_answer_screenshot.png",
        "static/description/ai_records_screenshot.png",
        "static/description/ai_app_screenshot.png",
        "static/description/ai_settings_screenshot.png",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
