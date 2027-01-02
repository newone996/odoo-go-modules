# Odoo Go AI (`odoo_go_ai`)

Ask questions about your Odoo in plain language from the **Odoo Go** mobile app (iOS and Android):
*"How much have we invoiced this month?"*, *"Which quotes over £10k are still open?"*, *"Who has the most overdue
activities?"* — answered from your live database, with the figures' provenance and a tap-through to the records.

Odoo Go is made by Neos Technologies Ltd and is not affiliated with or endorsed by Odoo S.A. or OpenAI.

- Works on **Odoo 16.0, 17.0, 18.0, 19.0 and 20.0** (tests also pass on saas-20.1), Community and Enterprise, from one
  source tree. Depends only on `base_setup`. Licence: LGPL-3. Free. No extra Python packages (uses `requests`, which ships with Odoo).
- odoo.sh, self-hosted and partner-hosted Odoo. Odoo Online cannot install third-party modules.
- Uses **your company's own OpenAI API key**. Neos never sees your questions, your data or your key, and charges
  nothing for AI use.

## How it works, and why it is safe

1. Someone types a question in the Odoo Go search bar. The app sends it to **your Odoo** (`/odoo_go/ai/ask`), over
   the session they are already signed in with.
2. Odoo sends the question to OpenAI with a description of a few **read-only lookup tools** (find a model, list its
   fields, search, count, aggregate/sum, read one record, today's date).
3. OpenAI's model decides which lookups to make; **Odoo runs each one as the person who asked**, with the companies
   they have selected in the app. Access rights, record rules, multi-company rules and field-level groups apply
   exactly as in the web client: the AI can never see anything that person cannot see in Odoo.
4. The model writes the answer; Odoo checks the records and lists it refers to (the person must be able to read
   them) and returns the answer, key figures, record links and "how I worked this out" steps to the app.

It **cannot change anything**: there is no create, write, delete, send or button tool. On top of the user's own
rights, some data is never exposed to the AI at all: system parameters, API keys, 2FA devices, outgoing mail
server and other technical (`ir.*`) settings, binary file contents, e-mail bodies of outgoing mail, and any field
whose name looks like a password, token, secret or key. Every filter the model sends is validated (only plain
`[field, operator, value]` terms and `&`/`|`/`!`, known fields the user can read, JSON values) before it reaches the
database.

## Install

### odoo.sh
1. Add the module to your odoo.sh Git repository, either
   - as a submodule: `git submodule add -b 18.0 <repository URL> odoo-go` (use your Odoo version's branch), or
   - by copying the `odoo_go_ai` folder into the repository root (or any addons folder of the branch).
2. Push the branch (try it on a staging branch first). odoo.sh allows outgoing HTTPS to `api.openai.com`.
3. **Apps** › *Update Apps List* › search "Odoo Go AI" › **Activate**.

On odoo.sh staging/development branches the database is a copy of production. Odoo neutralizes those copies, and this
module's `data/neutralize.sql` then deletes the OpenAI key, so questions asked on a copy are never billed to your
account. Add a key in the copy's settings if you want to try Ask AI there.

### Self-hosted
Copy `odoo_go_ai` into a directory of your `addons_path`, restart Odoo, then **Apps** › *Update Apps List* ›
**Activate**. The Odoo server needs outgoing HTTPS to `api.openai.com`. If you run Odoo with
`limit_time_real` below 90 seconds, raise it (a question can take up to 60 seconds).

## Set up (administrator)

1. Create an API key at [platform.openai.com](https://platform.openai.com/api-keys) for your company's OpenAI account
   (a project key with a monthly budget limit is a good idea). Usage is billed by OpenAI to that account.
2. **Settings › Odoo Go AI**:
   - **Enable Ask AI** (on by default once a key is set).
   - **API key** — stored in System Parameters (`odoo_go_ai.api_key`), visible only to Settings administrators,
     never returned to the app or any other route.
   - **Model** — default `gpt-6.3-astra`, OpenAI's recommended general model when this version was built
     (December 2026). Any model that supports the Responses API with function calling works; a smaller model (for
     example `gpt-6.2-sol`) is cheaper and faster but less careful with complex questions.
   - **Reasoning effort** — default *Low* (good balance of speed, cost and accuracy for business questions).
   - **Test the connection** — asks a tiny question with your key.
   - **Who may use Ask AI** — any of these groups (default: *Internal User*). Leave it empty to allow nobody.
   - **Keep a usage log** (default on) and **Store questions in the usage log** (default **off**).
3. People sign in to Odoo Go; the search bar offers "Ask AI" for questions.

## What is sent to OpenAI

For each question, Odoo sends OpenAI (under your API key, with `store: false`):
- a system message with: Odoo version, installed apps, the person's name, language, time zone, today's date, their
  selected companies and currencies, and the record they have open in the app (model, id, name) if any;
- the question and up to 10 previous turns of the same conversation (held by the app, not stored in Odoo);
- the results of the lookups the model asks for — record names, field values, totals — limited to what that person
  can see, and capped in size.

OpenAI's API data policy applies (API data is not used for training by default; see OpenAI's terms). `store: false`
asks OpenAI not to keep the response for later retrieval.

## Limits per question

| Limit | Default | System parameter |
|---|---|---|
| Lookups (tool calls) | 12 | `odoo_go_ai.max_tool_calls` |
| Wall time | 60 s | `odoo_go_ai.timeout` |
| Tokens (input + output, all rounds) | 400 000 | `odoo_go_ai.max_total_tokens` |
| Output tokens per round | 16 000 | — |
| Rows per search | 200 | — |
| Groups per aggregate | 200 | — |

When a limit is hit, the model is asked to answer with what it has and the answer is marked *limited* (the app shows
that the answer may be incomplete).

## Costs

All AI usage is billed by OpenAI to **your** OpenAI account at its current prices; typical questions use one to five
lookups and a few thousand to a few tens of thousands of tokens. The usage log (**Settings › Technical › Odoo Go AI ›
Usage Log**, developer mode, or the link in Settings) shows tokens per person per month. Set a budget limit on the
OpenAI project to cap spending.

## Privacy

- The usage log keeps who asked, when, the AI model, tokens, duration, number of lookups and the outcome. It keeps the
  **question text only if "Store questions" is on** (off by default). Answers and data are never stored in Odoo.
- Only Settings administrators can read the usage log and the key.
- The phone stores recent questions locally (on the device only).
- Neos Technologies receives nothing: the app talks only to your Odoo, and your Odoo talks only to OpenAI.

## For developers

### App-facing routes (`auth="user"`, JSON-RPC; `type="jsonrpc"` on 19)
- `POST /odoo_go/ai/info` `{}` → `{"enabled", "configured", "model", "can_use", "notice"}`.
- `POST /odoo_go/ai/ask` `{question, conversation:[{role,content}], context:{allowed_company_ids, lang, tz,
  active_model?, active_id?}}` → `{"answer", "facts", "records", "open", "steps", "usage", "limited", "error"?}`;
  errors `not_configured`, `forbidden`, `upstream` (with a human message in `answer`), `invalid_request`.
Full contract: `docs/DESIGN.md` §9.2 in the Odoo Go repository.

### Tools (all as the asking user, `models/ai_tools.py`)
`today`, `list_models(query)`, `get_fields(model, query)`, `search_records(model, domain, fields, order, limit≤200)`,
`count_records(model, domain)`, `aggregate(model, domain, groupby, measures, order, limit)` (`_read_group`, with
`:day/:week/:month/:quarter/:year`), `get_record(model, id, fields)`, and `final_answer(answer, facts, records, open)`.
Each runs in a savepoint that is always rolled back.

### Version differences handled (checked in the 16.0, 17.0, 18.0, 19.0, 20.0 and saas-20.1 sources)

- Odoo 16: `_read_group` is still the old `read_group` (dicts, `"alias:func(field)"`, date labels), so
  `compat.read_group` gives the 17+ tuples there (ordering by `__count` through a `count(id)` alias; grouping by
  `id` is refused because 16 writes an ambiguous `ORDER BY "id"`); 16's private-address record rules on
  `res.partner` are not reported as access notes; views use `attrs` (the 16.0 branch gets `series-16.0/` on top).
- 20: no `ir.model.access`/`ir.rule` (one `ir.access` model) → access written by `odoo_go.ai.log._setup_access`
  (`compat.py`), access notes read `ir.access` permissions; `ir.config_parameter` typed getters/setters
  (`compat.get_param/set_param`); saas versions report `version_info[0] = "saas~20"` (`compat.MAJOR`).
- `_read_group(domain, groupby, aggregates, having, offset, limit, order)` has the same signature on 17, 18 and 19
  (the public `read_group`/`web_read_group` differ, so they are not used).
- Model read access: `check_access_rights('read', raise_exception=False)` on 17, `browse().has_access('read')` on 18/19.
- Readable fields: `fields_get()` filters by field `groups` on all three (17 `user_has_groups`, 18/19
  `_has_field_access`); the tools only accept fields it returns.
- Group membership: `groups_id` (17/18) vs `all_group_ids` (19).
- JSON routes `type="json"` (17/18) vs `"jsonrpc"` (19); list view `<tree>` (17) vs `<list>` (18/19), created in Python.
- Aggregator attribute: `group_operator` (17) vs `aggregator` (18/19).

### OpenAI
Responses API (`POST /v1/responses`) with function calling, stateless (`store: false`; reasoning items returned with
`include: ["reasoning.encrypted_content"]` and passed back on each round, as OpenAI's reasoning guide requires).
If a model rejects an optional parameter (`reasoning`, `include`, `parallel_tool_calls`) with HTTP 400, the request is
retried once without it. The HTTP call is `odoo_go_ai_service._openai_post`, replaced by a scripted fake in tests.

### Tests
`odoo-addons/scripts/run-ai-tests.sh 16|17|18|19|20|201` (throwaway database with `account` and demo data): route contract,
auth, not configured, forbidden group, each tool, domain validation against junk and injection, denylist, record
rules / multi-company / field groups / ACL (also through `list_models`, `get_fields`, `aggregate` and relational
paths), limits and the `limited` flag, upstream errors, usage log without question text by default, and a scripted
end to end "How much have we invoiced this month?" whose answer is checked against an independent computation.

Answer quality (real model, manual, costs money on your key; throwaway databases only):
`scripts/make_eval_data.py` (odoo-bin shell) creates generic invoices, credit notes, quotes, purchases, activities,
timesheets, reordering rules and two extra users (`sales`, `ukuser`) relative to today; `scripts/eval_questions.py`
asks 19 realistic questions through the real route as admin / sales-only / single-company users;
`scripts/eval_truth.py` (odoo-bin shell) computes the correct figures independently; `scripts/eval_cost.py`
summarises tokens, cost and latency.

`odoo-addons/odoo_go_ai/scripts/ask.py` asks real questions against a running local test database with a real key
(`OPENAI_API_KEY`), for manual checks.

### Publishing
`odoo-addons/scripts/make-release-branches.sh` produces the 16.0/17.0/18.0/19.0/20.0 branches for apps.odoo.com (both Odoo Go
modules by default; `MODULES=odoo_go_ai` for this one only). Replace the placeholder `icon.png`/`banner.png` first.
