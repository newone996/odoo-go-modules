# Neos Clean Backend Theme for Odoo 16

A free backend theme by [Neos Technologies](https://odoo.neos-technologies.co.uk) that makes the Odoo web client
sleeker and calmer, a little closer to the Odoo.sh look, without moving anything your team relies on.

![Before and after](static/description/theme_before_after.gif)

## What it changes

- **Light top bar** with a hairline under it; the accent marks only what is active. Or keep Odoo's coloured bar,
  in your accent.
- **Apps menu as a grid of app icons** (Community's apps menu is a plain list of names).
- **One accent colour** from Settings: Plum (Odoo.sh style, default), Neos crimson, teal, ocean blue, forest green,
  slate, or your own `#RRGGBB` (refused if white text on it would be under 4.5:1 contrast, WCAG AA).
- **Softer kanban cards** on a light canvas, **calmer list views** (lighter lines, roomier rows, tabular numbers,
  clear selected rows), **form sheets as cards**, **underline notebook tabs**, softer dropdowns and dialogs.
- **Inter** typeface, bundled under the SIL Open Font License (`static/src/fonts/OFL.txt`). Nothing is loaded
  from Google Fonts or any other outside service.
- **Polished sign-in page**; with the Website app installed only the form card is refined.
- Optional **compact density**.

## How it works

Styling only: SCSS added to Odoo's own asset bundles plus one small OWL template extension (app icons in the apps
menu). The colours are Odoo's own SCSS variables, so every derived shade (hover, focus, selection) stays consistent
and a dark colour scheme that redefines Odoo's greys keeps working.

Saving the theme's Settings writes a three-line SCSS file of variables as an attachment and an `ir.asset`
"replace" record (the mechanism Odoo's website editor uses for customised styles); Odoo then recompiles its
bundles. Back on the defaults, both records are deleted. Uninstalling deletes them and the theme's
`ir.config_parameter` values, so nothing is left behind.

## Install

- **Self-hosted**: copy `neos_backend_theme` into your addons path, restart Odoo, *Apps > Update Apps List*,
  search "Neos Clean Backend Theme", *Activate*.
- **Odoo.sh**: add the folder to your repository (or this repository as a submodule on branch `16.0`), push to
  a staging branch, check it, merge to production, activate it in *Apps*.
- **Odoo Online**: not possible. Odoo Online only allows modules from Odoo's own list, not third-party code.

Then: *Settings > General Settings > Backend theme*.

## Compatibility

- Odoo 16, Community edition: tested (install, upgrade, uninstall; Discuss, CRM, Sales, Inventory, Invoicing,
  Contacts, Project, Calendar, Settings, dialogs, website editor, Arabic right-to-left, phone width).
- Enterprise: should work (Enterprise's own home menu is left alone); not yet tested by us.
- Dark mode: Odoo 16 Community has none; the theme uses Odoo's colour variables (Enterprise's dark mode not yet
  tested by us).
- Reports (PDF) keep their own fonts; the website keeps its own theme.

## Two themes: choose one

Want more impact? [Neos Bold Backend Theme](../neos_backend_theme_bold/README.md) (`neos_backend_theme_bold`)
builds on this module: split sign-in page with your logo, kanban lanes, gradient buttons, a big app launcher.
Installing Bold installs Clean as its base and shares its Settings; uninstall Bold to return to Clean.

## Pairs with Odoo Go

[Odoo Go](https://odoo.neos-technologies.co.uk/get?s=theme-clean) is the native iPhone, iPad and Android app for Odoo
by the same team.

## Licence

LGPL-3 (see `LICENSE`). Inter typeface © The Inter Project Authors, SIL Open Font License 1.1.

Neos Clean Backend Theme is made by Neos Technologies Ltd and is not affiliated with or endorsed by Odoo S.A.
Odoo is a trademark of Odoo S.A. Support: hello@neos-technologies.co.uk
