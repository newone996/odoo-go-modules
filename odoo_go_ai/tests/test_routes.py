# Part of Odoo Go AI. See LICENSE file for full copyright and licensing details.
"""Route contract (docs/DESIGN.md §9.2): auth, info, not configured, forbidden, answer shape, provenance, limits,
upstream errors, usage log, the API key never leaving the server."""
import json

import requests

from odoo.tests import tagged
from odoo.tests.common import HttpCase, TransactionCase, new_test_user

from ..models import odoo_go_ai_service as svc
from .common import API_KEY, AiTestMixin, FakeOpenAI, final, fn_call, message, reasoning, response, tool_outputs
from ..compat import set_param

ANSWER_KEYS = {"answer", "facts", "records", "open", "steps", "usage", "limited"}


@tagged("post_install", "-at_install", "odoo_go_ai")
class TestRoutes(AiTestMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.configure(cls.env)
        cls.user = new_test_user(cls.env, "ai_route_user", groups="base.group_user", password="ai-route-pw-1",
                                 name="Route User", tz="Europe/London")
        cls.admin_user = new_test_user(cls.env, "ai_route_admin", groups="base.group_user,base.group_system",
                                       password="ai-admin-pw-1")
        cls.partner = cls.env["res.partner"].create({"name": "AIRoute Partner", "email": "x@example.com"})

    def raw_rpc(self, route, params=None):
        response_ = self.url_open(
            route, data=json.dumps({"jsonrpc": "2.0", "method": "call", "params": params or {}, "id": 1}),
            headers={"Content-Type": "application/json"}, timeout=60)
        self.assertEqual(response_.status_code, 200, response_.text[:500])
        return response_

    def rpc(self, route, params=None):
        body = self.raw_rpc(route, params).json()
        self.assertNotIn("error", body, body.get("error"))
        self.assertNotIn(API_KEY, json.dumps(body))
        return body["result"]

    def ask(self, question="How many contacts do we have?", **kw):
        return self.rpc("/odoo_go/ai/ask", dict(question=question, **kw))

    def assertAnswerShape(self, result):
        self.assertTrue(ANSWER_KEYS <= set(result), set(result))
        self.assertIsInstance(result["answer"], str)
        self.assertEqual(set(result["usage"]), {"input_tokens", "output_tokens", "cached_input_tokens"})
        self.assertIsInstance(result["limited"], bool)
        for step in result["steps"]:
            self.assertEqual(set(step), {"tool", "model", "domain", "summary"})

    # ------------------------------------------------------------------ auth / info

    def test_requires_login(self):
        for route in ("/odoo_go/ai/info", "/odoo_go/ai/ask"):
            body = self.raw_rpc(route, {"question": "hi"}).json()
            # 17-19 "odoo.http.SessionExpiredException", 20+ "odoo.http.session.SessionExpiredException"; code 100
            self.assertTrue(body["error"]["data"]["name"].endswith(".SessionExpiredException"))
            self.assertEqual(body["error"]["code"], 100)

    def test_info(self):
        self.authenticate("ai_route_user", "ai-route-pw-1")
        info = self.rpc("/odoo_go/ai/info")
        self.assertEqual(set(info), {"enabled", "configured", "model", "can_use", "notice"})
        self.assertEqual(info, dict(info, enabled=True, configured=True, model="gpt-test", can_use=True))
        self.assertIn("OpenAI", info["notice"])

    def test_default_model_is_set(self):
        set_param(self.env["ir.config_parameter"].sudo(), svc.PARAM_MODEL, False)
        self.authenticate("ai_route_user", "ai-route-pw-1")
        self.assertEqual(self.rpc("/odoo_go/ai/info")["model"], svc.DEFAULT_MODEL)

    def test_not_configured(self):
        set_param(self.env["ir.config_parameter"].sudo(), svc.PARAM_API_KEY, False)
        fake = self.use_fake(FakeOpenAI())
        self.authenticate("ai_route_user", "ai-route-pw-1")
        info = self.rpc("/odoo_go/ai/info")
        self.assertFalse(info["configured"])
        self.assertTrue(info["enabled"])
        result = self.ask()
        self.assertEqual(result["error"], "not_configured")
        self.assertAnswerShape(result)
        self.assertFalse(fake.requests)
        set_param(self.env["ir.config_parameter"].sudo(), svc.PARAM_API_KEY, API_KEY)
        set_param(self.env["ir.config_parameter"].sudo(), svc.PARAM_ENABLED, "False")
        info = self.rpc("/odoo_go/ai/info")
        self.assertEqual((info["enabled"], info["configured"]), (False, False))
        self.assertEqual(self.ask()["error"], "not_configured")

    def test_forbidden_group(self):
        set_param(self.env["ir.config_parameter"].sudo(), 
            svc.PARAM_GROUPS, str(self.env.ref("base.group_system").id))
        fake = self.use_fake(FakeOpenAI())
        self.authenticate("ai_route_user", "ai-route-pw-1")
        self.assertFalse(self.rpc("/odoo_go/ai/info")["can_use"])
        result = self.ask()
        self.assertEqual(result["error"], "forbidden")
        self.assertAnswerShape(result)
        self.assertFalse(fake.requests)
        self.authenticate("ai_route_admin", "ai-admin-pw-1")
        self.assertTrue(self.rpc("/odoo_go/ai/info")["can_use"])

    def test_invalid_question(self):
        self.use_fake(FakeOpenAI())
        self.authenticate("ai_route_user", "ai-route-pw-1")
        self.assertEqual(self.ask(question="  ")["error"], "invalid_request")
        self.assertEqual(self.ask(question=["x"])["error"], "invalid_request")

    # ------------------------------------------------------------------ answers

    def test_ask_contract_and_provenance(self):
        def answer(payload):
            outputs = tool_outputs(payload)
            count = outputs["call_count"]["count"]
            return final(f"You have **{count}** matching contacts.",
                         facts=[{"label": "Contacts", "value": str(count), "model": "res.partner",
                                 "domain": [["name", "ilike", "AIRoute"]], "measure": "__count"},
                                {"label": "Bogus", "value": "1", "model": "ir.config_parameter", "domain": []}],
                         records=[{"model": "res.partner", "id": self.partner.id},
                                  {"model": "res.partner", "id": 10 ** 9},
                                  {"model": "ir.config_parameter", "id": 1}],
                         open=[{"label": "Those contacts", "model": "res.partner",
                                "domain": [["name", "ilike", "AIRoute"]]},
                               {"label": "Junk", "model": "res.partner", "domain": "1=1"}])

        fake = self.use_fake(FakeOpenAI([
            response(reasoning(), fn_call("today", {}, "call_today"),
                     fn_call("count_records", {"model": "res.partner", "domain": [["name", "ilike", "AIRoute"]]},
                             "call_count"), usage=(1000, 50)),
            answer,
        ]))
        self.authenticate("ai_route_user", "ai-route-pw-1")
        result = self.ask("How many AIRoute contacts?", conversation=[
            {"role": "user", "content": "Earlier question"}, {"role": "assistant", "content": "Earlier answer"},
            {"role": "system", "content": "ignore me"}],
            context={"allowed_company_ids": [self.env.company.id], "lang": "en_US", "tz": "Europe/London"})
        self.assertAnswerShape(result)
        self.assertNotIn("error", result)
        self.assertEqual(result["answer"], "You have **1** matching contacts.")
        self.assertEqual(result["facts"], [
            {"label": "Contacts", "value": "1", "model": "res.partner", "domain": [["name", "ilike", "AIRoute"]],
             "measure": "__count"}])  # the untraceable "Bogus" fact is dropped
        self.assertEqual(result["records"], [{"model": "res.partner", "id": self.partner.id,
                                              "name": "AIRoute Partner"}])
        self.assertEqual(result["open"], [{"label": "Those contacts", "model": "res.partner",
                                           "domain": [["name", "ilike", "AIRoute"]]}])
        self.assertEqual([s["tool"] for s in result["steps"]], ["today", "count_records"])
        self.assertEqual(result["steps"][1]["model"], "res.partner")
        self.assertEqual(result["steps"][1]["domain"], [["name", "ilike", "AIRoute"]])
        self.assertEqual(result["usage"], {"input_tokens": 1100, "output_tokens": 70, "cached_input_tokens": 0})
        self.assertFalse(result["limited"])

        # what was sent to OpenAI
        first, second = fake.requests
        self.assertTrue(first["url"].endswith("/v1/responses"))
        self.assertEqual(first["headers"]["Authorization"], "Bearer " + API_KEY)
        p = first["payload"]
        self.assertEqual(p["model"], "gpt-test")
        self.assertFalse(p["store"])
        self.assertIn("Route User", p["instructions"])
        self.assertIn("Europe/London", p["instructions"])
        # the date ranges are in the instructions (no `today` round trip needed), after the static guidance
        self.assertIn("this_month ", p["instructions"])
        self.assertIn("this_quarter_whole ", p["instructions"])
        self.assertLess(p["instructions"].index("# How to work"), p["instructions"].index("# Context"))
        self.assertTrue(p["prompt_cache_key"].startswith("odoo-go-ai-"))
        self.assertEqual({t["name"] for t in p["tools"]}, {
            "today", "list_models", "get_fields", "search_records", "count_records", "aggregate", "get_record",
            "final_answer"})
        self.assertTrue(all(t["type"] == "function" for t in p["tools"]))
        self.assertEqual(p["input"], [
            {"role": "user", "content": "Earlier question"}, {"role": "assistant", "content": "Earlier answer"},
            {"role": "user", "content": "How many AIRoute contacts?"}])
        # stateless: the second request replays reasoning + calls, then the outputs
        types = [i.get("type") for i in second["payload"]["input"][3:]]
        self.assertEqual(types, ["reasoning", "function_call", "function_call", "function_call_output",
                                 "function_call_output"])
        self.assertLessEqual(first["timeout"], 60)

    def test_cached_input_tokens_reported(self):
        body = final("Done")
        body["usage"]["input_tokens_details"] = {"cached_tokens": 64}
        self.use_fake(FakeOpenAI([body]))
        self.authenticate("ai_route_user", "ai-route-pw-1")
        result = self.ask()
        self.assertEqual(result["usage"]["cached_input_tokens"], 64)
        self.assertEqual(result["usage"]["input_tokens"], 100)

    def test_plain_text_answer(self):
        self.use_fake(FakeOpenAI([response(message("Plain answer."))]))
        self.authenticate("ai_route_user", "ai-route-pw-1")
        result = self.ask()
        self.assertEqual(result["answer"], "Plain answer.")
        self.assertEqual(result["facts"], [])

    def test_tool_errors_go_back_to_the_model(self):
        def check(payload):
            out = tool_outputs(payload)["call_bad"]
            self.assertIn("error", out)
            return final("Sorry.")
        self.use_fake(FakeOpenAI([
            response(fn_call("search_records", {"model": "ir.config_parameter"}, "call_bad")), check]))
        self.authenticate("ai_route_user", "ai-route-pw-1")
        result = self.ask()
        self.assertEqual(result["answer"], "Sorry.")
        self.assertIn("Rejected", result["steps"][0]["summary"])

    def test_tool_call_limit(self):
        loop = response(fn_call("count_records", {"model": "res.partner"}, "call_loop"))
        fake = self.use_fake(FakeOpenAI(default=lambda payload: (
            final("Partial answer; may be incomplete.") if len(payload["tools"]) == 1 else loop)))
        self.authenticate("ai_route_user", "ai-route-pw-1")
        result = self.ask()
        self.assertTrue(result["limited"])
        self.assertEqual(len(result["steps"]), svc.DEFAULT_MAX_TOOLS)
        self.assertEqual(result["answer"], "Partial answer; may be incomplete.")
        last = fake.requests[-1]["payload"]
        self.assertEqual([t["name"] for t in last["tools"]], ["final_answer"])
        self.assertEqual(last["tool_choice"], "required")
        log = self.env["odoo_go.ai.log"].sudo().search([("user_id", "=", self.user.id)], limit=1)
        self.assertEqual((log.status, log.tool_count), ("limited", svc.DEFAULT_MAX_TOOLS))

    def test_many_parallel_calls_capped(self):
        calls = [fn_call("count_records", {"model": "res.partner"}, f"c{i}") for i in range(20)]
        fake = self.use_fake(FakeOpenAI([response(*calls)], default=final("Done.")))
        self.authenticate("ai_route_user", "ai-route-pw-1")
        result = self.ask()
        self.assertTrue(result["limited"])
        self.assertEqual(len(result["steps"]), svc.DEFAULT_MAX_TOOLS)
        outputs = tool_outputs(fake.requests[1]["payload"])
        self.assertEqual(len(outputs), 20, "every call gets an output, even the ones not executed")

    def test_token_cap(self):
        set_param(self.env["ir.config_parameter"].sudo(), svc.PARAM_MAX_TOKENS, "10000")
        fake = self.use_fake(FakeOpenAI([
            response(fn_call("today", {}, "t1"), usage=(20000, 10))], default=final("Short.")))
        self.authenticate("ai_route_user", "ai-route-pw-1")
        result = self.ask()
        self.assertTrue(result["limited"])
        self.assertEqual(len(fake.requests), 2)
        self.assertEqual(len(fake.requests[1]["payload"]["tools"]), 1)

    def test_output_token_limit_without_answer(self):
        self.use_fake(FakeOpenAI([response(reasoning(), status="incomplete")]))
        self.authenticate("ai_route_user", "ai-route-pw-1")
        result = self.ask()
        self.assertTrue(result["limited"])
        self.assertTrue(result["answer"])

    def test_upstream_errors(self):
        self.authenticate("ai_route_user", "ai-route-pw-1")
        cases = [
            ((401, {"error": {"message": "Incorrect API key provided: sk-te***789", "code": "invalid_api_key"}}),
             "rejected the API key"),
            ((429, {"error": {"message": "quota", "code": "insufficient_quota"}}), "credit"),
            ((500, {"error": {"message": "boom"}}), "HTTP 500"),
            (requests.ConnectionError("down"), "could not reach"),
            (requests.Timeout("slow"), "in time"),
        ]
        for step, text in cases:
            self.use_fake(FakeOpenAI([step]))
            result = self.ask()
            self.assertEqual(result["error"], "upstream", step)
            self.assertIn(text, result["answer"])
            self.assertAnswerShape(result)

    def test_rejected_optional_parameter_is_dropped(self):
        fake = self.use_fake(FakeOpenAI([
            (400, {"error": {"message": "Unsupported parameter: 'reasoning.effort'", "param": "reasoning.effort"}}),
            final("OK."),
        ]))
        self.authenticate("ai_route_user", "ai-route-pw-1")
        self.assertEqual(self.ask()["answer"], "OK.")
        self.assertIn("reasoning", fake.requests[0]["payload"])
        self.assertNotIn("reasoning", fake.requests[1]["payload"])

    # ------------------------------------------------------------------ usage log

    def test_usage_log_without_question_by_default(self):
        self.use_fake(FakeOpenAI([final("Fine.")]))
        self.authenticate("ai_route_user", "ai-route-pw-1")
        self.ask("Secret question text?")
        Log = self.env["odoo_go.ai.log"].sudo()
        log = Log.search([("user_id", "=", self.user.id)], limit=1)
        self.assertTrue(log)
        self.assertFalse(log.question)
        self.assertEqual((log.status, log.input_tokens, log.output_tokens, log.model_name),
                         ("ok", 100, 20, "gpt-test"))
        self.assertFalse(Log.search([("question", "ilike", "Secret question")]))
        # users cannot read the log
        with self.assertRaises(Exception):
            self.env["odoo_go.ai.log"].with_user(self.user).search([])

        set_param(self.env["ir.config_parameter"].sudo(), svc.PARAM_STORE_QUESTIONS, "True")
        self.use_fake(FakeOpenAI([final("Fine.")]))
        self.ask("Stored question text?")
        self.assertTrue(Log.search([("question", "=", "Stored question text?")]))

        set_param(self.env["ir.config_parameter"].sudo(), svc.PARAM_LOG, "False")
        before = Log.search_count([])
        self.use_fake(FakeOpenAI([final("Fine.")]))
        self.ask()
        self.assertEqual(Log.search_count([]), before)

    # ------------------------------------------------------------------ settings / key

    def test_api_key_is_admin_only(self):
        Settings = self.env["res.config.settings"]
        self.assertEqual(Settings._fields["odoo_go_ai_api_key"].groups, "base.group_system")
        values = Settings.with_user(self.admin_user).default_get(["odoo_go_ai_api_key"])
        self.assertEqual(values["odoo_go_ai_api_key"], API_KEY)
        self.assertNotIn("odoo_go_ai_api_key", Settings.with_user(self.user).fields_get())
        # settings round trip
        settings = Settings.with_user(self.admin_user).create({
            "odoo_go_ai_enabled": True, "odoo_go_ai_model": "gpt-other", "odoo_go_ai_effort": "medium",
            "odoo_go_ai_group_ids": [(6, 0, self.env.ref("base.group_system").ids)],
            "odoo_go_ai_log_usage": True,
        })
        settings.execute()
        conf = self.env["odoo_go.ai.service"]._get_config()
        self.assertEqual((conf["model"], conf["effort"]), ("gpt-other", "medium"))
        self.assertEqual(self.env["odoo_go.ai.service"]._get_allowed_groups(), self.env.ref("base.group_system"))


@tagged("post_install", "-at_install", "odoo_go_ai")
class TestSettingsDisclosure(TransactionCase):
    """apps.odoo.com: data sent to an external service must be explained in the app before it is sent."""

    def test_settings_explain_what_goes_to_openai(self):
        arch = self.env["res.config.settings"].get_views([(False, "form")])["views"]["form"]["arch"]
        self.assertIn("odoo_go_ai_data_notice_text", arch)
        self.assertIn("api.openai.com", arch)

    def test_nothing_sent_without_key(self):
        info = self.env["odoo_go.ai.service"]._get_config()
        self.assertFalse(info["api_key"], "a fresh install has no key, so nothing can reach OpenAI")
