# Part of Odoo Go AI. See LICENSE file for full copyright and licensing details.
"""Scripted end to end: "How much have we invoiced this month?" through /odoo_go/ai/ask, with a fake model that
does what a good model does (today → aggregate on account.move → final_answer from the tool output). Checks the
total in the answer against an independent computation. Needs the `account` module (skipped otherwise)."""
import json

from odoo import fields
from odoo.tests import tagged
from odoo.tests.common import HttpCase, new_test_user

from .common import AiTestMixin, FakeOpenAI, final, fn_call, response, tool_outputs

QUESTION = "How much have we invoiced this month?"


def invoiced_domain(month):
    start, end = month
    return [["move_type", "in", ["out_invoice", "out_refund"]], ["state", "=", "posted"],
            ["invoice_date", ">=", start], ["invoice_date", "<=", end]]


@tagged("post_install", "-at_install", "odoo_go_ai")
class TestInvoicedThisMonth(AiTestMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "account.move" not in cls.env:
            return
        cls.configure(cls.env)
        env = cls.env
        company = env.company
        cls.accountant = new_test_user(
            env, "ai_accountant", groups="base.group_user,account.group_account_invoice", password="ai-acc-pw-1",
            name="Ann Accountant", tz="Europe/London", company_id=company.id, company_ids=[(6, 0, company.ids)])
        cls.plain = new_test_user(env, "ai_e2e_plain", groups="base.group_user", password="ai-plain-pw-1",
                                  tz="Europe/London", company_id=company.id, company_ids=[(6, 0, company.ids)])
        journal = env["account.journal"].search([("type", "=", "sale"), ("company_id", "=", company.id)], limit=1)
        cls.journal = journal
        if not journal:
            return
        partner = env["res.partner"].create({"name": "AIE2E Customer"})
        today = fields.Date.context_today(env["res.partner"].with_context(tz="Europe/London"))
        moves = env["account.move"].create([{
            "move_type": move_type, "partner_id": partner.id, "invoice_date": today, "journal_id": journal.id,
            "invoice_line_ids": [(0, 0, {"name": "AI e2e line", "quantity": 1, "price_unit": price,
                                         "tax_ids": [(6, 0, [])]})],
        } for move_type, price in (("out_invoice", 1234.56), ("out_invoice", 1000.0), ("out_refund", 34.56))])
        moves.action_post()
        cls.moves = moves

    def setUp(self):
        super().setUp()
        if "account.move" not in self.env:
            self.skipTest("account not installed")
        if not self.journal:
            self.skipTest("no sales journal (no chart of accounts) in this database")

    def rpc(self, route, params):
        res = self.url_open(route, data=json.dumps({"jsonrpc": "2.0", "method": "call", "params": params, "id": 1}),
                            headers={"Content-Type": "application/json"}, timeout=60)
        body = res.json()
        self.assertNotIn("error", body, body.get("error"))
        return body["result"]

    def scripted_model(self):
        """Behaves like a well-instructed model."""
        state = {}

        def step_aggregate(payload):
            today = tool_outputs(payload)["call_today"]
            state["month"] = today["periods_for_date_fields"]["this_month"]
            return response(fn_call("aggregate", {
                "model": "account.move", "domain": invoiced_domain(state["month"]),
                "measures": ["amount_untaxed_signed:sum", "amount_total_signed:sum", "__count"],
            }, "call_agg"))

        def step_answer(payload):
            agg = tool_outputs(payload)["call_agg"]
            if "error" in agg:
                return final("I can't see invoices with your access rights.")
            total = agg["groups"][0]["amount_untaxed_signed:sum"]
            count = agg["groups"][0]["__count"]
            start, end = state["month"]
            return final(
                f"You have invoiced **{total:,.2f}** (excluding tax, net of credit notes) from {start} to {end}, "
                f"over {count} posted invoices and credit notes.",
                facts=[{"label": "Invoiced this month (excl. tax)", "value": f"{total:,.2f}",
                        "model": "account.move", "domain": invoiced_domain(state["month"]),
                        "measure": "amount_untaxed_signed:sum"}],
                open=[{"label": "This month's invoices", "model": "account.move",
                       "domain": invoiced_domain(state["month"])}])

        return FakeOpenAI([response(fn_call("today", {}, "call_today")), step_aggregate, step_answer])

    def expected_total(self, user):
        tz_today = fields.Date.context_today(self.env["res.partner"].with_context(tz="Europe/London"))
        start = tz_today.replace(day=1)
        moves = self.env["account.move"].search([
            ("move_type", "in", ("out_invoice", "out_refund")), ("state", "=", "posted"),
            ("invoice_date", ">=", start), ("invoice_date", "<=", tz_today),
            ("company_id", "in", user.company_ids.ids)])
        return sum(moves.mapped("amount_untaxed_signed")), len(moves)

    def test_invoiced_this_month(self):
        fake = self.use_fake(self.scripted_model())
        self.authenticate("ai_accountant", "ai-acc-pw-1")
        result = self.rpc("/odoo_go/ai/ask", {"question": QUESTION, "context": {
            "allowed_company_ids": [self.env.company.id], "tz": "Europe/London"}})
        expected, count = self.expected_total(self.accountant)
        self.assertGreaterEqual(count, 3)
        self.assertNotIn("error", result)
        self.assertIn(f"{expected:,.2f}", result["answer"])
        self.assertEqual(result["facts"][0]["measure"], "amount_untaxed_signed:sum")
        self.assertEqual(result["facts"][0]["model"], "account.move")
        month = [result["open"][0]["domain"][2][2], result["open"][0]["domain"][3][2]]
        self.assertEqual(result["open"][0]["domain"], invoiced_domain(month))
        self.assertEqual(month[0][-2:], "01")
        self.assertEqual([s["tool"] for s in result["steps"]], ["today", "aggregate"])
        self.assertEqual(result["steps"][1]["model"], "account.move")
        self.assertFalse(result["limited"])
        self.assertIn("account.move", fake.requests[0]["payload"]["instructions"])  # worked guidance present
        self.assertIn("amount_untaxed_signed", fake.requests[0]["payload"]["instructions"])

    def test_our_invoices_are_counted(self):
        """Sanity check on the independent computation itself (refund counts negative)."""
        self.assertAlmostEqual(sum(self.moves.mapped("amount_untaxed_signed")), 2200.0, places=2)

    def test_restricted_user_gets_nothing(self):
        """A user without invoicing rights asks the same question: the aggregate is refused, no number leaks."""
        fake = self.use_fake(self.scripted_model())
        self.authenticate("ai_e2e_plain", "ai-plain-pw-1")
        result = self.rpc("/odoo_go/ai/ask", {"question": QUESTION})
        self.assertEqual(result["answer"], "I can't see invoices with your access rights.")
        sent = json.dumps(fake.requests[-1]["payload"]["input"])
        self.assertNotIn("1,234.56", sent)
        self.assertNotIn("1234.56", sent)
        self.assertIn("Access denied", sent)
