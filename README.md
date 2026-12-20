# Odoo Go modules for Odoo 20.0

Free companion modules for the **Go for Odoo** mobile app (iPhone, iPad, Android; shown as "Odoo Go" on the
phone), by Neos Technologies Ltd. Not affiliated with or endorsed by Odoo S.A.

This branch is for **Odoo 20.0** (Community and Enterprise, odoo.sh and self-hosted). Other branches: 17.0,
18.0, 19.0, 20.0.

| Module | Technical name | Version | What it does |
|---|---|---|---|
| [Odoo Go Connector](mobile_push_connector/README.md) | `mobile_push_connector` | 20.0.1.1.1 | Push notifications (opt-in, via the Odoo Go push relay) and single sign-on through the phone's browser |
| [Odoo Go AI](odoo_go_ai/README.md) | `odoo_go_ai` | 20.0.1.0.1 | Ask AI: plain-language questions about your data, answered with your own OpenAI key (read-only) |

## Install

- **odoo.sh:** add this repository as a Git submodule (branch `20.0`) or copy the module folder(s) into
  your repository, push, then *Apps > Update Apps List* and activate.
- **Self-hosted:** copy the module folder(s) into your addons path, restart Odoo, update the Apps list and
  activate.
- Not for Odoo Online (no third-party Python modules there).

## External services and data

- **Odoo Go Connector**: push notifications are **off until an administrator opts in** (Settings > General
  Settings > Odoo Go Connector). Then each notification (push token, sender, record/channel name, message excerpt
  unless hidden, unread count, database address and name, record ids) goes to the Odoo Go push relay run by
  Neos Technologies Ltd, which forwards it to Apple or Google. Single sign-on sends nothing outside the database.
- **Odoo Go AI**: nothing is sent until an administrator adds an OpenAI API key; then each question and the data
  needed to answer it (only what the asking user may read) go to OpenAI under that key.

## Licence and support

LGPL-3 (see `LICENSE`). Free. Support: hello@neos-technologies.co.uk · https://odoo.neos-technologies.co.uk
