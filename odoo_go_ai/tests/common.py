# Part of Odoo Go AI. See LICENSE file for full copyright and licensing details.
"""Scripted fake OpenAI Responses API (no network in tests)."""
import itertools
import json
from unittest.mock import patch

from ..models import odoo_go_ai_service as svc
from ..compat import set_param

API_KEY = "sk-test-SECRET-never-returned-0123456789"


def fn_call(name, arguments=None, call_id=None):
    return {"type": "function_call", "id": "fc_" + (call_id or name), "call_id": call_id or ("call_" + name),
            "name": name, "arguments": json.dumps(arguments or {}), "status": "completed"}


def reasoning():
    return {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "opaque"}


def message(text):
    return {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "text": text, "annotations": []}]}


def response(*items, status="completed", usage=(100, 20)):
    return {"id": "resp_x", "object": "response", "status": status, "output": list(items),
            "usage": {"input_tokens": usage[0], "output_tokens": usage[1], "total_tokens": sum(usage)}}


def final(answer, **kw):
    return response(fn_call("final_answer", dict(answer=answer, **kw), call_id="call_final"))


def tool_outputs(payload):
    """{call_id: parsed output} of the function_call_output items sent in a request."""
    out = {}
    for item in payload["input"]:
        if isinstance(item, dict) and item.get("type") == "function_call_output":
            out[item["call_id"]] = json.loads(item["output"])
    return out


class FakeOpenAI:
    """Replaces odoo_go_ai_service._openai_post. ``script`` is a list of responses; each entry is a dict (the
    response body), a (status, body) tuple, an exception instance (raised), or a callable(payload) returning one
    of those. When the script runs out, ``default`` is used."""

    def __init__(self, script=None, default=None):
        self.script = list(script or [])
        self.default = default
        self.requests = []
        self._ids = itertools.count(1)

    def __call__(self, url, payload, headers, timeout):
        self.requests.append({"url": url, "payload": json.loads(json.dumps(payload)), "headers": headers,
                              "timeout": timeout})
        step = self.script.pop(0) if self.script else self.default
        if callable(step):
            step = step(payload)
        if isinstance(step, Exception):
            raise step
        if isinstance(step, tuple):
            return step
        return 200, step


class AiTestMixin:

    @classmethod
    def configure(cls, env, **params):
        icp = env["ir.config_parameter"].sudo()
        values = {svc.PARAM_ENABLED: "True", svc.PARAM_API_KEY: API_KEY, svc.PARAM_MODEL: "gpt-test",
                  svc.PARAM_STORE_QUESTIONS: "False", svc.PARAM_LOG: "True"}
        values.update(params)
        for key, value in values.items():
            set_param(icp, key, value)

    def use_fake(self, fake):
        patcher = patch.object(svc, "_openai_post", fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake
