# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
"""Differences between the Odoo versions this one source tree supports (16.0, 17.0, 18.0, 19.0, 20.0 and saas-20.x).

- Odoo 16 calls Discuss channels ``mail.channel`` (members ``mail.channel.member``); 17 renamed them
  ``discuss.channel`` / ``discuss.channel.member``: use ``CHANNEL_MODEL`` / ``CHANNEL_MEMBER_MODEL``. 16's channel
  ``_notify_get_recipients`` returns only @mentioned partners (17+ also return chat/group members as ``web_push``
  recipients), and 16 members have no ``mute_until_dt`` / ``custom_notifications``. 16 views use ``attrs``/``states``
  (17+ reject them), so the 16.0 release branch gets the XML files in ``odoo-addons/series-16.0/`` on top.

- ``odoo.release.version_info[0]`` is an int on stable series (17, 18, 19, 20) but a string on SaaS series
  (``'saas~20'`` on saas-20.1, the versions Odoo Online runs): always compare ``MAJOR``, never version_info[0].
- Odoo 20 replaced ``ir.model.access`` (ACLs) and ``ir.rule`` (record rules) with one model, ``ir.access``
  (group + operation subset of "crud" + optional domain; no group = global restriction). A manifest cannot load
  files conditionally, so access is written by ``setup_access`` from a ``<function>`` in the module's data.
- Odoo 20 removed ``ir.config_parameter.get_param/set_param`` (typed ``get_str``/``set_str``, ``get_bool``, ...):
  use ``get_param``/``set_param`` below.
- HTTP sessions (sign-in handoff, ``new_login_session``): 16-19 keep them in ``odoo.http`` (a module):
  ``odoo.http.root.session_store``, ``odoo.http.get_default_session()`` and the methods ``Session.finalize(env)`` /
  ``Session.logout()``. Odoo 20 and saas-20.x turned ``odoo.http`` into a package: ``odoo.http.session`` has
  ``session_store()``, ``get_default_session()`` and the *functions* ``finalize(session, env)`` (which also calls the
  new ``res.users._after_session_login`` hook) and ``logout(session)``; the Session object has no methods any more.
  ``finalize`` is the same in every version: it pops ``pre_login``/``pre_uid``, stores db, login, uid, the user's
  context and ``session_token = user._compute_session_token(sid)``, and sets ``should_rotate``, so the end of the
  request gives the session a brand-new sid and recomputes the token (hard rotation; 19+ also know a "soft" one).
  The token hashes the user's id, login, password and active flag with ``database.secret`` (plus whatever
  ``_get_session_token_fields`` overrides add, e.g. passkeys), so a password change, deactivation or a new secret invalidates the
  session in every version; logout clears and rotates only the session it is called on.
- Session device bookkeeping: 16/17 have none; 18-19 log devices (``res.device.log``) on the first ``auth='user'``
  request of a session; 20 also keeps ``_devices`` in the session (``_device_salt`` in the default session) and,
  only when ``base.session_check_device`` is on, trusts the first device that uses it. A fresh default session is
  therefore all that is needed for the device that exchanges the code to become the session's first device.
"""
import importlib

from odoo.release import version_info

MAJOR = int(str(version_info[0]).split("~")[-1])
HAS_IR_ACCESS = MAJOR >= 20
CHANNEL_MODEL = "discuss.channel" if MAJOR >= 17 else "mail.channel"
CHANNEL_MEMBER_MODEL = CHANNEL_MODEL + ".member"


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


# ---------------------------------------------------------------------------------------------------------------
# HTTP sessions (sign-in handoff, docs/DESIGN.md §12.1)
# ---------------------------------------------------------------------------------------------------------------
def _http_session_module():
    """``odoo.http.session`` on 20+ (looked up at call time: tests may patch its store)."""
    return importlib.import_module("odoo.http.session")


def session_store():
    if MAJOR >= 20:
        return _http_session_module().session_store()
    from odoo import http
    return http.root.session_store


def get_default_session():
    if MAJOR >= 20:
        return _http_session_module().get_default_session()
    from odoo import http
    return http.get_default_session()


def finalize_session(session, env):
    """Turn a pre-session (``pre_login``/``pre_uid`` set) into a logged-in session, exactly as Odoo does after a
    successful password/OAuth/passkey check (and after the 2FA step)."""
    if MAJOR >= 20:
        _http_session_module().finalize(session, env)
    else:
        session.finalize(env)


def new_login_session(request, user):
    """Give ``request`` a brand-new HTTP session signed in as ``user`` - the same steps as Odoo's own login
    (``Session.authenticate`` minus the credential check, which the browser sign-in already did, including 2FA):

    1. a new session object from the session store, with the default content (17-19 ``get_default_session``; 20 adds
       the device salt), the request's database and language - whatever cookie the request came with is left alone
       (its session file is neither modified nor deleted);
    2. ``pre_login``/``pre_uid`` + ``finalize`` (db, login, uid, context, ``session_token``, ``should_rotate``;
       20: ``_after_session_login``);
    3. ``res.users._update_last_login`` (the "latest authentication" log entry Odoo's login writes);
    4. the request environment switches to the user, so the end of the request rotates the session (new sid,
       token recomputed for it), saves it in the store and sends ``Set-Cookie: session_id``.
    """
    store = session_store()
    old = request.session
    session = store.new()
    for key, value in get_default_session().items():
        session.setdefault(key, value)
    lang = (old.context or {}).get("lang") or request.default_lang()
    session.context = dict(session.context or {}, lang=lang)
    session.db = request.db
    session.debug = ""
    request.session = session
    session["pre_login"] = user.login
    session["pre_uid"] = user.id
    finalize_session(session, request.env)
    user.with_user(user).sudo()._update_last_login()
    request.update_env(user=user.id)
    return session


def get_or_create_chat(env, partner_ids):
    """The direct-message channel between the current user and ``partner_ids`` (created if needed), as the current
    user. 16: ``mail.channel.channel_get`` (returns the channel_info dict); 17/18: ``discuss.channel.channel_get``;
    19+: ``_get_or_create_chat`` (19 also takes ``pin``)."""
    Channel = env[CHANNEL_MODEL]
    if hasattr(Channel, "_get_or_create_chat"):
        return Channel._get_or_create_chat(partner_ids)
    chat = Channel.channel_get(list(partner_ids))
    if isinstance(chat, dict):  # 16
        chat = Channel.browse(chat["id"])
    return chat


def group_users(group):
    """All users of ``group`` (incl. through implied groups where the version tracks that): 20+ ``all_user_ids``,
    19 ``all_user_ids``/``user_ids``, 16-18 ``users``."""
    for name in ("all_user_ids", "user_ids", "users"):
        if name in group._fields:
            return group.mapped(name)
    return group.env["res.users"]
