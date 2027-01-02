# Part of Odoo Go AI. See LICENSE file for full copyright and licensing details.
"""The read-only tools the model may call (docs/DESIGN.md §9.1).

Every tool runs with the environment it is given, which is the asking user's own environment (never sudo), with
their allowed companies in the context. Record rules, company rules, ACLs and field groups therefore apply exactly as
in the web client. On top of that, this module:

- validates every domain, field name, group-by, measure and order before it reaches the ORM (only plain triples and
  the logical operators, known operators, JSON scalar values, field paths whose every step is readable);
- blocks secrets and noise (a model denylist and a field-name denylist that apply everywhere, also inside paths);
- caps result sizes, so one tool result can never flood the model's context.

Works unchanged on Odoo 17, 18 and 19 (the API differences are handled in the small helpers at the top).
"""
import datetime
import json
import logging
import re

import pytz

from odoo import fields as odoo_fields
from odoo.exceptions import AccessError, MissingError, UserError, ValidationError
from ..compat import HAS_IR_ACCESS, MAJOR, read_group
from odoo.tools import html2plaintext

_logger = logging.getLogger(__name__)

MAX_SEARCH_LIMIT = 200
DEFAULT_SEARCH_LIMIT = 50
MAX_GROUPS = 200
MAX_DOMAIN_TERMS = 40
MAX_PATH_DEPTH = 4
MAX_FIELDS_PER_READ = 40
MAX_LIST_VALUES = 500
MAX_STRING = 500
MAX_TEXT_VALUE = 500
MAX_RESULT_CHARS = 40000
MAX_X2MANY_IDS = 10
MAX_MODELS_LISTED = 80

OPERATORS = {
    "=", "!=", ">", ">=", "<", "<=", "like", "not like", "ilike", "not ilike", "=like", "=ilike",
    "in", "not in", "child_of", "parent_of", "=?",
}
LOGICAL = {"&", "|", "!"}
AGGREGATES = {"sum", "avg", "min", "max", "count", "count_distinct", "bool_and", "bool_or"}
GRANULARITIES = {"day", "week", "month", "quarter", "year"}
FIELD_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
MODEL_RE = re.compile(r"^[a-z_][a-z0-9_.]*$")

# Models never exposed (secrets, technical noise). Prefixes end with "." or "_".
DENY_MODELS = {
    "ir.config_parameter", "res.users.apikeys", "res.users.apikeys.description", "res.users.apikeys.show",
    "res.users.identitycheck", "res.users.log", "auth_totp.device", "fetchmail.server", "iap.account",
    "odoo_go.ai.log", "mobile.push.queue", "change.password.wizard", "change.password.user",
}
DENY_MODEL_PREFIXES = (
    "ir.", "res.users.apikeys", "auth_totp", "auth.", "bus.", "base_import.", "web_editor.", "web_tour.",
    "iap.", "base.module.", "base.language.", "res.config", "_unknown", "odoo_go.",
)
ALLOWED_DESPITE_PREFIX = {"ir.attachment"}

# Field names never exposed, on any model (also as a step inside a path).
DENY_FIELD_RE = re.compile(
    r"(passw|secret|token|api_?key|private_?key|(^|_)key$|credential|(^|_)otp(_|$)|totp|oauth|signup_|"
    r"smtp_pass|encrypt|_hash$|(^|_)salt$|session)",
)
DENY_FIELDS = {
    "ir.attachment": {"datas", "db_datas", "raw", "store_fname", "checksum", "access_token", "url"},
    "mail.mail": {"body_html", "body_content", "body", "headers", "references"},
}
DENY_FIELD_TYPES = {"binary"}
NUMERIC_TYPES = {"integer", "float", "monetary"}


class ToolError(Exception):
    """A problem the model can fix (bad model, field, domain...). Returned to the model as {"error": ...}."""


# ----------------------------------------------------------------------------------------------------------------
# Version helpers
# ----------------------------------------------------------------------------------------------------------------

def model_readable(Model):
    """ACL read check (no record rules), on 16-20."""
    if hasattr(Model, "has_access"):  # 18+
        return Model.browse().has_access("read")
    return Model.check_access_rights("read", raise_exception=False)  # 16/17


def field_aggregator(field):
    return getattr(field, "aggregator", None) or getattr(field, "group_operator", None)


def user_group_ids(user):
    """All groups of the user including implied ones (19: all_group_ids; 17/18: groups_id holds implied groups)."""
    if "all_group_ids" in user._fields:
        return set(user.all_group_ids.ids)
    return set(user.groups_id.ids)


# ----------------------------------------------------------------------------------------------------------------

class AiTools:
    """Executes tool calls for one question. ``env`` is the asking user's environment (never superuser)."""

    def __init__(self, env):
        if env.su:
            raise AccessError("Odoo Go AI tools must not run as superuser")
        self.env = env
        self._readable_cache = {}
        self._access_note_cache = {}
        tzname = env.context.get("tz") or env.user.tz or "UTC"
        try:
            self.tz = pytz.timezone(tzname)
        except pytz.UnknownTimeZoneError:
            self.tz = pytz.utc

    # -------------------------------------------------------------------------------- access helpers

    def model_allowed(self, model):
        if not isinstance(model, str) or not MODEL_RE.match(model) or model not in self.env:
            return False
        if model in DENY_MODELS:
            return False
        if model.startswith(DENY_MODEL_PREFIXES) and model not in ALLOWED_DESPITE_PREFIX:
            return False
        Model = self.env[model]
        if Model._abstract or Model._transient:
            return False
        return bool(model_readable(Model))

    def check_model(self, model):
        if not self.model_allowed(model):
            if (isinstance(model, str) and MODEL_RE.match(model) and model in self.env
                    and not self.env[model]._abstract and not self.env[model]._transient
                    and not model.startswith(DENY_MODEL_PREFIXES) and model not in DENY_MODELS):
                raise ToolError(f"Access denied: the user's access rights do not allow reading {model} "
                                f"({self.env[model]._description}). Tell the user they do not have access to this "
                                f"data; do not present figures from another model as if they answered the question.")
            raise ToolError(f"Model {model!r} does not exist or you are not allowed to read it. "
                            f"Use list_models to find the right model.")
        return self.env[model]

    def access_note(self, model):
        """A note when the user's group record rules restrict ``model`` to part of its records (e.g. Sales
        "own documents only": Personal Invoices), so the model can say that totals cover only what the user sees.
        Global (company) rules are not reported: they match the companies selected in the app."""
        if model in self._access_note_cache:
            return self._access_note_cache[model]
        note = None
        trivial = {"", "[]", "[(1,'=',1)]", '[(1,"=",1)]', "[(1,'=',1),]"}
        try:
            if HAS_IR_ACCESS:
                # 20+: ir.access permissions (with a group) of the user's groups that allow reading; global
                # restrictions (no group, e.g. company rules) are not reported, as on 17-19.
                accesses = self.env["ir.access"].sudo().search([
                    ("model_id.model", "=", model), ("active", "=", True),
                    ("group_id", "in", list(user_group_ids(self.env.user))),
                ]).filtered(lambda a: "r" in a.operation)
                if accesses and not any(re.sub(r"\s", "", a.domain or "") in trivial for a in accesses):
                    names = ", ".join(sorted(set(accesses.mapped("name"))))[:200]
                    note = (f"The user's access rules ({names}) limit which {model} records they can see: results "
                            f"cover only those records, not necessarily the whole company. Say so in the answer.")
                self._access_note_cache[model] = note
                return note
            rules = self.env["ir.rule"]._get_rules(model, mode="read").sudo()
            # 16's private-address rules (employees do not see "private" home addresses unless they are in
            # "Access to Private Addresses") apply to everyone and hide no business records: not reported.
            ignored = {r.id for r in (self.env.ref("base.res_partner_rule_private_employee", False),
                                      self.env.ref("base.res_partner_rule_private_group", False)) if r}
            group_rules = rules.filtered(lambda r: not r["global"] and r.id not in ignored)
            if group_rules and not any(re.sub(r"\s", "", r.domain_force or "") in trivial for r in group_rules):
                names = ", ".join(sorted(set(group_rules.mapped("name"))))[:200]
                note = (f"The user's access rules ({names}) limit which {model} records they can see: results "
                        f"cover only those records, not necessarily the whole company. Say so in the answer.")
        except Exception:  # noqa: BLE001 - best effort only
            _logger.debug("Odoo Go AI: cannot inspect record rules of %s", model, exc_info=True)
        self._access_note_cache[model] = note
        return note

    def readable_fields(self, model):
        """{name: Field} the user may read on ``model`` (fields_get applies field groups on every version),
        minus the denylists."""
        if model not in self._readable_cache:
            Model = self.env[model]
            allowed = Model.fields_get(attributes=["type"])
            deny = DENY_FIELDS.get(model, set())
            result = {}
            for name in allowed:
                field = Model._fields.get(name)
                if field is None or name in deny or DENY_FIELD_RE.search(name):
                    continue
                if field.type in DENY_FIELD_TYPES:
                    continue
                result[name] = field
            self._readable_cache[model] = result
        return self._readable_cache[model]

    def check_field(self, model, name):
        if not isinstance(name, str) or not FIELD_RE.match(name):
            raise ToolError(f"Invalid field name {name!r}")
        field = self.readable_fields(model).get(name)
        if field is None:
            raise ToolError(f"Field {name!r} does not exist on {model} or is not readable. "
                            f"Use get_fields({model!r}) to see the available fields.")
        return field

    def check_path(self, model, path):
        """Validate a dotted field path; every step must be readable, intermediate steps relational to an allowed
        model. Returns the last field."""
        if not isinstance(path, str) or not path:
            raise ToolError(f"Invalid field path {path!r}")
        parts = path.split(".")
        if len(parts) > MAX_PATH_DEPTH:
            raise ToolError(f"Field path {path!r} is too deep (max {MAX_PATH_DEPTH} steps)")
        current = model
        field = None
        for i, part in enumerate(parts):
            if part == "id" and i == len(parts) - 1:
                return self.env[current]._fields["id"]
            field = self.check_field(current, part)
            if i < len(parts) - 1:
                if not field.relational:
                    raise ToolError(f"{current}.{part} is not a relational field; cannot follow {path!r}")
                current = field.comodel_name
                self.check_model(current)
        return field

    # -------------------------------------------------------------------------------- validation

    def validate_value(self, value, depth=0):
        if value is None or isinstance(value, (bool, int, float)):
            return value
        if isinstance(value, str):
            if len(value) > MAX_STRING:
                raise ToolError("Domain value too long")
            return value
        if isinstance(value, (list, tuple)) and depth == 0:
            if len(value) > MAX_LIST_VALUES:
                raise ToolError(f"Too many values in a list (max {MAX_LIST_VALUES})")
            return [self.validate_value(v, depth + 1) for v in value]
        raise ToolError(f"Unsupported value in domain: {value!r}. Use strings, numbers, booleans, null or a list.")

    def validate_domain(self, model, domain):
        """Return a clean JSON domain (list of lists / operator strings) or raise ToolError."""
        if domain in (None, False, ""):
            return []
        if isinstance(domain, str):
            try:
                domain = json.loads(domain)
            except ValueError:
                raise ToolError("Domain must be a JSON list such as [[\"state\", \"=\", \"posted\"]]") from None
        if not isinstance(domain, list):
            raise ToolError("Domain must be a list")
        if len(domain) > MAX_DOMAIN_TERMS:
            raise ToolError(f"Domain too long (max {MAX_DOMAIN_TERMS} items)")
        clean = []
        for item in domain:
            if isinstance(item, str):
                if item not in LOGICAL:
                    raise ToolError(f"Unknown domain operator {item!r}; use '&', '|', '!' or [field, operator, value]")
                clean.append(item)
                continue
            if not isinstance(item, (list, tuple)) or len(item) != 3:
                raise ToolError(f"Invalid domain term {item!r}; expected [field, operator, value]")
            path, operator, value = item
            if not isinstance(operator, str) or operator.lower() not in OPERATORS:
                raise ToolError(f"Invalid domain operator {operator!r}")
            operator = operator.lower()
            self.check_path(model, path)
            value = self.validate_value(value)
            if operator in ("in", "not in") and not isinstance(value, list):
                value = [value]
            clean.append([path, operator, value])
        if self._arity_error(clean):
            raise ToolError("Domain operators '&', '|', '!' do not have enough terms (prefix notation)")
        return clean

    @staticmethod
    def _arity_error(domain):
        """True if prefix-notation operators lack operands."""
        stack = 0
        for item in reversed(domain):
            if item in ("&", "|"):
                if stack < 2:
                    return True
                stack -= 1
            elif item == "!":
                if stack < 1:
                    return True
            else:
                stack += 1
        return False

    def validate_fields(self, model, names, default=None):
        if not names:
            names = default or []
        if not isinstance(names, list):
            raise ToolError("fields must be a list of field names")
        names = list(dict.fromkeys(names))[:MAX_FIELDS_PER_READ]
        for name in names:
            self.check_field(model, name)
        return names

    def validate_order(self, model, order, specs=None):
        """'field [asc|desc], ...' for search; for aggregate also the measure/group-by specs."""
        if not order:
            return None
        if not isinstance(order, str) or len(order) > 200:
            raise ToolError("Invalid order")
        parts = []
        for chunk in order.split(","):
            tokens = chunk.strip().split()
            if not tokens or len(tokens) > 2:
                raise ToolError(f"Invalid order {order!r}; use e.g. 'amount_total desc, name asc'")
            name = tokens[0]
            direction = tokens[1].lower() if len(tokens) == 2 else "asc"
            if direction not in ("asc", "desc"):
                raise ToolError(f"Invalid order direction {direction!r}")
            if specs is not None:
                if name not in specs:
                    raise ToolError(f"Order {name!r} must be one of the group-by or measure specs: {sorted(specs)}")
            else:
                field = self.check_field(model, name)
                if not field.store and not getattr(field, "column_type", None):
                    raise ToolError(f"Cannot sort by non-stored field {name!r}")
            parts.append(f"{name} {direction}")
        return ", ".join(parts)

    # -------------------------------------------------------------------------------- value conversion

    def to_json(self, value, field=None):
        if value is False and field is not None and field.type == "boolean":
            return False
        if value is None or value is False:
            return None
        if isinstance(value, datetime.datetime):
            if value.tzinfo is None:
                value = pytz.utc.localize(value)
            return value.astimezone(self.tz).isoformat(timespec="seconds")
        if isinstance(value, datetime.date):
            return value.isoformat()
        if isinstance(value, (bool, int, str)):
            if isinstance(value, str) and field is not None and field.type == "html":
                value = html2plaintext(value)
            if isinstance(value, str) and len(value) > MAX_TEXT_VALUE:
                return value[:MAX_TEXT_VALUE] + "…"
            return value
        if isinstance(value, float):
            return round(value, 6)
        if hasattr(value, "_name") and hasattr(value, "ids"):  # recordset (from _read_group)
            if len(value) <= 1:
                if not value:
                    return None
                return [value.id, self.safe_display_name(value)]
            return [[r.id, self.safe_display_name(r)] for r in value[:MAX_X2MANY_IDS]]
        if isinstance(value, (list, tuple)):
            if field is not None and field.type == "many2one" and len(value) == 2:
                return [value[0], value[1]]
            if field is not None and field.type in ("one2many", "many2many"):
                return {"ids": list(value[:MAX_X2MANY_IDS]), "count": len(value)}
            return [self.to_json(v) for v in value[:MAX_X2MANY_IDS]]
        if isinstance(value, dict):
            return {str(k): self.to_json(v) for k, v in list(value.items())[:50]}
        return str(value)[:MAX_TEXT_VALUE]

    @staticmethod
    def safe_display_name(record):
        try:
            return record.display_name
        except AccessError:
            return f"#{record.id}"

    # -------------------------------------------------------------------------------- tools

    def today(self):
        env = self.env
        now_utc = datetime.datetime.now(pytz.utc)
        now_local = now_utc.astimezone(self.tz)
        today = now_local.date()
        month_start = today.replace(day=1)
        quarter_start = today.replace(month=3 * ((today.month - 1) // 3) + 1, day=1)
        year_start = today.replace(month=1, day=1)
        last_month_end = month_start - datetime.timedelta(days=1)
        last_month_start = last_month_end.replace(day=1)
        week_start = today - datetime.timedelta(days=today.weekday())
        quarter_end = (quarter_start + datetime.timedelta(days=95)).replace(day=1) - datetime.timedelta(days=1)
        last_quarter_end = quarter_start - datetime.timedelta(days=1)
        last_quarter_start = last_quarter_end.replace(month=last_quarter_end.month - 2, day=1)
        last_year_start = year_start.replace(year=year_start.year - 1)

        def utc(date):
            """Start of a local day as a UTC datetime string, for datetime fields (stored in UTC)."""
            local = self.tz.localize(datetime.datetime.combine(date, datetime.time.min))
            return odoo_fields.Datetime.to_string(local.astimezone(pytz.utc).replace(tzinfo=None))

        tomorrow = today + datetime.timedelta(days=1)
        company = env.company
        return {
            "timezone": self.tz.zone,
            "now_local": now_local.isoformat(timespec="seconds"),
            "today": today.isoformat(),
            "weekday": today.strftime("%A"),
            "periods_for_date_fields": {
                "this_week": [week_start.isoformat(), today.isoformat()],
                "last_week": [(week_start - datetime.timedelta(days=7)).isoformat(),
                              (week_start - datetime.timedelta(days=1)).isoformat()],
                "this_month": [month_start.isoformat(), today.isoformat()],
                "last_month": [last_month_start.isoformat(), last_month_end.isoformat()],
                "this_quarter": [quarter_start.isoformat(), today.isoformat()],
                "this_quarter_whole": [quarter_start.isoformat(), quarter_end.isoformat()],
                "last_quarter": [last_quarter_start.isoformat(), last_quarter_end.isoformat()],
                "this_year": [year_start.isoformat(), today.isoformat()],
                "last_year": [last_year_start.isoformat(), (year_start - datetime.timedelta(days=1)).isoformat()],
            },
            "utc_bounds_for_datetime_fields": {
                "_note": "datetime fields are stored in UTC: filter with field >= start and field < end",
                "today": [utc(today), utc(tomorrow)],
                "this_week": [utc(week_start), utc(tomorrow)],
                "this_month": [utc(month_start), utc(tomorrow)],
                "last_month": [utc(last_month_start), utc(month_start)],
                "this_quarter": [utc(quarter_start), utc(tomorrow)],
                "this_year": [utc(year_start), utc(tomorrow)],
            },
            "current_company": {"id": company.id, "name": company.name, "currency": company.currency_id.name},
            "allowed_companies": [
                {"id": c.id, "name": c.name, "currency": c.currency_id.name} for c in env.companies
            ],
            "user": {"id": env.user.id, "name": env.user.name, "lang": env.context.get("lang") or env.user.lang},
        }

    def list_models(self, query=None):
        query = (query or "").strip().lower()[:100]
        IrModel = self.env["ir.model"].sudo()  # names only; access is checked per model below
        domain = [("transient", "=", False)]
        words = [w for w in re.split(r"[\s,]+", query) if w][:5]
        for word in words:
            domain += ["|", "|", ("model", "ilike", word), ("name", "ilike", word), ("info", "ilike", word)]
        result = []
        for rec in IrModel.search(domain, order="model"):
            if len(result) >= MAX_MODELS_LISTED:
                break
            if not self.model_allowed(rec.model):
                continue
            item = {"model": rec.model, "name": rec.name}
            if rec.model.startswith("x_") or rec.state == "manual":
                item["custom"] = True
            info = (rec.info or "").strip()
            if info and info != rec.name:
                item["description"] = info[:160]
            result.append(item)
        return {"models": result, "truncated": len(result) >= MAX_MODELS_LISTED,
                "hint": "" if result else "No match; try a shorter or different word, or no query."}

    def get_fields(self, model, query=None):
        Model = self.check_model(model)
        query = (query or "").strip().lower()
        descriptions = Model.fields_get(attributes=["string", "type", "relation", "selection", "store", "help"])
        readable = self.readable_fields(model)
        out = {}
        for name, field in readable.items():
            desc = descriptions.get(name, {})
            label = desc.get("string") or name
            if query and query not in name.lower() and query not in str(label).lower():
                continue
            item = {"label": label, "type": field.type}
            if field.relational:
                item["relation"] = field.comodel_name
            if desc.get("selection"):
                item["selection"] = [[k, v] for k, v in desc["selection"]][:30]
            if not field.store:
                item["stored"] = False  # cannot be grouped or summed; searching may still work
            agg = field_aggregator(field)
            if field.store and field.type in NUMERIC_TYPES and agg:
                item["aggregator"] = agg
            if field.type == "monetary":
                item["currency_field"] = getattr(field, "currency_field", None) or "currency_id"
            help_text = desc.get("help")
            if help_text:
                item["help"] = str(help_text)[:160]
            out[name] = item
        return {"model": model, "fields": out}

    def search_records(self, model, domain=None, fields=None, order=None, limit=None):
        Model = self.check_model(model)
        domain = self.validate_domain(model, domain)
        default = [f for f in ("display_name",) if f in self.readable_fields(model)]
        fnames = self.validate_fields(model, fields, default=default)
        order = self.validate_order(model, order)
        try:
            limit = int(limit or DEFAULT_SEARCH_LIMIT)
        except (TypeError, ValueError):
            limit = DEFAULT_SEARCH_LIMIT
        limit = max(1, min(limit, MAX_SEARCH_LIMIT))
        records = Model.search(domain, order=order, limit=limit)
        total = Model.search_count(domain) if len(records) == limit else len(records)
        rows = records.read(fnames) if fnames else [{"id": r.id} for r in records]
        readable = self.readable_fields(model)
        out_rows = []
        for row in rows:
            out = {"id": row["id"]}
            for name in fnames:
                out[name] = self.to_json(row.get(name), readable.get(name))
            out_rows.append(out)
        result = {"model": model, "domain": domain, "count": total, "returned": len(out_rows),
                  "records": out_rows}
        if total > len(out_rows):
            result["truncated"] = True
            result["note"] = (f"Only {len(out_rows)} of {total} records returned. "
                              "Use aggregate or count_records for totals.")
        self.add_access_note(result, model)
        return self.cap(result, "records")

    def count_records(self, model, domain=None):
        Model = self.check_model(model)
        domain = self.validate_domain(model, domain)
        return self.add_access_note({"model": model, "domain": domain, "count": Model.search_count(domain)}, model)

    def aggregate(self, model, domain=None, groupby=None, measures=None, order=None, limit=None):
        Model = self.check_model(model)
        domain = self.validate_domain(model, domain)
        groupby = groupby or []
        measures = measures or ["__count"]
        if isinstance(groupby, str):
            groupby = [groupby]
        if isinstance(measures, str):
            measures = [measures]
        if not isinstance(groupby, list) or not isinstance(measures, list):
            raise ToolError("groupby and measures must be lists")
        if len(groupby) > 3 or len(measures) > 8:
            raise ToolError("At most 3 group-bys and 8 measures")
        clean_groupby = []
        for spec in groupby:
            if not isinstance(spec, str):
                raise ToolError(f"Invalid group-by {spec!r}")
            fname, _sep, gran = spec.partition(":")
            if fname == "id" and MAJOR < 17:
                # 16's read_group writes an ambiguous ORDER BY "id" for this (PostgreSQL error)
                raise ToolError("Cannot group by 'id' on this Odoo version; use search_records to list records")
            field = self.check_field(model, fname)
            if not field.store or field.type in ("text", "html", "one2many", "binary", "json", "properties"):
                raise ToolError(f"Cannot group by {fname!r} (not a stored, groupable field)")
            if gran:
                if field.type not in ("date", "datetime"):
                    raise ToolError(f"Granularity ':{gran}' only applies to date/datetime fields")
                if gran not in GRANULARITIES:
                    raise ToolError(f"Granularity must be one of {sorted(GRANULARITIES)}")
            clean_groupby.append(spec)
        clean_measures = []
        for spec in measures:
            if spec == "__count":
                clean_measures.append(spec)
                continue
            if not isinstance(spec, str) or ":" not in spec:
                raise ToolError(f"Invalid measure {spec!r}; use 'field:sum' (or avg, min, max, count, "
                                f"count_distinct) or '__count'")
            fname, _sep, func = spec.partition(":")
            if func not in AGGREGATES:
                raise ToolError(f"Aggregate must be one of {sorted(AGGREGATES)}")
            field = self.check_field(model, fname) if fname != "id" else Model._fields["id"]
            if not field.store:
                raise ToolError(f"Cannot aggregate non-stored field {fname!r}")
            if func in ("sum", "avg") and field.type not in NUMERIC_TYPES:
                raise ToolError(f"{func} needs a numeric field; {fname!r} is {field.type}")
            clean_measures.append(spec)
        order = self.validate_order(model, order, specs=set(clean_groupby) | set(clean_measures))
        if not order and clean_groupby and clean_measures:
            first = clean_measures[0]
            order = f"{first} desc"
        try:
            limit = int(limit or MAX_GROUPS)
        except (TypeError, ValueError):
            limit = MAX_GROUPS
        limit = max(1, min(limit, MAX_GROUPS))
        rows = read_group(Model, domain, clean_groupby, clean_measures, order=order,
                          limit=limit if clean_groupby else None)
        readable = self.readable_fields(model)
        groups = []
        for row in rows:
            group = {}
            for spec, value in zip(clean_groupby, row[:len(clean_groupby)]):
                group[spec] = self.to_json(value, readable.get(spec.split(":")[0]) if ":" not in spec else None)
                if group[spec] is None:
                    group[spec] = None
            for spec, value in zip(clean_measures, row[len(clean_groupby):]):
                group[spec] = self.to_json(value) if value is not False else 0
            groups.append(group)
        result = {"model": model, "domain": domain, "groupby": clean_groupby, "measures": clean_measures,
                  "groups": groups}
        if clean_groupby and len(groups) >= limit:
            result["truncated"] = True
            result["note"] = f"Only the first {limit} groups are shown."
        currency_note = self._currency_note(Model, clean_measures, clean_groupby, domain)
        if currency_note:
            result["currency_note"] = currency_note
        self.add_access_note(result, model)
        return self.cap(result, "groups")

    def add_access_note(self, result, model):
        note = self.access_note(model)
        if note:
            result["access_note"] = note
        return result

    def _currency_note(self, Model, measures, groupby, domain):
        """Warn when summing monetary fields over records in several currencies."""
        monetary = [m for m in measures if m != "__count" and
                    Model._fields.get(m.split(":")[0]) is not None and
                    Model._fields[m.split(":")[0]].type == "monetary"]
        if not monetary:
            return None
        field = Model._fields[monetary[0].split(":")[0]]
        cfield = getattr(field, "currency_field", None) or "currency_id"
        if not cfield or cfield not in Model._fields or not Model._fields[cfield].store:
            if len(self.env.companies.mapped("currency_id")) > 1:
                return ("Amounts are in each record's company currency and the allowed companies use different "
                        "currencies: group by company_id before adding them up.")
            return None
        if any(g.split(":")[0] == cfield for g in groupby):
            return None
        try:
            currencies = read_group(Model, domain, [cfield], ["__count"], limit=5)
        except Exception:  # noqa: BLE001 - best effort only
            return None
        names = [self.safe_display_name(c[0]) for c in currencies if c[0]]
        if len(names) > 1:
            return (f"These records use several currencies ({', '.join(names)}); {cfield} differs, so a plain sum "
                    f"mixes currencies. Group by {cfield} (or use a company-currency field such as *_signed).")
        if names:
            return f"Amounts are in {names[0]}."
        return None

    def get_record(self, model, id, fields=None):  # noqa: A002 - tool argument name
        Model = self.check_model(model)
        try:
            rid = int(id)
        except (TypeError, ValueError):
            raise ToolError("id must be an integer") from None
        readable = self.readable_fields(model)
        if not fields:
            fields = [n for n, f in readable.items()
                      if f.type not in ("one2many", "html", "text") and not n.startswith("__")
                      and n not in ("message_ids", "activity_ids", "website_message_ids")][:MAX_FIELDS_PER_READ]
        fnames = self.validate_fields(model, fields)
        record = Model.browse(rid)
        if not record.exists():
            raise ToolError(f"{model} record {rid} does not exist")
        row = record.read(fnames)[0]
        return self.cap({"model": model, "id": rid,
                         "record": {n: self.to_json(row.get(n), readable.get(n)) for n in fnames}}, None)

    # -------------------------------------------------------------------------------- dispatch

    def cap(self, result, list_key):
        text = json.dumps(result, default=str)
        if len(text) <= MAX_RESULT_CHARS:
            return result
        if list_key and result.get(list_key):
            items = result[list_key]
            while items and len(json.dumps(result, default=str)) > MAX_RESULT_CHARS:
                del items[max(1, len(items) * 3 // 4):]
                if len(items) == 1:
                    break
            result["truncated"] = True
            result["note"] = (result.get("note", "") + " Result was too large and was cut; ask for fewer fields "
                              "or use aggregate.").strip()
        return result

    TOOLS = ("today", "list_models", "get_fields", "search_records", "count_records", "aggregate", "get_record")

    def call(self, name, arguments):
        """Run one tool. Returns (result dict, step dict). Never raises for model mistakes or access errors."""
        step = {"tool": name, "model": None, "domain": None, "summary": ""}
        if name not in self.TOOLS:
            return {"error": f"Unknown tool {name!r}"}, dict(step, summary="Unknown tool")
        if not isinstance(arguments, dict):
            arguments = {}
        allowed_args = {
            "today": set(), "list_models": {"query"}, "get_fields": {"model", "query"},
            "search_records": {"model", "domain", "fields", "order", "limit"},
            "count_records": {"model", "domain"},
            "aggregate": {"model", "domain", "groupby", "measures", "order", "limit"},
            "get_record": {"model", "id", "fields"},
        }[name]
        kwargs = {k: v for k, v in arguments.items() if k in allowed_args and v is not None}
        step["model"] = kwargs.get("model") if isinstance(kwargs.get("model"), str) else None
        cr = self.env.cr
        try:
            with cr.savepoint():
                result = getattr(self, name)(**kwargs)
                # read-only: anything the ORM may have computed and flushed is discarded with the savepoint
                self.env.flush_all()
                raise _Rollback(result)
        except _Rollback as rollback:
            result = rollback.result
        except ToolError as e:
            return {"error": str(e)}, dict(step, summary=f"Rejected: {e}"[:300])
        except (AccessError, MissingError) as e:
            _logger.info("Odoo Go AI: access refused for uid %s on %s: %s", self.env.uid, name, e)
            return {"error": "Access denied: you are not allowed to read this data."}, \
                dict(step, summary="Access denied")
        except (UserError, ValidationError, ValueError, KeyError, TypeError) as e:
            return {"error": f"Invalid request: {e}"[:500]}, dict(step, summary=f"Error: {e}"[:300])
        except Exception as e:  # noqa: BLE001 - e.g. SQL errors from a bad group-by; the savepoint rolled back
            _logger.warning("Odoo Go AI tool %s failed", name, exc_info=True)
            return {"error": f"The query failed: {type(e).__name__}"}, dict(step, summary="Query failed")
        finally:
            self.env.invalidate_all()
        step["domain"] = result.get("domain") if isinstance(result, dict) else None
        step["summary"] = self.summarize(name, kwargs, result)
        return result, step

    def summarize(self, name, kwargs, result):
        if name == "today":
            return f"Today is {result['today']} ({result['timezone']})"
        if name == "list_models":
            q = kwargs.get("query")
            return f"Found {len(result['models'])} models" + (f" matching '{q}'" if q else "")
        if name == "get_fields":
            return f"Looked up {len(result['fields'])} fields of {result['model']}"
        if name == "search_records":
            return f"Read {result['returned']} of {result['count']} {result['model']} records"
        if name == "count_records":
            return f"Counted {result['count']} {result['model']} records"
        if name == "aggregate":
            measures = ", ".join(result["measures"])
            by = f" by {', '.join(result['groupby'])}" if result["groupby"] else ""
            return f"Computed {measures} on {result['model']}{by} ({len(result['groups'])} group(s))"
        if name == "get_record":
            return f"Read {result['model']} #{result['id']}"
        return name


class _Rollback(Exception):
    def __init__(self, result):
        super().__init__()
        self.result = result


# ----------------------------------------------------------------------------------------------------------------
# OpenAI function definitions (Responses API format: {"type": "function", name, description, parameters})
# ----------------------------------------------------------------------------------------------------------------

_DOMAIN_SCHEMA = {
    "type": "array",
    "description": (
        "Odoo search domain as JSON: a list of [field, operator, value] terms, implicitly AND-ed, optionally with "
        "prefix operators '|', '&', '!'. Operators: = != > >= < <= in 'not in' ilike 'not ilike' like child_of. "
        "Fields may be dotted paths (partner_id.country_id.code). Values: strings, numbers, true/false, null, or a "
        "list for in/'not in'. Dates as 'YYYY-MM-DD'; datetimes as 'YYYY-MM-DD HH:MM:SS' in UTC. "
        "Example: [[\"move_type\",\"in\",[\"out_invoice\",\"out_refund\"]],[\"state\",\"=\",\"posted\"]]"),
    "items": {},
}

TOOL_DEFINITIONS = [
    {
        "type": "function", "name": "today",
        "description": "Current date/time and the ready-made date ranges. These are already in the Context section "
                       "of the instructions, so you normally do not need this tool.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "type": "function", "name": "list_models",
        "description": "Find Odoo models (tables) the user can read, by keyword in the technical name or label, "
                       "including custom and Studio models (x_...). Call with no query to list everything.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "Keyword(s), e.g. 'invoice', 'timesheet', 'inspection'"},
        }, "additionalProperties": False},
    },
    {
        "type": "function", "name": "get_fields",
        "description": "Fields of a model the user can read: label, type, relation, selection values, whether "
                       "stored (only stored fields can be grouped/summed) and the default aggregator.",
        "parameters": {"type": "object", "properties": {
            "model": {"type": "string", "description": "Technical model name, e.g. account.move"},
            "query": {"type": "string", "description": "Optional keyword to filter fields by name or label"},
        }, "required": ["model"], "additionalProperties": False},
    },
    {
        "type": "function", "name": "search_records",
        "description": "List records matching a domain (max 200). Returns the total count too. Never add up "
                       "amounts from this list for totals: use aggregate.",
        "parameters": {"type": "object", "properties": {
            "model": {"type": "string"},
            "domain": _DOMAIN_SCHEMA,
            "fields": {"type": "array", "items": {"type": "string"},
                       "description": "Field names to return (default: display_name)"},
            "order": {"type": "string", "description": "e.g. 'amount_total desc, date_order desc'"},
            "limit": {"type": "integer", "description": "1-200, default 50"},
        }, "required": ["model"], "additionalProperties": False},
    },
    {
        "type": "function", "name": "count_records",
        "description": "Count records matching a domain.",
        "parameters": {"type": "object", "properties": {
            "model": {"type": "string"},
            "domain": _DOMAIN_SCHEMA,
        }, "required": ["model"], "additionalProperties": False},
    },
    {
        "type": "function", "name": "aggregate",
        "description": "Totals computed by the database (SQL GROUP BY) over ALL matching records: sums, averages, "
                       "min/max, counts, optionally grouped. Use this for every total, average or ranking.",
        "parameters": {"type": "object", "properties": {
            "model": {"type": "string"},
            "domain": _DOMAIN_SCHEMA,
            "groupby": {"type": "array", "items": {"type": "string"},
                        "description": "Up to 3 stored fields; dates/datetimes may take a granularity: "
                                       "'invoice_date:month' (day, week, month, quarter, year). Empty = one total."},
            "measures": {"type": "array", "items": {"type": "string"},
                         "description": "'field:sum', 'field:avg', 'field:min', 'field:max', 'field:count_distinct',"
                                        " or '__count' (number of records). Default ['__count']."},
            "order": {"type": "string",
                      "description": "Order groups by a measure or group-by spec, e.g. 'amount_total:sum desc'"},
            "limit": {"type": "integer", "description": "Max groups (1-200)"},
        }, "required": ["model"], "additionalProperties": False},
    },
    {
        "type": "function", "name": "get_record",
        "description": "Read one record by id (all readable simple fields by default, or the fields given).",
        "parameters": {"type": "object", "properties": {
            "model": {"type": "string"},
            "id": {"type": "integer"},
            "fields": {"type": "array", "items": {"type": "string"}},
        }, "required": ["model", "id"], "additionalProperties": False},
    },
]

FINAL_ANSWER_TOOL = {
    "type": "function", "name": "final_answer",
    "description": "Give the final answer to the user. Call this exactly once, when you are done.",
    "parameters": {"type": "object", "properties": {
        "answer": {"type": "string",
                   "description": "The answer in Markdown, in the user's language, short and direct, stating the "
                                  "period, filters and states used and any assumption."},
        "facts": {"type": "array", "description": "Key figures, each traceable to a domain (max 8).", "items": {
            "type": "object", "properties": {
                "label": {"type": "string"}, "value": {"type": "string",
                                                       "description": "Formatted, with currency/unit"},
                "model": {"type": "string"}, "domain": _DOMAIN_SCHEMA,
                "measure": {"type": "string", "description": "e.g. amount_untaxed_signed:sum or __count"},
            }, "required": ["label", "value", "model", "domain"]}},
        "records": {"type": "array", "description": "Specific records worth opening (max 20).", "items": {
            "type": "object", "properties": {"model": {"type": "string"}, "id": {"type": "integer"}},
            "required": ["model", "id"]}},
        "open": {"type": "array", "description": "Lists the user can open (max 5), e.g. 'Overdue invoices'.",
                 "items": {"type": "object", "properties": {
                     "label": {"type": "string"}, "model": {"type": "string"}, "domain": _DOMAIN_SCHEMA,
                 }, "required": ["label", "model", "domain"]}},
    }, "required": ["answer"]},
}
