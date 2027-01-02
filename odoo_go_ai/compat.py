# Part of Odoo Go AI. See LICENSE file for full copyright and licensing details.
"""Differences between the Odoo versions this one source tree supports (16.0, 17.0, 18.0, 19.0, 20.0 and saas-20.x).

- Odoo 17 rewrote ``Model._read_group(domain, groupby, aggregates, having, offset, limit, order)``: it returns one
  tuple per group (group values as records/dates, then the aggregates). 16's ``_read_group`` is the old
  ``read_group`` (dicts, ``fields`` as ``"name:func(field)"``, labels for dates): use ``read_group`` below.
- 16 views use ``attrs``/``states`` (17+ reject them), so the 16.0 release branch gets the XML files in
  ``odoo-addons/series-16.0/`` on top.

- ``odoo.release.version_info[0]`` is an int on stable series (17, 18, 19, 20) but a string on SaaS series
  (``'saas~20'`` on saas-20.1, the versions Odoo Online runs): always compare ``MAJOR``, never version_info[0].
- Odoo 20 replaced ``ir.model.access`` (ACLs) and ``ir.rule`` (record rules) with one model, ``ir.access``
  (group + operation subset of "crud" + optional domain; no group = global restriction). A manifest cannot load
  files conditionally, so access is written by ``setup_access`` from a ``<function>`` in the module's data.
- Odoo 20 removed ``ir.config_parameter.get_param/set_param`` (typed ``get_str``/``set_str``, ``get_bool``, ...):
  use ``get_param``/``set_param`` below.
"""
import datetime

from odoo.release import version_info

MAJOR = int(str(version_info[0]).split("~")[-1])
HAS_IR_ACCESS = MAJOR >= 20


def setup_access(env, module, accesses):
    """Create/update the module's access records for the running version, with XML ids owned by ``module`` (so
    they are updated on upgrade and removed on uninstall).

    ``accesses``: list of dicts ``{"id", "name", "model", "group" (xmlid, or None for a global restriction),
    "operation" (subset of "crud"), "domain" (optional), "legacy_rule_id" (optional)}``.
    17-19: each entry with a group becomes an ACL (xmlid ``id``); entries with ``legacy_rule_id`` also become a group
    record rule (``domain``, or all records when there is none) and entries without a group a global record rule.
    20+: each entry becomes one ``ir.access`` record (xmlid ``id``)."""
    IrModel = env["ir.model"]
    if HAS_IR_ACCESS:
        data = []
        for a in accesses:
            values = {
                "name": a["name"], "model_id": IrModel._get_id(a["model"]),
                "group_id": env.ref(a["group"]).id if a.get("group") else False,
                "operation": a["operation"], "domain": a.get("domain") or False,
            }
            data.append({"xml_id": f"{module}.{a['id']}", "values": values, "noupdate": False})
        env["ir.access"].sudo()._load_records(data, update=True)
        return
    acls, rules = [], []
    for a in accesses:
        op = a["operation"]
        perms = {"perm_read": "r" in op, "perm_write": "u" in op, "perm_create": "c" in op, "perm_unlink": "d" in op}
        model_id = IrModel._get_id(a["model"])
        group_id = env.ref(a["group"]).id if a.get("group") else False
        if group_id:
            acls.append({"xml_id": f"{module}.{a['id']}", "noupdate": False,
                         "values": dict(perms, name=a["name"], model_id=model_id, group_id=group_id)})
        if a.get("legacy_rule_id") or not group_id:
            values = dict(perms, name=a["name"], model_id=model_id, domain_force=a.get("domain") or "[(1, '=', 1)]")
            if group_id:
                values["groups"] = [(6, 0, [group_id])]
            rules.append({"xml_id": f"{module}.{a.get('legacy_rule_id') or a['id']}", "values": values,
                          "noupdate": False})
    if acls:
        env["ir.model.access"].sudo()._load_records(acls, update=True)
    if rules:
        env["ir.rule"].sudo()._load_records(rules, update=True)


def get_param(icp, key, default=False):
    """``ir.config_parameter.get_param`` on 17-19; 20 removed it (typed ``get_str``/``get_bool``/``get_int``, which
    return ``default`` for an unset key). Values are strings, as before."""
    if hasattr(icp, "get_str"):
        return icp.get_str(key, default)
    return icp.get_param(key, default)


def set_param(icp, key, value):
    """``ir.config_parameter.set_param``; on 20 ``set_str`` (False/None unsets the key)."""
    if hasattr(icp, "set_str"):
        return icp.set_str(key, value)
    return icp.set_param(key, value)


def read_group(Model, domain, groupby, aggregates, order=None, limit=None):
    """``Model._read_group`` with the 17+ signature and result on every version: a list of tuples, one per group,
    with the group-by values first (many2one/many2many as records, dates as the first day of the period, datetimes
    as the period start in UTC) and then the ``aggregates`` (``"field:func"`` or ``"__count"``).
    Applies record rules like 17's ``_read_group`` (16's ``read_group`` also checks the read ACL)."""
    if MAJOR >= 17:
        return Model._read_group(domain, groupby, aggregates, order=order, limit=limit)
    # 16: fields "m<i>:func(field)" (aliases keep the same field twice apart), "__count" from lazy=False. 16 cannot
    # order by "__count", so ordering by it reads the count again as "__cnt:count(id)" - unless "id" is grouped
    # (16 then skips that aggregate, and every group counts 1 anyway: the term is dropped).
    fields, alias = [], {"__count": "__count"}
    for i, spec in enumerate(aggregates):
        if spec == "__count":
            continue
        fname, _sep, func = spec.partition(":")
        alias[spec] = "m%d" % i
        fields.append("%s:%s(%s)" % (alias[spec], func, fname))
    order16 = None
    if order:
        parts = []
        for chunk in order.split(","):
            tokens = chunk.split()
            if tokens[0] == "__count":
                if "id" in groupby:
                    continue
                if "__cnt:count(id)" not in fields:
                    fields.append("__cnt:count(id)")
                tokens[0] = "__cnt"
            else:
                tokens[0] = alias.get(tokens[0], tokens[0])
            parts.append(" ".join(tokens))
        order16 = ", ".join(parts)
    rows = Model.read_group(domain, fields, list(groupby), limit=limit, orderby=order16 or False, lazy=False)
    out = []
    for row in rows:
        values = []
        for spec in groupby:
            fname = spec.split(":")[0]
            field = Model._fields[fname]
            value = row.get(spec)
            if field.type in ("date", "datetime"):
                start = (row.get("__range") or {}).get(spec, {}).get("from") if value else None
                if not start:
                    value = False
                elif field.type == "date":
                    value = datetime.date.fromisoformat(start[:10])
                else:
                    value = datetime.datetime.strptime(start[:19], "%Y-%m-%d %H:%M:%S")
            elif field.type in ("many2one", "many2many"):
                rid = value[0] if isinstance(value, (list, tuple)) else value
                value = Model.env[field.comodel_name].browse(rid) if rid else Model.env[field.comodel_name]
            values.append(value)
        for spec in aggregates:
            values.append(row.get(alias[spec]))
        out.append(tuple(values))
    return out
