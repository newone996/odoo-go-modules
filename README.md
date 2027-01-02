# Odoo Go modules: free push notifications, single sign-on and Ask AI for the Odoo Go mobile app

[![License: LGPL-3](https://img.shields.io/badge/license-LGPL--3-blue.svg)](LICENSE)
[![Odoo 16 | 17 | 18 | 19 | 20](https://img.shields.io/badge/Odoo-16%20%7C%2017%20%7C%2018%20%7C%2019%20%7C%2020-714B67.svg)](#supported-versions)
[![Community & Enterprise](https://img.shields.io/badge/edition-Community%20%26%20Enterprise-875A7B.svg)](https://odoo.neos-technologies.co.uk/community-edition)
[![iPhone | iPad | Android](https://img.shields.io/badge/app-iPhone%20%7C%20iPad%20%7C%20Android-222.svg)](https://odoo.neos-technologies.co.uk)
[![Price: free](https://img.shields.io/badge/modules-free-success.svg)](#licence)

**This branch: Odoo 17.0** · other branches: [16.0](https://github.com/newone996/odoo-go-modules/tree/16.0) · [17.0](https://github.com/newone996/odoo-go-modules/tree/17.0) · [18.0](https://github.com/newone996/odoo-go-modules/tree/18.0) · [19.0](https://github.com/newone996/odoo-go-modules/tree/19.0) · [20.0](https://github.com/newone996/odoo-go-modules/tree/20.0)

Two free, open-source (LGPL-3) Odoo modules that turn your Odoo server into the perfect back end for
**[Odoo Go](https://odoo.neos-technologies.co.uk)**, the native iPhone, iPad and Android app for Odoo 17, 18,
19 and 20, Community and Enterprise.

Odoo Go is the best way to run Odoo from your phone: real native lists, kanban boards, calendars, pivot tables,
editable order lines, barcode scanning (on Community too), timesheets with a timer, chatter, Inbox, Activities and
Discuss. These modules add the parts that need a little help from the server:

- 🔔 **Instant push notifications** for chats, @mentions, Inbox messages and activities, with reply and mark-done
  straight from the notification.
- 🔑 **One-tap single sign-on** through the phone's own browser: Google, Microsoft, Odoo.com and any OAuth
  provider, passkeys and two-factor authentication all just work.
- 📱 **Connect your phone with a QR code**, plus a printable roll-out page to get the whole team onto the app in minutes.
- 🤖 **Ask AI**: plain-language questions about your live Odoo data ("how much have we invoiced this month?"),
  answered read-only with your own OpenAI key and the asking user's own access rights.

<p align="center">
  <img src="mobile_push_connector/static/description/cover.png" alt="Odoo Go Connector: instant notifications and one-tap sign-in for the Odoo Go app" width="49%">
  <img src="odoo_go_ai/static/description/cover.png" alt="Odoo Go AI: ask your Odoo questions in plain language" width="49%">
</p>

> Odoo Go is made by Neos Technologies Ltd (UK) and is not affiliated with or endorsed by Odoo S.A.
> Odoo is a trademark of Odoo S.A.

## The modules

| Module | Technical name | Version | What it does | Depends on |
|---|---|---|---|---|
| [Odoo Go Connector](mobile_push_connector/README.md) | `mobile_push_connector` | 17.0.1.2.0 | Push notifications (opt-in, via the Odoo Go push relay), single sign-on through the phone's browser, "Connect your phone" QR codes and team roll-out | `mail` |
| [Odoo Go AI](odoo_go_ai/README.md) | `odoo_go_ai` | 17.0.1.0.1 | Ask AI: plain-language questions about your data, answered with your own OpenAI key (read-only) | `base_setup` |
| [Neos Clean Backend Theme](neos_backend_theme/README.md) | `neos_backend_theme` | 17.0.1.0.0 | Free theme, calm and close to Odoo.sh: light top bar, apps menu with icons, softer cards and lists, Inter font, polished sign-in page, one accent colour from Settings | `base_setup`, `web` |
| [Neos Bold Backend Theme](neos_backend_theme_bold/README.md) | `neos_backend_theme_bold` | 17.0.1.0.0 | Free bold theme on top of Clean: split sign-in page with your logo, kanban lanes, gradient buttons, big app launcher, lists as cards | `neos_backend_theme` |

**Bonus: two free backend themes**, pick one: [Neos Clean Backend Theme](neos_backend_theme/README.md) keeps Odoo calm
and close to the Odoo.sh look; [Neos Bold Backend Theme](neos_backend_theme_bold/README.md) builds on it with a split
sign-in page, kanban lanes and gradients. Both work with or without the Odoo Go modules.

<p align="center"><img src="neos_backend_theme/static/description/cover.png" alt="Neos Clean Backend Theme" width="49%"> <img src="neos_backend_theme_bold/static/description/cover.png" alt="Neos Bold Backend Theme" width="49%"></p>

Both are optional. The app works with any Odoo 17–20 database without them; install them to get instant push,
browser single sign-on and Ask AI. Full details are in each module's README.

## Screenshots

<p align="center">
  <img src="https://odoo.neos-technologies.co.uk/odoo-go/v2/iphone-home-light.webp" alt="Odoo Go home screen on iPhone: overdue, due today, unread inbox and every Odoo app" width="24%">
  <img src="https://odoo.neos-technologies.co.uk/odoo-go/v2/iphone-sales-order-light.webp" alt="Editing a sales order natively in Odoo Go" width="24%">
  <img src="https://odoo.neos-technologies.co.uk/odoo-go/v2/iphone-barcode-transfer-light.webp" alt="Barcode scanning a transfer in Odoo Go, on Community or Enterprise" width="24%">
  <img src="https://odoo.neos-technologies.co.uk/odoo-go/v2/iphone-ask-ai.webp" alt="Ask AI in Odoo Go, answered from live Odoo data" width="24%">
</p>

<p align="center">
  <img src="mobile_push_connector/static/description/connector_push_screenshot.png" alt="Odoo push notification on iPhone from the Odoo Go Connector" width="49%">
  <img src="mobile_push_connector/static/description/connector_sso_screenshot.png" alt="Single sign-on to Odoo through the phone's browser" width="49%">
</p>
<p align="center">
  <img src="odoo_go_ai/static/description/ai_answer_screenshot.png" alt="Odoo Go AI answering a question from live Odoo data" width="49%">
  <img src="mobile_push_connector/static/description/connector_settings_screenshot.png" alt="Odoo Go Connector settings in Odoo" width="49%">
</p>

## Install

Pick the branch that matches your Odoo version (`16.0`, `17.0`, `18.0`, `19.0` or `20.0`).

### odoo.sh

1. Add the modules to your odoo.sh repository, either as a submodule:

   ```bash
   git submodule add -b 17.0 https://github.com/newone996/odoo-go-modules.git odoo-go-modules
   git commit -m "Add Odoo Go modules"
   ```

   or by copying the `mobile_push_connector` and/or `odoo_go_ai` folders into your repository.
2. Push. odoo.sh builds the branch (try a staging branch first: the modules neutralise themselves in staging
   copies, so a staging database never pushes to colleagues' phones).
3. In Odoo: **Apps › Update Apps List**, search for "Odoo Go" and **Activate**.

### Self-hosted / partner-hosted

```bash
cd /path/to/your/addons
git clone -b 17.0 https://github.com/newone996/odoo-go-modules.git
# add /path/to/your/addons/odoo-go-modules to addons_path in odoo.conf, then:
sudo systemctl restart odoo
```

Then **Apps › Update Apps List** › search "Odoo Go" › **Activate**. Outgoing HTTPS from the Odoo server to the
push relay must be allowed for push. Multiple workers are fine.

### Odoo Online (yourcompany.odoo.com)

Odoo Online does not allow third-party modules, and **there is nothing to install**: Odoo Go works with Odoo
Online out of the box (just type your company name to sign in). Notifications then arrive through periodic checks
instead of instant push, and Ask AI on live data needs the module, so it is not available there.

### Turn things on

- **Push notifications** are **off until an administrator opts in**: *Settings › General Settings › Odoo Go
  Connector › Send notifications to phones via the Odoo Go relay*. Then use **Send test notification**.
- **Single sign-on** and **Connect your phone** work straight after installation, with nothing to configure.
- **Ask AI** starts once an administrator adds the company's OpenAI API key in Settings.

## Supported versions

| Odoo | Branch | Community | Enterprise | odoo.sh | Self-hosted | Odoo Online |
|---|---|---|---|---|---|---|
| 16.0 | [`16.0`](https://github.com/newone996/odoo-go-modules/tree/16.0) | ✅ | ✅ | ✅ | ✅ | – (Odoo Online no longer runs 16) |
| 17.0 | [`17.0`](https://github.com/newone996/odoo-go-modules/tree/17.0) | ✅ | ✅ | ✅ | ✅ | App works; modules can't be installed |
| 18.0 | [`18.0`](https://github.com/newone996/odoo-go-modules/tree/18.0) | ✅ | ✅ | ✅ | ✅ | App works; modules can't be installed |
| 19.0 | [`19.0`](https://github.com/newone996/odoo-go-modules/tree/19.0) | ✅ | ✅ | ✅ | ✅ | App works; modules can't be installed |
| 20.0 | [`20.0`](https://github.com/newone996/odoo-go-modules/tree/20.0) | ✅ | ✅ | ✅ | ✅ | App works; modules can't be installed |

## External services and data

- **Odoo Go Connector:** push notifications are **off until an administrator opts in**. Then each notification
  (push token, sender, record/channel name, message excerpt unless hidden, unread count, database address and
  name, record ids) goes to the Odoo Go push relay run by Neos Technologies Ltd, which forwards it to Apple or
  Google without storing it. Single sign-on and QR sign-in send nothing outside the database.
- **Odoo Go AI:** nothing is sent until an administrator adds an OpenAI API key; then each question and the data
  needed to answer it (only what the asking user may read) go to OpenAI under that key. Neos never sees the
  questions or the data.

## Get the app: Odoo Go

Odoo Go is a native app for **iPhone, iPad and Android**, for Odoo 17, 18, 19 and 20, Community and
Enterprise, on Odoo Online, odoo.sh or your own server. Every feature comes with a **free trial (7 days on Android), then £7.99 once**:
no subscription, no per-user fees.

**Android: out now on Google Play** (listed there as “Go for Odoo”). iPhone and iPad: coming soon to the App Store.

[![Get it on Google Play](https://img.shields.io/badge/Get_it_on-Google_Play-c31432?style=for-the-badge&logo=googleplay&logoColor=white)](https://odoo.neos-technologies.co.uk/get?s=github)
![iPhone: coming soon](https://img.shields.io/badge/iPhone-coming_soon-555555?style=for-the-badge&logo=apple&logoColor=white)

- [Odoo Go: the native Odoo app for iPhone, iPad and Android](https://odoo.neos-technologies.co.uk)
- [All features](https://odoo.neos-technologies.co.uk/features)
- [Barcode scanning for Odoo, on Community and Enterprise](https://odoo.neos-technologies.co.uk/barcode)
- [Timesheets with a week view and task timer](https://odoo.neos-technologies.co.uk/timesheets)
- [A mobile app for Odoo Community edition](https://odoo.neos-technologies.co.uk/community-edition)
- [Pricing](https://odoo.neos-technologies.co.uk/pricing)
- [How Odoo Go compares with other Odoo mobile apps](https://odoo.neos-technologies.co.uk/compare)
- [Guides](https://odoo.neos-technologies.co.uk/guides) · [Odoo mobile FAQ](https://odoo.neos-technologies.co.uk/guides/odoo-mobile-faq)

## Licence

LGPL-3 (see [`LICENSE`](LICENSE)). The modules are free. Issues and pull requests welcome.

Support: [hello@neos-technologies.co.uk](mailto:hello@neos-technologies.co.uk) ·
[odoo.neos-technologies.co.uk](https://odoo.neos-technologies.co.uk) · Neos Technologies Ltd, United Kingdom.
