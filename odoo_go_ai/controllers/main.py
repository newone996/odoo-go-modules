# Part of Odoo Go AI. See LICENSE file for full copyright and licensing details.
"""App-facing JSON routes (docs/DESIGN.md §9.2). Both need a signed-in session (auth="user").
The OpenAI API key is never part of any response."""
from odoo import http
from odoo.http import request
from ..compat import MAJOR

# Odoo 19 renamed type="json" to type="jsonrpc" (the old name still works but warns).
JSON = "jsonrpc" if MAJOR >= 19 else "json"


class OdooGoAiController(http.Controller):

    @http.route("/odoo_go/ai/info", type=JSON, auth="user", methods=["POST"])
    def info(self, **kw):
        return request.env["odoo_go.ai.service"]._info(request.env.user)

    @http.route("/odoo_go/ai/ask", type=JSON, auth="user", methods=["POST"])
    def ask(self, question=None, conversation=None, context=None, **kw):
        return request.env["odoo_go.ai.service"]._ask(question, conversation=conversation, context=context)
