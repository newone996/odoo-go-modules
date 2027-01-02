# Part of Odoo Go AI. See LICENSE file for full copyright and licensing details.
"""The read-only tools: each tool, domain validation, denylist, access rules (ACL, record rules, multi-company,
field groups) and limits. The tools always run as a normal user, exactly like the /odoo_go/ai/ask route."""
from odoo.tests import tagged
from odoo.tests.common import TransactionCase, new_test_user

from ..compat import HAS_IR_ACCESS, MAJOR
from ..models.ai_tools import MAX_SEARCH_LIMIT, AiTools


@tagged("post_install", "-at_install", "odoo_go_ai")
class TestTools(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company_a = env.company
        cls.company_b = env["res.company"].create({"name": "Second Co ZZ"})
        cls.plain = new_test_user(env, "ai_plain", groups="base.group_user", name="Plain User",
                                  company_id=cls.company_a.id, company_ids=[(6, 0, cls.company_a.ids)])
        billing_groups = "base.group_user"
        cls.has_account = "account.move" in env
        if cls.has_account:
            billing_groups += ",account.group_account_invoice"
        cls.billing = new_test_user(env, "ai_billing", groups=billing_groups, name="Billing User",
                                    company_id=cls.company_a.id,
                                    company_ids=[(6, 0, (cls.company_a | cls.company_b).ids)])
        Partner = env["res.partner"]
        cls.pa = Partner.create({"name": "AITest Alpha", "company_id": cls.company_a.id})
        cls.pb = Partner.create({"name": "AITest Beta", "company_id": cls.company_b.id})
        cls.pshared = Partner.create({"name": "AITest Shared", "company_id": False})

    def tools(self, user, companies=None):
        companies = companies or user.company_ids
        env = self.env(user=user, context={"allowed_company_ids": companies.ids, "tz": "Europe/London"})
        return AiTools(env)

    def call(self, tools, name, **args):
        result, step = tools.call(name, args)
        self.assertEqual(step["tool"], name)
        return result

    # ------------------------------------------------------------------ each tool

    def test_today(self):
        result = self.call(self.tools(self.plain), "today")
        self.assertEqual(result["timezone"], "Europe/London")
        self.assertEqual(result["periods_for_date_fields"]["this_month"][0][-2:], "01")
        self.assertEqual(result["periods_for_date_fields"]["this_month"][1], result["today"])
        self.assertEqual(result["current_company"]["id"], self.company_a.id)
        self.assertEqual([c["id"] for c in result["allowed_companies"]], self.company_a.ids)
        self.assertIn("this_month", result["utc_bounds_for_datetime_fields"])
        periods = result["periods_for_date_fields"]
        start, end = periods["this_quarter_whole"]
        self.assertEqual(start, periods["this_quarter"][0])
        self.assertIn(end[5:], ("03-31", "06-30", "09-30", "12-31"))
        self.assertLess(periods["last_quarter"][1], start)
        self.assertLess(periods["last_year"][1], periods["this_year"][0])

    def test_list_models(self):
        result = self.call(self.tools(self.plain), "list_models", query="partner")
        models = [m["model"] for m in result["models"]]
        self.assertIn("res.partner", models)
        everything = [m["model"] for m in self.call(self.tools(self.plain), "list_models")["models"]]
        self.assertNotIn("ir.config_parameter", everything)
        self.assertFalse([m for m in everything if m.startswith("ir.") and m != "ir.attachment"])

    def test_get_fields(self):
        result = self.call(self.tools(self.plain), "get_fields", model="res.partner")
        fields = result["fields"]
        self.assertEqual(fields["name"]["type"], "char")
        self.assertEqual(fields["company_id"]["relation"], "res.company")
        self.assertNotIn("image_1920", fields, "binary fields are never exposed")
        filtered = self.call(self.tools(self.plain), "get_fields", model="res.partner", query="email")
        self.assertIn("email", filtered["fields"])
        self.assertNotIn("name", filtered["fields"])

    def test_search_count_aggregate_get_record(self):
        tools = self.tools(self.billing, self.company_a | self.company_b)
        domain = [["name", "ilike", "AITest"]]
        result = self.call(tools, "search_records", model="res.partner", domain=domain,
                           fields=["name", "company_id"], order="name asc")
        self.assertEqual([r["name"] for r in result["records"]], ["AITest Alpha", "AITest Beta", "AITest Shared"])
        self.assertEqual(result["records"][0]["company_id"][0], self.company_a.id)
        self.assertEqual(result["count"], 3)
        self.assertEqual(self.call(tools, "count_records", model="res.partner", domain=domain)["count"], 3)
        agg = self.call(tools, "aggregate", model="res.partner", domain=domain, groupby=["company_id"],
                        measures=["__count"])
        counts = {(g["company_id"] or [False])[0]: g["__count"] for g in agg["groups"]}
        self.assertEqual(counts, {self.company_a.id: 1, self.company_b.id: 1, False: 1})
        total = self.call(tools, "aggregate", model="res.partner", domain=domain, measures=["id:count"])
        self.assertEqual(total["groups"], [{"id:count": 3}])
        rec = self.call(tools, "get_record", model="res.partner", id=self.pa.id, fields=["name", "email"])
        self.assertEqual(rec["record"]["name"], "AITest Alpha")
        self.assertIsNone(rec["record"]["email"])

    def test_aggregate_date_granularity(self):
        tools = self.tools(self.billing, self.company_a | self.company_b)
        result = self.call(tools, "aggregate", model="res.partner", domain=[["name", "ilike", "AITest"]],
                           groupby=["create_date:month"], measures=["__count"])
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual(result["groups"][0]["__count"], 3)

    # ------------------------------------------------------------------ access rules

    def test_record_rules_multi_company(self):
        """Plain user (company A only) never sees company B's partner: search, count, aggregate, get_record."""
        tools = self.tools(self.plain)
        domain = [["name", "ilike", "AITest"]]
        names = [r["display_name"] for r in self.call(tools, "search_records", model="res.partner",
                                                       domain=domain)["records"]]
        self.assertEqual(sorted(names), ["AITest Alpha", "AITest Shared"])
        self.assertEqual(self.call(tools, "count_records", model="res.partner", domain=domain)["count"], 2)
        agg = self.call(tools, "aggregate", model="res.partner", domain=domain, groupby=["company_id"])
        self.assertNotIn(self.company_b.id, [(g["company_id"] or [False])[0] for g in agg["groups"]])
        self.assertEqual(sum(g["__count"] for g in agg["groups"]), 2)
        denied = self.call(tools, "get_record", model="res.partner", id=self.pb.id, fields=["name"])
        self.assertIn("error", denied)
        self.assertNotIn("Beta", str(denied))
        # the company can't be smuggled in through a path either
        via_path = self.call(tools, "count_records", model="res.partner",
                             domain=[["company_id.name", "=", "Second Co ZZ"]])
        self.assertEqual(via_path.get("count", 0), 0)

    def test_selected_companies_only(self):
        """A user allowed in A and B who selected only A in the app sees only A (like the web client)."""
        domain = [["name", "ilike", "AITest"]]
        only_a = self.tools(self.billing, self.company_a)
        self.assertEqual(self.call(only_a, "count_records", model="res.partner", domain=domain)["count"], 2)
        both = self.tools(self.billing, self.company_a | self.company_b)
        self.assertEqual(self.call(both, "count_records", model="res.partner", domain=domain)["count"], 3)

    def test_user_env_rejects_foreign_companies(self):
        """The app's allowed_company_ids are intersected with the user's companies."""
        env = self.env(user=self.plain)
        service_env = env["odoo_go.ai.service"]._user_env({"allowed_company_ids": [self.company_b.id]})
        self.assertNotIn(self.company_b.id, service_env.companies.ids)
        tools = AiTools(service_env)
        self.assertEqual(self.call(tools, "count_records", model="res.partner",
                                   domain=[["id", "=", self.pb.id]])["count"], 0)

    def test_acl_model_not_readable(self):
        if not self.has_account:
            self.skipTest("account not installed")
        tools = self.tools(self.plain)
        self.assertNotIn("account.move", [m["model"] for m in
                                          self.call(tools, "list_models", query="move")["models"]])
        for name, args in [
            ("get_fields", {"model": "account.move"}),
            ("search_records", {"model": "account.move"}),
            ("count_records", {"model": "account.move"}),
            ("aggregate", {"model": "account.move", "measures": ["amount_total_signed:sum"]}),
            ("get_record", {"model": "account.move", "id": 1}),
        ]:
            result = self.call(tools, name, **args)
            self.assertIn("error", result, name)
        # nor through a relational path from a readable model
        result = self.call(tools, "count_records", model="res.partner",
                           domain=[["invoice_ids.amount_total", ">", 0]])
        self.assertIn("error", result)
        # the model is told plainly that this is an access restriction (so it can say so to the user)
        self.assertIn("Access denied", self.call(tools, "count_records", model="account.move")["error"])
        billing = self.tools(self.billing)
        self.assertIn("account.move", [m["model"] for m in
                                       self.call(billing, "list_models", query="account.move")["models"]])
        self.assertNotIn("error", self.call(billing, "count_records", model="account.move"))

    def test_access_note_for_group_record_rules(self):
        """A group record rule that restricts a model to part of its records ("own documents only") is reported
        with the results, so the answer can say the figure covers only what the user sees."""
        group = self.env["res.groups"].create({"name": "AI own partners only"})
        if HAS_IR_ACCESS:
            # 20+: permissions add up (internal users can read every partner), so test a model plain internal users
            # cannot read at all: the new group may read only part of it.
            model = "account.move"
            self.env["ir.access"].create({
                "name": "AI own partners", "model_id": self.env["ir.model"]._get_id(model), "group_id": group.id,
                "operation": "r", "domain": "[('ref', 'ilike', 'AITest')]"})
        else:
            model = "res.partner"
            self.env["ir.rule"].create({
                "name": "AI own partners", "model_id": self.env["ir.model"]._get_id(model),
                "groups": [(6, 0, group.ids)], "domain_force": "[('name', 'ilike', 'AITest')]"})
        restricted = new_test_user(self.env, "ai_restricted", groups="base.group_user", name="Restricted",
                                   company_id=self.company_a.id, company_ids=[(6, 0, self.company_a.ids)])
        restricted.write({"groups_id" if "groups_id" in restricted._fields else "group_ids": [(4, group.id)]})
        for name, args in [("count_records", {}), ("search_records", {}), ("aggregate", {})]:
            result = self.call(self.tools(restricted), name, model=model, **args)
            self.assertIn("AI own partners", result.get("access_note", ""), name)
            self.assertNotIn("access_note", self.call(self.tools(self.plain), name, model=model, **args))

    def test_field_groups(self):
        """A field restricted by groups= is invisible to users outside the group, in every tool."""
        Partner = self.env["res.partner"]
        plain_partner = Partner.with_user(self.plain)
        candidates = [f for n, f in Partner._fields.items()
                      if f.groups and f.type not in ("binary", "one2many", "many2many")
                      and n not in plain_partner.fields_get(attributes=["type"])]
        # prefer a stored numeric one (also checks sum/order/group-by), else any stored, else any
        candidates.sort(key=lambda f: (not (f.store and f.type in ("float", "monetary", "integer")), not f.store))
        if not candidates:
            self.skipTest("no group-restricted field on res.partner")
        field = candidates[0]
        restricted = field.name
        tools = self.tools(self.plain)
        self.assertNotIn(restricted, self.call(tools, "get_fields", model="res.partner")["fields"])
        attempts = [
            ("search_records", {"model": "res.partner", "fields": [restricted]}),
            ("search_records", {"model": "res.partner", "domain": [[restricted, "!=", False]]}),
            ("count_records", {"model": "res.partner", "domain": [[restricted, "!=", False]]}),
            ("get_record", {"model": "res.partner", "id": self.pa.id, "fields": [restricted]}),
            ("count_records", {"model": "res.users", "domain": [[f"partner_id.{restricted}", "!=", False]]}),
        ]
        if field.store:
            attempts += [
                ("search_records", {"model": "res.partner", "order": f"{restricted} desc"}),
                ("aggregate", {"model": "res.partner", "groupby": [restricted]}),
            ]
        if field.store and field.type in ("float", "monetary", "integer"):
            attempts.append(("aggregate", {"model": "res.partner", "measures": [f"{restricted}:sum"]}))
        for name, args in attempts:
            self.assertIn("error", self.call(tools, name, **args), (name, args))
        if "account.group_account_invoice" in (field.groups or ""):
            billing = self.tools(self.billing)
            self.assertIn(restricted, self.call(billing, "get_fields", model="res.partner")["fields"])

    # ------------------------------------------------------------------ denylist

    def test_denylist(self):
        admin = self.env.ref("base.user_admin")
        tools = self.tools(admin, admin.company_ids)
        for model in ("ir.config_parameter", "res.users.apikeys", "ir.cron", "ir.rule", "odoo_go.ai.log"):
            self.assertIn("error", self.call(tools, "search_records", model=model), model)
            self.assertIn("error", self.call(tools, "get_fields", model=model), model)
        user_fields = self.call(tools, "get_fields", model="res.users")["fields"]
        for name in ("password", "new_password", "api_key_ids", "totp_secret", "signup_token"):
            self.assertNotIn(name, user_fields)
        self.assertIn("error", self.call(tools, "search_records", model="res.users", fields=["password"]))
        self.assertIn("error", self.call(tools, "count_records", model="res.partner",
                                         domain=[["user_ids.password", "!=", False]]))
        self.assertIn("error", self.call(tools, "search_records", model="ir.attachment", fields=["datas"]))
        self.assertIn("error", self.call(tools, "count_records", model="ir.attachment",
                                         domain=[["access_token", "!=", False]]))

    # ------------------------------------------------------------------ domain validation

    def test_domain_validation_rejects_junk_and_injection(self):
        tools = self.tools(self.plain)
        bad_domains = [
            "name = 'x'",
            "[('name', '=', 'x')] + [(1, '=', 1)]",
            [["name", "=", "x"], "OR"],
            ["|", ["name", "=", "x"]],
            ["!"],
            ["&", "&", ["name", "=", "x"], ["name", "=", "y"]],
            [["name) or (1=1", "=", "x"]],
            [["name", "= 1; DROP TABLE res_partner; --", "x"]],
            [["name", "=", {"$ne": 1}]],
            [["name", "in", [["nested"]]]],
            [["name", "=", "x" * 600]],
            [[1, "=", 1]],
            [["name", "=", "x", "extra"]],
            [["no_such_field", "=", 1]],
            [["company_id.no_such", "=", 1]],
            [["name.foo", "=", 1]],
            [["a.b.c.d.e", "=", 1]],
            [["name", "=", "x"]] * 41,
            {"name": "x"},
        ]
        for domain in bad_domains:
            result = self.call(tools, "count_records", model="res.partner", domain=domain)
            self.assertIn("error", result, f"accepted {domain!r}")
        ok = [
            [],
            [["name", "=", "x"]],
            ["|", ["name", "=", "x"], ["name", "=", "y"]],
            ["!", ["name", "=", "x"]],
            [["company_id.name", "ilike", "x"], ["id", "in", [1, 2, 3]]],
            [["id", "in", 5]],
            '[["name", "=", "x"]]',
        ]
        for domain in ok:
            self.assertNotIn("error", self.call(tools, "count_records", model="res.partner", domain=domain), domain)
        # the table is still there and still answers
        self.assertTrue(self.env["res.partner"].search_count([]))

    def test_bad_arguments(self):
        tools = self.tools(self.plain)
        self.assertIn("error", self.call(tools, "search_records", model="res.partner", order="name; drop"))
        self.assertIn("error", self.call(tools, "search_records", model="res.partner", order="name sideways"))
        self.assertIn("error", self.call(tools, "aggregate", model="res.partner", measures=["name:sum"]))
        self.assertIn("error", self.call(tools, "aggregate", model="res.partner", measures=["id:array_agg"]))
        self.assertIn("error", self.call(tools, "aggregate", model="res.partner", groupby=["name:month"]))
        self.assertIn("error", self.call(tools, "get_record", model="res.partner", id="abc"))
        self.assertIn("error", self.call(tools, "get_record", model="res.partner", id=10 ** 9))
        result, step = tools.call("drop_table", {})
        self.assertIn("error", result)
        self.assertIn("error", self.call(tools, "search_records", model="no.such.model"))

    # ------------------------------------------------------------------ limits

    def test_limits(self):
        tools = self.tools(self.billing, self.company_a | self.company_b)
        result = self.call(tools, "search_records", model="res.partner", limit=10 ** 6)
        self.assertLessEqual(result["returned"], MAX_SEARCH_LIMIT)
        small = self.call(tools, "search_records", model="res.partner", limit=1)
        self.assertEqual(small["returned"], 1)
        if small["count"] > 1:
            self.assertIn("note", small)
        # Odoo 16 cannot group by id (the tool refuses it there): any groupable field checks the cap
        agg = self.call(tools, "aggregate", model="res.partner", groupby=["id" if MAJOR >= 17 else "name"], limit=2)
        self.assertLessEqual(len(agg["groups"]), 2)

    def test_superuser_refused(self):
        with self.assertRaises(Exception):
            AiTools(self.env(su=True))
