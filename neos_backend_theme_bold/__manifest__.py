# Part of Neos Bold Backend Theme. See LICENSE file for full copyright and licensing details.
{
    "name": "Neos Bold Backend Theme",
    "summary": "A bold, modern look for the Odoo web client: split sign-in page with your logo, kanban lanes with "
               "floating cards, gradient buttons, pill status bars, a big app launcher and card-style lists. Free.",
    "description": """
The bold edition of the free Neos backend theme by Neos Technologies Ltd. Pure styling (SCSS and small templates):
no change to your data, records or business logic.

* Split sign-in page: your company name and logo on a dark brand panel, the sign-in card beside it
* Kanban boards as rounded lanes with floating cards that lift on hover
* Gradient primary buttons and active menu, pill-shaped status bars, a big frosted app launcher
* Lists as cards with a header strip and zebra rows; roomy form sheets with field groups as cards
* Chatter as a clean timeline; tidier Discuss and Settings

Builds on Neos Clean Backend Theme, which is installed with it and keeps the accent colour, top bar and density
settings (Settings > General Settings > Backend theme). Uninstall this module to go back to the Clean look.

Pairs with Odoo Go, the native mobile app for Odoo (iPhone, iPad, Android).
Not affiliated with or endorsed by Odoo S.A.
""",
    "version": "20.0.1.0.0",
    "category": "Themes/Backend",
    "author": "Neos Technologies Ltd",
    "maintainer": "Neos Technologies Ltd",
    "website": "https://odoo.neos-technologies.co.uk",
    "support": "hello@neos-technologies.co.uk",
    "license": "LGPL-3",
    "price": 0,
    "currency": "EUR",
    "depends": ["neos_backend_theme"],
    "data": [
        "views/login_templates.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "neos_backend_theme_bold/static/src/scss/bold.scss",
            "neos_backend_theme_bold/static/src/xml/navbar_bold.xml",
        ],
        "web.assets_frontend": [
            "neos_backend_theme_bold/static/src/scss/login_bold.scss",
        ],
    },
    "images": [
        "static/description/cover.png",
        "static/description/bold_before_after_screenshot.png",
        "static/description/bold_login_screenshot.png",
        "static/description/bold_apps_menu_screenshot.png",
        "static/description/bold_list_screenshot.png",
        "static/description/bold_form_screenshot.png",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
