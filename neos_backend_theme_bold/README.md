# Neos Bold Backend Theme for Odoo 19

The bold edition of the free Neos backend theme by [Neos Technologies](https://odoo.neos-technologies.co.uk): a
striking, modern Odoo web client that stays clean and readable (WCAG AA text contrast).

![Before and after](static/description/bold_before_after.gif)

## What it changes

- **Split sign-in page**: your company name and logo on a dark brand panel (crimson and teal glow, fine circuit
  lines), the sign-in card on the right. Phones get the card only. With the Website app, the website's own sign-in
  page is kept.
- **Kanban lanes**: each column a soft rounded lane; cards with 14 px corners and layered shadows lift on hover.
- **Gradient accent** on primary buttons, the open menu section and the current status step; pill status bars.
- **Big app launcher** (frosted panel, large icons) and the current app's icon in the top bar.
- **Lists as cards**: header strip, zebra rows, accent row marker on hover, sticky header kept.
- **Forms**: roomier sheets, field groups as soft cards, accent section headers; chatter as a timeline of cards.
- Tidier Discuss sidebar and Settings.

## How it relates to the Clean theme

`neos_backend_theme_bold` depends on [Neos Clean Backend Theme](../neos_backend_theme/README.md)
(`neos_backend_theme`), so installing Bold installs Clean as its base. Accent colour, top bar style and compact
density stay in *Settings > General Settings > Backend theme* and apply to both. Uninstall Bold to go back to the
Clean look; uninstall Clean too for Odoo's own look.

## Install

- **Self-hosted**: copy both `neos_backend_theme` and `neos_backend_theme_bold` into your addons path, restart
  Odoo, *Apps > Update Apps List*, search "Neos Bold Backend Theme", *Activate*.
- **Odoo.sh**: add both folders (or this repository as a submodule on branch `19.0`), push to staging, check,
  merge, activate.
- **Odoo Online**: not possible (third-party modules are not allowed there).

## Compatibility

Odoo 19 Community tested (install, upgrade, uninstall, switching Clean ↔ Bold, main app screens, dialogs, website
editor, Arabic RTL, phone width). Enterprise: should work, not yet tested by us.

## Pairs with Odoo Go

[Odoo Go](https://odoo.neos-technologies.co.uk/get?s=theme-bold) is the native iPhone, iPad and Android app for
Odoo by the same team.

## Licence

LGPL-3 (see `LICENSE`). Made by Neos Technologies Ltd; not affiliated with or endorsed by Odoo S.A. Odoo is a
trademark of Odoo S.A. Support: hello@neos-technologies.co.uk
