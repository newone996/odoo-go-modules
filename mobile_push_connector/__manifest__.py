# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
{
    "name": "Odoo Go Connector",
    "summary": "Instant push notifications, replies from the notification and one-tap single sign-on for the "
               "Odoo Go mobile app (iPhone, iPad, Android). Push is opt-in and uses an external relay: device "
               "token, sender, message excerpt, database address/name and record ids are sent once an admin enables it",
    "description": """
Companion module for the Odoo Go mobile app (iOS and Android).

* Push notifications for chat messages, @mentions, Inbox and activities. OPT-IN and uses an EXTERNAL SERVICE:
  nothing is sent until an administrator ticks "Send notifications to phones via the Odoo Go relay" in Settings.
  Then each notification (phone push token, sender name, record/channel name, up to 240 characters of the message
  unless content hiding is on, unread count, database web address and name, record ids) goes to the Odoo Go push
  relay run by Neos Technologies Ltd, which forwards it to Apple or Google without storing it.
* "Connect your phone": a QR code in every user's menu signs the app in without typing (single use, 2 minutes);
  admins can print an invite page or send a Discuss message to the team. Sends nothing outside the database.
* Single sign-on in the app (Google, Microsoft, any OAuth provider, passkeys, 2FA) through the phone's browser.
  Sends nothing outside the database and needs no opt-in.
* "Odoo partner reference" (optional, Settings): the reference of the Odoo partner who set up Odoo Go for you
  (Odoo Go partner programme). The module sends nothing for it; the Odoo Go app reads it after sign-in and adds only
  this reference to its anonymous trial and purchase counts, so that partner is credited.

Odoo Go is made by Neos Technologies Ltd and is not affiliated with or endorsed by Odoo S.A.
""",
    # Odoo prefixes a bare version with the series (17.0/18.0/19.0) automatically.
    # tools/make_release_branches.sh rewrites it to e.g. "18.0.1.0.0" for apps.odoo.com.
    "version": "19.0.1.2.0",
    "category": "Productivity/Discuss",
    "author": "Neos Technologies Ltd",
    "maintainer": "Neos Technologies Ltd",
    "website": "https://odoo.neos-technologies.co.uk",
    "support": "hello@neos-technologies.co.uk",
    "license": "LGPL-3",
    "price": 0,
    "currency": "EUR",
    "depends": ["mail"],
    "external_dependencies": {"python": ["requests"]},
    "data": [
        # ACLs/record rules (17-19) or ir.access (20+) are written by code: see compat.py
        "security/access.xml",
        "data/ir_cron.xml",
        "views/mobile_push_views.xml",
        "views/odoo_go_rollout_views.xml",
        "views/res_config_settings_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "mobile_push_connector/static/src/js/user_menu.js",
        ],
    },
    # first image = cover (thumbnail); the first *_screenshot is the big screenshot on apps.odoo.com
    "images": [
        "static/description/cover.png",
        "static/description/connector_push_screenshot.png",
        "static/description/connector_reply_screenshot.png",
        "static/description/connector_sso_screenshot.png",
        "static/description/connector_app_screenshot.png",
        "static/description/connector_settings_screenshot.png",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
