# Odoo Go Connector (`mobile_push_connector`)

Companion module for the Odoo Go mobile app (iOS and Android): **push notifications** and **sign-in through the
phone's browser**, so single sign-on (Google, Microsoft, Odoo.com or any OAuth provider, passkeys, 2FA) works in the
app. (Display name until 1.0.x: "Mobile Push Connector"; the
technical name is unchanged.)

> **Push is opt-in.** After installation nothing is sent outside the database until an administrator ticks
> *Settings › General Settings › Odoo Go Connector › Send notifications to phones via the Odoo Go relay* (the setting
> explains what is sent). Phones can register meanwhile; the app tells people to ask their administrator. Single
> sign-on works without it.
Odoo Go is made by Neos Technologies Ltd and is not affiliated with or endorsed by Odoo S.A.

- Works on **Odoo 16.0, 17.0, 18.0, 19.0 and 20.0** (tests also pass on saas-20.1), Community and Enterprise, from one
  source tree.
- Depends only on `mail`. Licence: LGPL-3. Free.
- odoo.sh, self-hosted and partner-hosted Odoo. (Odoo Online cannot install third-party modules; the app then
  falls back to periodic checks — nothing to install.)

## What people get

| Push | When | Respects |
|---|---|---|
| **Chat** | a message in a direct message or group chat you are in; in a channel only if your Discuss setting for that channel is "All messages" (Odoo 18/19) | muted conversations, "Nothing" / "Mentions only" settings |
| **Mention** | someone @mentions you in a channel or in the chatter of any record | — |
| **Inbox** | a message that lands in your Odoo Inbox (you follow the record and chose "Handle in Odoo" for notifications) | your Odoo notification preference |
| **Activity** | someone else schedules an activity for you or reassigns one to you | — |

You never get a push for your own messages or activities. One push per message per device (a mention that is also an
Inbox notification is sent once, as a mention). The app badge shows your Inbox count.

Each person can switch each kind on or off in the app, and can **hide message content** (the lock screen then shows
only the sender and "New message"; the text is not sent to the relay at all).

## Install

### odoo.sh
1. Add the module to your odoo.sh Git repository, either
   - as a submodule: `git submodule add -b 18.0 <repository URL> odoo-go-push` (use your Odoo version's branch), or
   - by copying the `mobile_push_connector` folder into the repository root (or any addons folder of the branch).
2. Push the branch. odoo.sh builds it (try it on a staging branch first).
3. In Odoo: **Apps** › *Update Apps List* › search "Odoo Go Connector" (or `mobile_push_connector`) › **Activate**.

Staging and development branches on odoo.sh are copies of production: the module's neutralisation script deactivates
all registered phones and forgets the relay key in those copies, so a staging database never pushes to your colleagues'
phones. Phones that sign in to the staging database register again there.

### Self-hosted
Copy `mobile_push_connector` into a directory of your `addons_path`, restart Odoo, then **Apps** › *Update Apps List* ›
**Activate**. Outgoing HTTPS from the Odoo server to the relay must be allowed. Several workers are fine (see below).

### apps.odoo.com
When published, install it from the Apps store like any other module.

## Sign-in through the phone's browser (single sign-on)

Google refuses sign-in inside an app's embedded web view, and Microsoft conditional access often does too. With this
module, Odoo Go opens your **normal Odoo login page in the phone's own browser** (Safari / Chrome, the system sign-in
sheet), so every login method your database uses works: password, two-factor authentication, passkeys and every
OAuth button (`auth_oauth`). Afterwards the browser hands the app a one-time code and the app gets **its own Odoo
session**. Nothing to configure.

How it works (`/odoo_go/auth/info`, `/start`, `/finish`, `/exchange`; full contract in `docs/DESIGN.md` §12.1):
1. The app opens `/odoo_go/auth/start` with a PKCE challenge (SHA-256 of a secret that never leaves the phone)
   and, optionally, the OAuth provider the person tapped (then the browser goes straight to that provider).
2. The person signs in on Odoo's login page as usual. Odoo then opens `/odoo_go/auth/finish`, which creates a random
   one-time code (valid 120 seconds, single use, bound to that person and that sign-in attempt, and only to the
   browser that started it) and passes it to the app through the `odoogo://` link.
3. The app sends the code and its secret to `/odoo_go/auth/exchange`; Odoo checks them and creates a new session for
   the app exactly as its own login does. It ends like any Odoo session: on logout, password change or deactivation.
   Signing out in the browser does not sign the app out, and vice versa.

**Data:** the sign-in handoff sends nothing outside your database — no third party (not Neos, not the relay) is
contacted. Odoo stores, for at most about 10 minutes, the PKCE challenge, the app's state value, the time, the IP
address, the user once signed in, and one-way hashes of the code and of the browser cookie; rows are deleted when the
code is used, and expired rows by Odoo's daily clean-up. Logs record outcomes, IP and user id, never codes or
secrets. Repeated failures from one IP address are rate-limited.

## Connect your phone (QR) and roll-out

Every internal user has **Connect your phone** in the user menu: a page (`/odoo_go/connect`) with a QR code drawn on
the server that signs the app in as that person — single use, 120 s, refreshed every 90 s. Administrators get
**Settings › Odoo Go Connector › Roll out to your team**: a printable invite page (`/odoo_go/connect/team`, QR with
the database address only) and an optional Discuss message to chosen people/groups, sent only when they press Send.
Nothing leaves the database; no opt-in needed. Details: `docs/DESIGN.md` §14.1.

## Settings

**Settings › General Settings › Odoo Go Connector**:
- **Send notifications to phones via the Odoo Go relay** — the opt-in (off by default). While off: no notification is
  built, queued or sent, the relay is never contacted, the test button explains that push is off, and
  `/mobile_push/info` returns `relay_enabled: false, needs_admin_opt_in: true`. Switching it off empties the retry
  queue. The other push settings appear once it is on.
- **Relay URL** — the Neos push relay. Leave the default unless Neos tells you otherwise.
- **Hide message content in push notifications** — company-wide: applies to everyone (people can additionally hide
  content for themselves, but cannot show it when this is on).
- **Send test notification** — sends a test push to *your* registered phones.
- **Registered devices** — opens the device list.
- **Odoo partner reference** — optional; only if an Odoo partner set up Odoo Go for you (Odoo Go partner programme),
  the reference they give you, e.g. `acme-erp`. Saved trimmed and lower-case in System Parameters as
  `odoo_go.partner_ref`; it must be 2–48 characters of `a-z`, `0-9` and `-`, starting with a letter or digit
  (anything else is refused); empty removes it. `/mobile_push/info` then returns `"partner_ref": "acme-erp"` (the key
  is absent when none is set). **The module sends nothing for this setting.** After sign-in the Odoo Go app reads it
  and adds only this reference to its anonymous trial and purchase counts (for 12 months), so that partner is
  credited; nothing else is added.

**Settings › Technical › Mobile Push** (developer mode): *Devices* (all phones, with platform, app version, last seen;
deactivate one to stop pushes to it) and *Retry Queue*.

People manage their own devices from the app; they can only see and remove their own registrations. Administrators
(Settings group) see all.

## What data goes to the relay, and privacy

The relay is a small service run by Neos Technologies Ltd that holds the Apple (APNs) and Google (FCM) credentials of the
Odoo Go app — those cannot be shipped inside an Odoo module. For each push, Odoo sends the relay:

- the **device token** the phone got from Apple/Google, the platform, app id and environment;
- the **title** (sender name), **subtitle** (record or channel name) and **body** (first 240 characters of the message,
  as plain text) — *unless hide content is on*, in which case only the sender name and "New message"/"New activity";
- the **badge** number (your Inbox count) and a small data block that lets the app open the right screen:
  your Odoo **base URL**, **database name**, **user id**, the record's model and id, message id / activity id.

Once, when the first push is sent, Odoo registers with the relay by sending its **database UUID**, **base URL**, Odoo
version and module version, and receives a relay key (stored in System Parameters as `mobile_push.relay_key`).

The relay forwards each push to Apple or Google and **does not store** message content, tokens, URLs or database
names. It keeps only a one-way hash of your relay key and of your database identity, and delivery counters. Its logs
contain no message content and only short one-way hashes of device tokens. Apple's and Google's push services then
deliver the notification to the phone under their own terms.

No data is sent anywhere until someone signs in to the Odoo Go app and registers a phone. The optional Odoo partner
reference (see Settings) is never sent by the module; only the app reads it.

## How it hooks into Odoo (for developers)

- **Sign-in handoff** (`controllers/auth.py`, `models/odoo_go_auth_handoff.py`, `compat.new_login_session`): the
  session is created with Odoo's own steps (new store session, `finalize` → `session_token`, rotation at the end of
  the request, `_update_last_login`; 20+ `odoo.http.session.finalize` with `_after_session_login`). The optional
  `provider` parameter reuses auth_oauth's `list_providers` (17-20: the provider URL; saas-20.1:
  `/web/login-with/<id>`), so state and redirect_uri are exactly those of the login page button.

All checked against the Odoo 16.0, 17.0, 18.0, 19.0, 20.0 and saas-20.1 sources.

- **Messages — `mail.thread._notify_thread`** (override, after `super()`). In all three versions this method computes
  the recipients with `_notify_get_recipients`, creates the `mail.notification` Inbox rows and returns
  `recipients_data` (a list of dicts with partner `id`, `notif` = `inbox`/`email`/`web_push`, …).
  `discuss.channel` overrides `_notify_get_recipients` (members who should be notified get `notif="web_push"`) and
  `_notify_thread` (calls `super()`), so the same override sees channel messages. From `recipients_data` and
  the message's `partner_ids` (mentions):
  - channel: mentioned → *mention*; `web_push` recipient → *chat*; `inbox` → *inbox*;
  - other records: mentioned in a `comment` → *mention*; `inbox` recipient → *inbox*.
  The author is excluded. Scheduled notifications (`scheduled_date` in the future) are skipped and pushed when
  `mail.message.schedule` calls `_notify_thread` again.
- **Odoo 16** (16.0 branch): Discuss channels are `mail.channel` / `mail.channel.member` (`compat.CHANNEL_MODEL`;
  push payloads carry `model: "mail.channel"`). 16's channel recipients are only the @mentioned partners, so the
  module adds the members of DMs and group chats itself, as 17 does (16 has no mute or per-channel notification
  setting). 16 views use `attrs` (17+ reject it): the 16.0 branch gets `odoo-addons/series-16.0/` on top (settings
  as `div.o_setting_box`, `fa-arrow-right`, Bootstrap 5.1 `bg-danger`); list columns hide with `invisible="1"`.
- **Who counts as a chat recipient** is Odoo's own decision, which differs per version: 17 pushes DMs and group chats
  (not muted) and, in public channels, only mentions; 18 and 19 also honour per-channel "All messages / Mentions only /
  Nothing" and the user-level default (mentions only). On top, the module re-applies the member's `mute_until_dt`
  and `custom_notifications` (17 does not apply `custom_notifications` itself).
- **Activities — `mail.activity.create` / `write`** (user_id changed) push to the assignee when the current user is
  someone else. Odoo also posts an "assigned to you" `message_notify` from `action_notify`; that call runs with
  `mobile_push_skip` in the context so it does not cause a second (Inbox) push.
- **Sending** happens after commit via `cr.postcommit` — one callback per transaction, batched (100 per request),
  5 s timeout, in its own cursor. Building the notifications runs in a savepoint and never raises into the user's
  transaction. Failures (relay down, 5xx) go to `mobile.push.queue`; a cron retries every 5 minutes, **once**, claiming
  rows with `FOR UPDATE SKIP LOCKED`; delivered rows are deleted and failed rows lose their payload. Results
  `invalid_token` deactivate the device.
- **Multi-worker (odoo.sh)**: no in-memory state. Pending pushes live in the committing cursor's `postcommit.data`;
  the relay key lives in `ir.config_parameter` and is obtained under a PostgreSQL advisory lock (re-read with SQL, as
  parameter values are cached per worker); a key is bound to (relay URL, database UUID, base URL), so a copied
  database or a new relay URL gets its own key.
- **Version differences handled in code** (`compat.py`: `MAJOR` also parses saas `"saas~20"`): access rights are
  written by `mobile.push.device._setup_access` (ACLs + record rules on 17-19, `ir.access` on 20+, which has no
  `ir.model.access`/`ir.rule`); `ir.config_parameter` through `compat.get_param/set_param` (20 has only typed
  getters/setters); `_notify_thread` without `msg_vals` on 20; channel messages hooked on `discuss.channel` too
  (saas-20.1's discuss.channel is no longer a mail.thread); JSON routes use `type="jsonrpc"` on 19+
  (`"json"` on 17/18); unique constraint via `models.Constraint` on 19 (`_sql_constraints` before); list views and
  window actions are created by `mobile.push.device._load_version_specific_views` (`<tree>`/`tree` on 17,
  `<list>`/`list` on 18+); the retry cron gets `numbercall=-1` on 17 only (field removed in 18).
- Badge = `res.partner._get_needaction_count()` (Inbox count).

### App-facing routes (`auth="user"`, JSON-RPC)

`/mobile_push/info`, `/mobile_push/register`, `/mobile_push/unregister`, `/mobile_push/preferences`,
`/mobile_push/test` — see `docs/DESIGN.md` §6.1 in the Odoo Go repository.

## Tests

`odoo-addons/scripts/run-tests.sh 16|17|18|19|20|201` installs the module (and auth_oauth) on a throw-away database and
runs its tests (sign-in handoff: happy path through the real login form and through an OAuth provider callback, wrong
verifier, reused/expired code, another handoff's code, other browser, unauthenticated finish, rate limits, session
independence on logout, password change; push routes, registration idempotency and token moves, each trigger's payload with the relay mocked, author exclusion,
preferences, hide content, invalid tokens, retry queue, post-commit flush, settings and menus, the Odoo partner reference setting and its `partner_ref` in `/mobile_push/info`).
`relay/scripts/e2e-local.sh 18` runs Odoo + relay + fake APNs/FCM end to end.

## Publishing on apps.odoo.com (one source tree → three branches)

apps.odoo.com scans one branch per Odoo series. Produce them from this tree with
`odoo-addons/scripts/make-release-branches.sh` (see the script header): for each of 16.0, 17.0, 18.0, 19.0 and 20.0 it creates a
commit on a branch of that name in a separate publishing repository containing only `mobile_push_connector/`, with
`version` rewritten to `<series>.1.0.0`. The code is identical; only the manifest version differs. Before publishing,
replace the placeholder `website`, `support`, `icon.png` and `banner.png`.
