# Part of Neos Backend Theme. See LICENSE file for full copyright and licensing details.
{
    "name": "Neos Clean Backend Theme",
    "summary": "A sleeker, calmer look for the Odoo web client: light top bar, app icon menu, soft cards and lists, "
               "the Inter font, a polished login page and one accent colour you choose in Settings. Free.",
    "description": """
The clean edition of the free Neos backend theme by Neos Technologies Ltd. Pure styling (SCSS and one small template): no change to your data,
records or business logic, and uninstalling restores Odoo's own look.

* Light, refined top bar (or Odoo's coloured bar, in your accent) and an apps menu with app icons
* One accent colour, chosen in Settings: Plum (Odoo.sh style), Neos crimson, teal, ocean blue, forest green, slate
  or your own colour (checked for readable contrast)
* Softer kanban cards, calmer list views with clearer selection, form sheets as cards, underline tabs
* Inter typeface bundled with the module (SIL Open Font License), no external font service
* Polished sign-in page; optional compact density
* Tested on Community; uses Odoo's own colour variables, so dark mode keeps working where your edition has it

Want more impact? Neos Bold Backend Theme builds on this one (split sign-in page, kanban lanes, gradients).

Pairs with Odoo Go, the native mobile app for Odoo (iPhone, iPad, Android).
Not affiliated with or endorsed by Odoo S.A.
""",
    # tools rewrite a bare version to <series>.x.y.z for apps.odoo.com
    "version": "20.0.1.0.0",
    "category": "Themes/Backend",
    "author": "Neos Technologies Ltd",
    "maintainer": "Neos Technologies Ltd",
    "website": "https://odoo.neos-technologies.co.uk",
    "support": "hello@neos-technologies.co.uk",
    "license": "LGPL-3",
    "price": 0,
    "currency": "EUR",
    "depends": ["base_setup", "web"],
    "data": [
        "views/res_config_settings_views.xml",
    ],
    "assets": {
        "web._assets_primary_variables": [
            ("before", "web/static/src/scss/primary_variables.scss",
             "neos_backend_theme/static/src/scss/user_values.scss"),
            ("before", "web/static/src/scss/primary_variables.scss",
             "neos_backend_theme/static/src/scss/primary_variables.scss"),
            ("after", "web/static/src/scss/primary_variables.scss",
             "neos_backend_theme/static/src/scss/secondary_variables.scss"),
        ],
        "web.assets_backend": [
            "neos_backend_theme/static/src/scss/fonts.scss",
            "neos_backend_theme/static/src/scss/theme.scss",
            "neos_backend_theme/static/src/xml/navbar.xml",
        ],
        "web.assets_frontend": [
            "neos_backend_theme/static/src/scss/fonts.scss",
            "neos_backend_theme/static/src/scss/login.scss",
        ],
    },
    # first image = cover (thumbnail); the first *_screenshot is the big screenshot on apps.odoo.com
    "images": [
        "static/description/cover.png",
        "static/description/theme_before_after_screenshot.png",
        "static/description/theme_apps_menu_screenshot.png",
        "static/description/theme_list_screenshot.png",
        "static/description/theme_form_screenshot.png",
        "static/description/theme_accents_screenshot.png",
        "static/description/theme_login_screenshot.png",
        "static/description/theme_settings_screenshot.png",
    ],
    "uninstall_hook": "uninstall_hook",
    "installable": True,
    "application": False,
    "auto_install": False,
}
