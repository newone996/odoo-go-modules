# Part of Odoo Go AI. See LICENSE file for full copyright and licensing details.
"""Ask AI: question → OpenAI Responses API with function calling → read-only tools as the user → answer.

docs/DESIGN.md §9. The HTTP layer is the module-level function ``_openai_post`` so tests replace it with a scripted
fake (no network in tests).
"""
import hashlib
import json
import logging
import re
import time

import pytz
import requests

from odoo import _, api, models
from odoo.release import version as odoo_version

from .ai_tools import FINAL_ANSWER_TOOL, TOOL_DEFINITIONS, AiTools, ToolError, user_group_ids
from .prompt import PROMPT_TEMPLATE
from ..compat import get_param

_logger = logging.getLogger(__name__)

API_VERSION = "1.0"
P = "odoo_go_ai."
PARAM_ENABLED = P + "enabled"
PARAM_API_KEY = P + "api_key"
PARAM_MODEL = P + "model"
PARAM_EFFORT = P + "reasoning_effort"
PARAM_GROUPS = P + "group_ids"
PARAM_LOG = P + "log_usage"
PARAM_STORE_QUESTIONS = P + "store_questions"
PARAM_API_BASE = P + "api_base"
PARAM_MAX_TOOLS = P + "max_tool_calls"
PARAM_TIMEOUT = P + "timeout"
PARAM_MAX_TOKENS = P + "max_total_tokens"

# Looked up in OpenAI's docs on 18 Dec 2026 (developers.openai.com/api/docs/models): "If you're not sure where to
# start, use GPT-6.3 Astra, our flagship model". All current models are reasoning models (reasoning.effort).
DEFAULT_MODEL = "gpt-6.3-astra"
DEFAULT_EFFORT = "low"
DEFAULT_API_BASE = "https://api.openai.com/v1"
DEFAULT_MAX_TOOLS = 12
DEFAULT_TIMEOUT = 60
DEFAULT_MAX_TOTAL_TOKENS = 400000
MAX_OUTPUT_TOKENS = 16000
FINAL_RESERVE_SECONDS = 8

MAX_QUESTION = 2000
MAX_TURNS = 10
MAX_TURN_CHARS = 4000
MAX_FACTS = 8
MAX_RECORDS = 20
MAX_OPEN = 5


def _openai_post(url, payload, headers, timeout):
    """POST JSON to OpenAI. Returns (status_code, body_dict). Raises requests exceptions on network errors.
    Tests patch this function."""
    response = requests.post(url, json=payload, headers=headers, timeout=timeout)
    try:
        body = response.json()
    except ValueError:
        body = {"error": {"message": response.text[:300]}}
    return response.status_code, body


class UpstreamError(Exception):
    pass


class OdooGoAiService(models.AbstractModel):
    _name = "odoo_go.ai.service"
    _description = "Odoo Go AI service"

    # ------------------------------------------------------------------ configuration

    @api.model
    def _get_config(self):
        icp = self.env["ir.config_parameter"].sudo()

        def as_int(key, default):
            try:
                return int(get_param(icp, key) or default)
            except ValueError:
                return default

        return {
            "enabled": get_param(icp, PARAM_ENABLED, "True") not in ("False", "0", ""),
            "api_key": (get_param(icp, PARAM_API_KEY) or "").strip(),
            "model": (get_param(icp, PARAM_MODEL) or DEFAULT_MODEL).strip(),
            "effort": (get_param(icp, PARAM_EFFORT, DEFAULT_EFFORT) or "").strip(),
            "api_base": (get_param(icp, PARAM_API_BASE) or DEFAULT_API_BASE).strip().rstrip("/"),
            "log_usage": get_param(icp, PARAM_LOG, "True") not in ("False", "0", ""),
            "store_questions": get_param(icp, PARAM_STORE_QUESTIONS, "False") not in ("False", "0", ""),
            "max_tools": max(1, min(as_int(PARAM_MAX_TOOLS, DEFAULT_MAX_TOOLS), 30)),
            "timeout": max(10, min(as_int(PARAM_TIMEOUT, DEFAULT_TIMEOUT), 300)),
            "max_total_tokens": max(10000, as_int(PARAM_MAX_TOKENS, DEFAULT_MAX_TOTAL_TOKENS)),
        }

    @api.model
    def _get_allowed_groups(self):
        raw = get_param(self.env["ir.config_parameter"].sudo(), PARAM_GROUPS)
        if raw is None or raw is False:
            return self.env.ref("base.group_user")
        ids = [int(x) for x in re.findall(r"\d+", raw)]
        return self.env["res.groups"].sudo().browse(ids).exists()

    @api.model
    def _can_use(self, user):
        if not user or user._is_public():
            return False
        return bool(set(self._get_allowed_groups().ids) & user_group_ids(user))

    @api.model
    def _info(self, user):
        conf = self._get_config()
        configured = conf["enabled"] and bool(conf["api_key"])
        can_use = self._can_use(user)
        if not conf["enabled"]:
            notice = _("Ask AI is switched off. An Odoo administrator can switch it on in Settings › Odoo Go AI.")
        elif not conf["api_key"]:
            notice = _("Ask your Odoo administrator to add an OpenAI API key in Settings › Odoo Go AI.")
        elif not can_use:
            notice = _("Your Odoo administrator has not given you access to Ask AI.")
        else:
            notice = _("Answers come from OpenAI (%(model)s) using only data you can see in Odoo. Your question and "
                       "the data needed to answer it are sent to OpenAI under your company's account. Check "
                       "important figures.", model=conf["model"])
        return {"enabled": conf["enabled"], "configured": configured, "model": conf["model"],
                "can_use": can_use, "notice": notice}

    # ------------------------------------------------------------------ public entry point

    @api.model
    def _empty_result(self, error=None, message=None):
        result = {"answer": message or "", "facts": [], "records": [], "open": [], "steps": [],
                  "usage": {"input_tokens": 0, "output_tokens": 0, "cached_input_tokens": 0}, "limited": False}
        if error:
            result["error"] = error
        return result

    @api.model
    def _ask(self, question, conversation=None, context=None):
        """Answer ``question`` for the user of ``self.env`` (must not be superuser). See DESIGN.md §9.2."""
        user = self.env.user
        conf = self._get_config()
        if not conf["enabled"] or not conf["api_key"]:
            return self._empty_result("not_configured", _(
                "Ask AI is not set up. Ask your Odoo administrator to install Odoo Go AI and add an OpenAI key."))
        if not self._can_use(user):
            return self._empty_result("forbidden", _("You are not allowed to use Ask AI."))
        if not isinstance(question, str) or not question.strip():
            return self._empty_result("invalid_request", _("Please type a question."))
        question = question.strip()[:MAX_QUESTION]
        env = self._user_env(context if isinstance(context, dict) else {})
        started = time.monotonic()
        run = _Run(env, conf, started)
        status = "ok"
        error_text = False
        try:
            result = run.execute(question, self._clean_conversation(conversation), context or {})
            if result.get("error"):
                status = result["error"]
                error_text = result.get("answer", "")[:200]
            elif result["limited"]:
                status = "limited"
        except Exception:  # noqa: BLE001 - never leak a traceback to the phone
            _logger.exception("Odoo Go AI: unexpected failure")
            result = self._empty_result("upstream", _("Something went wrong while answering. Please try again."))
            result["steps"] = run.steps
            status, error_text = "error", "internal error"
        if conf["log_usage"]:
            self._log(user, env.company, conf, question, result, time.monotonic() - started, run, status,
                      error_text)
        return result

    @api.model
    def _user_env(self, context):
        """The asking user's environment with validated companies, language and timezone."""
        env = self.env
        user = env.user
        ctx = {}
        cids = context.get("allowed_company_ids")
        if isinstance(cids, list):
            allowed = [c for c in cids if isinstance(c, int) and c in user.company_ids.ids]
            if allowed:
                ctx["allowed_company_ids"] = allowed
        if "allowed_company_ids" not in ctx:
            ctx["allowed_company_ids"] = env.context.get("allowed_company_ids") or [user.company_id.id]
        lang = context.get("lang")
        if isinstance(lang, str) and lang in [code for code, _n in env["res.lang"].get_installed()]:
            ctx["lang"] = lang
        tz = context.get("tz")
        if isinstance(tz, str) and tz in pytz.all_timezones_set:
            ctx["tz"] = tz
        return env(context=dict(env.context, **ctx), su=False)

    @api.model
    def _clean_conversation(self, conversation):
        turns = []
        if isinstance(conversation, list):
            for turn in conversation[-MAX_TURNS:]:
                if (isinstance(turn, dict) and turn.get("role") in ("user", "assistant")
                        and isinstance(turn.get("content"), str) and turn["content"].strip()):
                    turns.append({"role": turn["role"], "content": turn["content"][:MAX_TURN_CHARS]})
        return turns

    @api.model
    def _log(self, user, company, conf, question, result, duration, run, status, error_text):
        try:
            with self.env.cr.savepoint():
                self.env["odoo_go.ai.log"].sudo().create({
                    "user_id": user.id,
                    "company_id": company.id,
                    "model_name": conf["model"],
                    "input_tokens": result["usage"]["input_tokens"],
                    "output_tokens": result["usage"]["output_tokens"],
                    "duration": round(duration, 2),
                    "tool_count": run.tool_count,
                    "status": status,
                    "limited": bool(result.get("limited")),
                    "error": error_text or False,
                    "question": question if conf["store_questions"] else False,
                })
        except Exception:  # noqa: BLE001 - logging must never break an answer
            _logger.warning("Odoo Go AI: could not write the usage log", exc_info=True)

    # ------------------------------------------------------------------ system prompt

    @api.model
    def _system_prompt(self, env, tools, conf, context):
        info = tools.today()
        apps = env["ir.module.module"].sudo().search(
            [("state", "=", "installed"), ("application", "=", True)]).mapped("shortdesc")
        companies = ", ".join(f"{c['name']} (id {c['id']}, {c['currency']})" for c in info["allowed_companies"])
        active = ""
        model = context.get("active_model")
        rid = context.get("active_id")
        if isinstance(model, str) and isinstance(rid, int) and tools.model_allowed(model):
            try:
                record = env[model].browse(rid).exists()
                if record:
                    name = record.read(["display_name"])[0]["display_name"]  # applies record rules
                    active = (f"- The user is looking at {model} record id {rid} "
                              f"(\"{name}\"); \"this\" probably refers to it.\n")
            except Exception:  # noqa: BLE001
                active = ""
        lang_code = env.context.get("lang") or env.user.lang or "en_US"
        lang = env["res.lang"]._lang_get(lang_code) if hasattr(env["res.lang"], "_lang_get") else None
        lang_name = f"{lang.name} ({lang_code})" if lang else lang_code
        return PROMPT_TEMPLATE.format(
            odoo_version=odoo_version, apps=", ".join(sorted(apps)) or "none",
            user_name=env.user.name, lang=lang_name, tz=info["timezone"],
            today=info["today"], weekday=info["weekday"], now=info["now_local"],
            company=info["current_company"]["name"], currency=info["current_company"]["currency"],
            companies=companies, active=active, max_tools=conf["max_tools"],
            date_ranges=_ranges(info["periods_for_date_fields"]),
            utc_ranges=_ranges(info["utc_bounds_for_datetime_fields"]),
        )


def _ranges(periods):
    return "; ".join(f"{name} {bounds[0]} .. {bounds[1]}" for name, bounds in periods.items()
                     if not name.startswith("_"))


class _Run:
    """State of one question: conversation items, steps, usage, limits."""

    def __init__(self, env, conf, started):
        self.env = env
        self.conf = conf
        self.started = started
        self.deadline = started + conf["timeout"]
        self.tools = AiTools(env)
        self.steps = []
        self.tool_count = 0
        # cached_input_tokens is part of input_tokens (OpenAI bills it at a lower rate)
        self.usage = {"input_tokens": 0, "output_tokens": 0, "cached_input_tokens": 0}
        self.limited = False
        self.drop_params = set()
        dbuuid = get_param(env["ir.config_parameter"].sudo(), "database.uuid") or env.cr.dbname
        self.cache_key = "odoo-go-ai-" + hashlib.sha256(dbuuid.encode()).hexdigest()[:16]

    # ---------------------------------------------------------------- OpenAI

    def remaining(self):
        return self.deadline - time.monotonic()

    def call_openai(self, instructions, items, final_only=False):
        conf = self.conf
        payload = {
            "model": conf["model"],
            "instructions": instructions,
            "input": items,
            "tools": [FINAL_ANSWER_TOOL] if final_only else TOOL_DEFINITIONS + [FINAL_ANSWER_TOOL],
            "tool_choice": "required" if final_only else "auto",
            "parallel_tool_calls": True,
            "store": False,  # nothing kept at OpenAI beyond their abuse-monitoring retention
            "include": ["reasoning.encrypted_content"],  # stateless reasoning across tool turns
            "max_output_tokens": MAX_OUTPUT_TOKENS,
            # same key for every question of this database: OpenAI routes them to the same prompt cache, so the
            # long identical prefix (tools + static instructions + earlier rounds) is billed as cached input
            "prompt_cache_key": self.cache_key,
        }
        if conf["effort"]:
            payload["reasoning"] = {"effort": conf["effort"]}
        for key in self.drop_params:
            payload.pop(key, None)
        headers = {"Authorization": f"Bearer {conf['api_key']}", "Content-Type": "application/json"}
        url = conf["api_base"] + "/responses"
        for attempt in range(2):
            timeout = max(3.0, self.remaining())
            try:
                status, body = _openai_post(url, payload, headers, timeout)
            except requests.Timeout:
                raise UpstreamError(_("OpenAI did not answer in time. Please try again.")) from None
            except requests.RequestException as e:
                _logger.warning("Odoo Go AI: cannot reach OpenAI: %s", type(e).__name__)
                raise UpstreamError(_("Odoo could not reach OpenAI. Check the server's internet access.")) from None
            if status == 400 and attempt == 0:
                # an optional parameter this model does not accept: drop it and retry once
                param = ((body or {}).get("error") or {}).get("param") or ""
                dropped = next((k for k in ("reasoning", "include", "parallel_tool_calls", "prompt_cache_key")
                                if k in payload and param.startswith(k)), None)
                if dropped:
                    _logger.info("Odoo Go AI: model %s rejected %r; retrying without it", conf["model"], dropped)
                    self.drop_params.add(dropped)
                    payload.pop(dropped)
                    continue
            break
        if status != 200:
            raise UpstreamError(self.upstream_message(status, body))
        usage = body.get("usage") or {}
        self.usage["input_tokens"] += int(usage.get("input_tokens") or 0)
        self.usage["output_tokens"] += int(usage.get("output_tokens") or 0)
        cached = (usage.get("input_tokens_details") or {}).get("cached_tokens")
        self.usage["cached_input_tokens"] += int(cached or 0)
        return body

    def upstream_message(self, status, body):
        err = (body or {}).get("error") or {}
        code = err.get("code") or err.get("type") or ""
        _logger.warning("Odoo Go AI: OpenAI returned HTTP %s (%s)", status, code)
        if status == 401:
            return _("OpenAI rejected the API key. Ask your Odoo administrator to check it in Settings › Odoo Go AI.")
        if status == 403:
            return _("OpenAI refused the request for this API key or region (HTTP 403).")
        if status == 404 or code == "model_not_found":
            return _("OpenAI does not offer the model '%s' to this API key. Ask your administrator to pick another "
                     "model in Settings › Odoo Go AI.", self.conf["model"])
        if status == 429:
            if code == "insufficient_quota":
                return _("Your company's OpenAI account has run out of credit or hit its spending limit.")
            return _("OpenAI is rate-limiting your company's account. Please try again in a minute.")
        if status >= 500:
            return _("OpenAI is having problems (HTTP %s). Please try again later.", status)
        message = str(err.get("message") or "")[:200]
        return _("OpenAI could not process the request (HTTP %(status)s): %(message)s", status=status,
                 message=message)

    # ---------------------------------------------------------------- loop

    def execute(self, question, conversation, context):
        Service = self.env["odoo_go.ai.service"]
        instructions = Service._system_prompt(self.env, self.tools, self.conf, context)
        items = [{"role": t["role"], "content": t["content"]} for t in conversation]
        items.append({"role": "user", "content": question})
        final = None
        text_answer = ""
        try:
            while True:
                if self.steps and self.remaining() < FINAL_RESERVE_SECONDS / 2:
                    self.limited = True
                    break
                final_only = self.limited
                if final_only:
                    items.append({"role": "user", "content": (
                        "A limit was reached (tool calls, time or size). Do not call any more data tools. Call "
                        "final_answer now with what you know, and say clearly that the answer may be incomplete.")})
                body = self.call_openai(instructions, items, final_only=final_only)
                output = body.get("output") or []
                calls = [o for o in output if o.get("type") == "function_call"]
                texts = [c.get("text", "") for o in output if o.get("type") == "message"
                         for c in (o.get("content") or []) if c.get("type") == "output_text"]
                if texts:
                    text_answer = "\n\n".join(t for t in texts if t)
                final = next((c for c in calls if c.get("name") == "final_answer"), None)
                if final is not None or not calls:
                    if body.get("status") == "incomplete" and final is None and not text_answer:
                        self.limited = True
                    break
                if final_only:
                    break  # model ignored the instruction; stop here
                items.extend(output)  # keep reasoning items and calls in order (stateless mode)
                for call in calls:
                    items.append({"type": "function_call_output", "call_id": call.get("call_id"),
                                  "output": self.run_tool(call)})
                if (self.tool_count >= self.conf["max_tools"]
                        or self.usage["input_tokens"] + self.usage["output_tokens"] >= self.conf["max_total_tokens"]
                        or self.remaining() < FINAL_RESERVE_SECONDS * 2):
                    self.limited = True
                    if self.remaining() < FINAL_RESERVE_SECONDS:
                        break
        except UpstreamError as e:
            result = self.env["odoo_go.ai.service"]._empty_result("upstream", str(e))
            result.update(steps=self.steps, usage=self.usage, limited=self.limited)
            return result
        return self.build_result(final, text_answer)

    def run_tool(self, call):
        name = call.get("name")
        if self.tool_count >= self.conf["max_tools"]:
            self.limited = True
            return json.dumps({"error": "Tool-call limit reached; answer with what you have."})
        self.tool_count += 1
        try:
            arguments = json.loads(call.get("arguments") or "{}")
        except ValueError:
            arguments = None
        if not isinstance(arguments, dict):
            result, step = {"error": "Arguments must be a JSON object"}, {
                "tool": name, "model": None, "domain": None, "summary": "Invalid arguments"}
        else:
            result, step = self.tools.call(name, arguments)
        self.steps.append(step)
        return json.dumps(result, default=str, ensure_ascii=False)

    # ---------------------------------------------------------------- result

    def build_result(self, final, text_answer):
        args = {}
        if final is not None:
            try:
                args = json.loads(final.get("arguments") or "{}")
            except ValueError:
                args = {}
            if not isinstance(args, dict):
                args = {}
        answer = args.get("answer") if isinstance(args.get("answer"), str) else ""
        answer = answer.strip() or (text_answer or "").strip()
        if not answer:
            answer = _("I could not finish working this out within the limits. Try a narrower question.")
            self.limited = True
        return {
            "answer": answer,
            "facts": self.clean_facts(args.get("facts")),
            "records": self.clean_records(args.get("records")),
            "open": self.clean_open(args.get("open")),
            "steps": self.steps,
            "usage": dict(self.usage),
            "limited": self.limited,
        }

    def clean_domain(self, model, domain):
        try:
            return self.tools.validate_domain(model, domain)
        except (ToolError, Exception):  # noqa: BLE001
            return None

    def clean_facts(self, facts):
        out = []
        for fact in facts if isinstance(facts, list) else []:
            if not isinstance(fact, dict) or not isinstance(fact.get("label"), str):
                continue
            value = fact.get("value")
            if not isinstance(value, (str, int, float)) or isinstance(value, bool):
                continue
            # a fact must be traceable: a model the user can read and a valid domain, else it is dropped
            model = fact.get("model")
            if not isinstance(model, str) or not self.tools.model_allowed(model):
                continue
            domain = self.clean_domain(model, fact.get("domain"))
            if domain is None:
                continue
            item = {"label": fact["label"][:120], "value": str(value)[:120], "model": model, "domain": domain}
            if isinstance(fact.get("measure"), str):
                item["measure"] = fact["measure"][:80]
            out.append(item)
            if len(out) >= MAX_FACTS:
                break
        return out

    def clean_records(self, records):
        """Only records that exist and the user can read; names come from Odoo, not from the model."""
        out, seen = [], set()
        for rec in records if isinstance(records, list) else []:
            if not isinstance(rec, dict):
                continue
            model, rid = rec.get("model"), rec.get("id")
            if not isinstance(model, str) or not isinstance(rid, int) or isinstance(rid, bool):
                continue
            if (model, rid) in seen or not self.tools.model_allowed(model):
                continue
            try:
                record = self.env[model].browse(rid).exists()
                if not record:
                    continue
                name = record.read(["display_name"])[0]["display_name"]
            except Exception:  # noqa: BLE001 - access error: the user cannot see it, skip
                continue
            seen.add((model, rid))
            out.append({"model": model, "id": rid, "name": name or f"{model} #{rid}"})
            if len(out) >= MAX_RECORDS:
                break
        return out

    def clean_open(self, items):
        out = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("label"), str):
                continue
            model = item.get("model")
            if not isinstance(model, str) or not self.tools.model_allowed(model):
                continue
            domain = self.clean_domain(model, item.get("domain"))
            if domain is None:
                continue
            entry = {"label": item["label"][:120], "model": model, "domain": domain}
            ctx = item.get("context")
            if isinstance(ctx, dict):
                clean_ctx = {k: v for k, v in list(ctx.items())[:10]
                             if isinstance(k, str) and re.match(r"^[a-z_]{1,40}$", k)
                             and (v is None or isinstance(v, (str, int, float, bool)))}
                if clean_ctx:
                    entry["context"] = clean_ctx
            out.append(entry)
            if len(out) >= MAX_OPEN:
                break
        return out
