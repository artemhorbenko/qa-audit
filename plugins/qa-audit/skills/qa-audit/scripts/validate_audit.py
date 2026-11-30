#!/usr/bin/env python3
"""Check a QA audit.json before it becomes a report.

Usage: python validate_audit.py audit.json [--top3]

--top3 prints the computed top-3 bugs (severity, then ICE) before the first build.

Errors (exit 1) break the report or the skill's rules; warnings (exit 0)
are worth a look. Evidence image paths are checked relative to the
audit.json folder. Standard library only.
"""
import datetime
import json
import os
import re
import urllib.parse
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

AREAS = {"flows", "forms", "links", "errors", "mobile", "browsers", "a11y", "perf", "analytics", "copy", "deploy"}
GROUPS = {"works", "looks", "health", "measure"}
SEV = ["blocker", "critical", "major", "minor", "trivial"]
LANGS = {"uk", "en"}
STATUSES = {"ok", "demo", "no"}
CHECK_ST = {"pass", "fail", "warn", "nc"}
TEST_ST = {"pass", "fail", "new", "nc", "flaky", "warn"}
SKIP_REASONS = {"rate_limited", "captcha", "needs_login", "would_submit", "engine_missing", "viewport_unavailable"}
PREV_ST = {"fixed", "partial", "open", "new", "na", "decided"}
VIA = {"opened", "api", "export", "snippet", "snapshot", "lab"}
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# query / fragment parameter names that carry credentials (compared lowercased); see credential_param
SECRET_PARAMS = {
    "key", "api_key", "apikey", "api-key", "token", "access_token", "refresh_token", "id_token", "auth_token",
    "client_secret", "secret", "password", "passwd", "pass", "pwd", "sig", "signature", "auth", "authorization",
    "sessionid", "session_id", "jwt", "bearer", "private_key", "access_key", "secret_key", "credential", "credentials",
    "x-amz-signature", "x-amz-credential", "x-amz-security-token", "x-goog-signature", "x-goog-credential",
}
SECRET_SUFFIXES = ("_token", "-token", "_secret", "-secret", "_api_key", "-api-key", "_password", "_signature")
TASK_ID = re.compile(r"^BUG-\d{2,}$")
UNSAFE_PATH = re.compile(r"(^|[\\/])\.\.([\\/]|$)")
TOKENS = re.compile(r"\{(health|qw|n|conf|passed|failed|warned|checks|crit|tests|nc)\}")
TEXT_KEYS = ["headline", "lead", "areasH", "flowsH", "matrixH", "bugsH", "nextH", "planH", "dataH"]
EVID_KINDS = {"shot", "log", "console", "network", "dom", "psi", "axe"}
# check types the bundled runner (assets/qa-tests/qa.spec.js) understands
SUITE_TYPES = {"status", "redirect", "ga4_tag", "click_event", "form_event", "form_fields", "text", "no_text",
               "ui_language", "console_clean", "no_h_scroll", "page_links", "sitemap", "axe", "meta",
               "tag_present", "robots_disallow", "consent", "error_report", "hreflang", "redirect_hop"}
# fields each check type needs; a tuple means "at least one of" (mirrors audit.schema.json)
SUITE_REQ = {
    "status": ["url"], "redirect": ["from", "to"], "redirect_hop": ["from", "to"],
    "ga4_tag": ["url", "measurementId"], "tag_present": ["url", "ids"],
    "click_event": ["url", "selector", "event"], "form_event": ["url", "form", "event"],
    "form_fields": ["url", "form"], "text": ["url", "selector", ("text", "pattern")],
    "no_text": ["url", ("text", "pattern")], "ui_language": ["url", "selector", "forbid"],
    "console_clean": ["url"], "no_h_scroll": ["url"], "page_links": ["url"], "sitemap": [],
    "axe": ["url"], "meta": ["url"], "robots_disallow": ["agent", ("disallowed", "allowed")],
    "consent": ["url", ("banner", "default")], "error_report": ["url"], "hreflang": ["url"],
}


def credential_param(url):
    """Name of the first credential-like part of a URL (query, fragment or user:password@), else None."""
    try:
        u = urllib.parse.urlsplit(str(url))
        if u.password is not None or (u.username and "@" in u.netloc):
            return "user:password@"
    except ValueError:
        return None
    for part in (u.query, u.fragment):
        for name, _ in urllib.parse.parse_qsl(part, keep_blank_values=True):
            n = name.strip().lower()
            if n in SECRET_PARAMS or n.endswith(SECRET_SUFFIXES):
                return name
    return None


def objs(parent, key, E, name=None):
    """(index, item) pairs of the list parent[key]; a wrong shape is an error, never a crash."""
    name = name or key
    v = parent.get(key) if isinstance(parent, dict) else None
    if v is None:
        return []
    if not isinstance(v, list):
        E(f"{name} must be a list")
        return []
    out = []
    for i, x in enumerate(v):
        if isinstance(x, dict):
            out.append((i, x))
        else:
            E(f"{name}[{i}] must be an object")
    return out


def obj(parent, key, E, name=None):
    """parent[key] as a dict ({} when absent); a wrong shape is an error."""
    v = parent.get(key) if isinstance(parent, dict) else None
    if v is None:
        return {}
    if not isinstance(v, dict):
        E(f"{name or key} must be an object")
        return {}
    return v


def parse_date(v):
    """A real calendar date from YYYY-MM-DD, or None (2026-02-30 is None, not a crash)."""
    if not isinstance(v, str) or not DATE.match(v):
        return None
    try:
        return datetime.date.fromisoformat(v)
    except ValueError:
        return None


def unsafe_path(p):
    """True for a path that may leave the audit folder: absolute, drive letter or a .. segment."""
    return isinstance(p, str) and (p.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", p) is not None or UNSAFE_PATH.search(p) is not None)


def key(v):
    """A hashable stand-in for an id or name of any JSON type."""
    return v if isinstance(v, (str, int, float, bool)) or v is None else json.dumps(v, sort_keys=True)


def host(u):
    try:
        return (urlsplit(str(u)).hostname or "").lower()
    except ValueError:
        return ""


def ice(o):
    if not isinstance(o, dict):
        return 0
    return o.get("I", 0) * o.get("C", 0) * o.get("E", 0) if all(isinstance(o.get(k), int) for k in "ICE") else 0


def top3(a):
    """Bug numbers (1-based) in report order: severity, then ICE, then file order."""
    bugs = a.get("bugs") if isinstance(a.get("bugs"), list) else []
    return sorted(range(1, len(bugs) + 1), key=lambda j: (rank(bugs[j - 1]), j))


def rank(o):
    if not isinstance(o, dict):
        return 9, 0
    ice = o.get("I", 0) * o.get("C", 0) * o.get("E", 0) if all(isinstance(o.get(k), int) for k in "ICE") else 0
    s = SEV.index(o["sev"]) if o.get("sev") in SEV else 9
    return s, -ice


def validate(a, base="."):
    """Errors and warnings; malformed structures become errors, never a traceback."""
    if not isinstance(a, dict):
        return ["the file is not a JSON object"], []
    try:
        json.dumps(a, allow_nan=False)
    except ValueError:  # Python reads NaN/Infinity; the page's JSON.parse cannot
        return ["the file contains NaN or Infinity: use a number or null (no data); the page cannot parse them"], []
    try:
        return _validate(a, base)
    except Exception as e:  # last resort: a shape no guard below expected
        return [f"malformed audit.json stopped the check ({type(e).__name__}: {e}); compare the structure with references/audit.schema.json"], []


def _validate(a, base="."):
    err, warn = [], []
    E, W = err.append, warn.append

    if "lang" not in a:
        W("lang is missing: the report falls back to English (en)")
    elif a.get("lang") not in LANGS:
        E(f"lang '{a.get('lang')}' is not supported: use one of {', '.join(sorted(LANGS))}")
    text = obj(a, "text", E)
    for k in TEXT_KEYS:
        if not str(text.get(k, "")).strip():
            E(f"text.{k} is missing: every section needs a heading that states its point")
    if "<" in json.dumps({k: v for k, v in text.items() if k != "testsCmd"}, ensure_ascii=False):
        W("text contains '<': HTML is shown as plain text; use [[...]] to highlight words")

    # areas
    if not isinstance(a.get("areas"), list):
        E("areas must be a list of the 11 QA areas")
    areas = [x for _, x in objs(a, "areas", E)]
    ids = [key(x.get("i")) for x in areas]
    if set(ids) != AREAS:
        W(f"areas should cover all 11 QA areas; missing: {sorted(AREAS - set(ids))}")
    if len(ids) != len(set(ids)):
        E("an area id appears twice")
    nc = 0
    for i, x in enumerate(areas):
        p = f"areas[{i}]"
        if x.get("i") not in AREAS:
            E(f"{p}.i '{x.get('i')}' is not an area id ({', '.join(sorted(AREAS))})")
        if x.get("g") not in GROUPS:
            E(f"{p}.g '{x.get('g')}' is not a group ({', '.join(sorted(GROUPS))})")
        if not x.get("k"):
            E(f"{p}.k (short name) is missing")
        s = x.get("s")
        if s is None:
            nc += 1
            if any(x.get(k) for k in ("pass", "fail", "warn")):
                E(f"{p} is not checked (s: null) but has check counts")
            continue
        if not isinstance(s, (int, float)) or not 0 <= s <= 100:
            E(f"{p}.s must be 0-100, or null when the area was not checked")
        for k in ("pass", "fail", "warn"):
            v = x.get(k, 0)
            if not isinstance(v, int) or v < 0:
                E(f"{p}.{k} must be a whole number >= 0")
        if not sum(v for v in (x.get("pass", 0), x.get("fail", 0), x.get("warn", 0)) if isinstance(v, int)):
            E(f"{p} has a score but no checks: give pass/fail/warn counts or set s to null")
    if nc and not any(s.get("status") == "no" for _, s in objs(a, "sources", lambda m: None)):
        W("some areas are not checked but no source is marked 'no': say what was missing")

    v = a.get("verdict")
    if v is not None and not isinstance(v, dict):
        E("verdict must be an object {cur, note}")
    elif v is not None and (not isinstance(v.get("cur"), int) or isinstance(v.get("cur"), bool) or not 0 <= v["cur"] <= 3):
        E("verdict.cur must be 0-3 (blocks release, fix before next deploy, fix in backlog, ready)")
    if "target" in a and not isinstance(a["target"], dict):
        E("target must be an object {url, env, deploy, date}")
    for i, r in objs(a, "route", E):
        if r.get("st") not in ("ok", "warn", "bad"):
            E(f"route[{i}].st must be ok, warn or bad")

    # bugs
    if a.get("bugs") is not None and not isinstance(a.get("bugs"), list):
        E("bugs must be a list")
    bugs = a.get("bugs") if isinstance(a.get("bugs"), list) else []
    detail = obj(a, "detail", E)
    for k in list(detail):
        if not isinstance(detail[k], dict):
            E(f"detail[\"{k}\"] must be an object")
    detail = {k: d for k, d in detail.items() if isinstance(d, dict)}
    tests = {key(t.get("id")) for _, t in objs(a, "tests", lambda m: None)}
    for i, o in enumerate(bugs):
        if not isinstance(o, dict):
            E(f"bugs[{i}] must be an object")
            continue
        oid, p = i + 1, f"bugs[{i}] (#{i + 1})"
        for k in ("I", "C", "E"):
            if not isinstance(o.get(k), int) or not 1 <= o[k] <= 10:
                E(f"{p}.{k} must be a whole number 1-10")
        if o.get("x") not in ("bug", "gap"):
            E(f"{p}.x must be bug or gap")
        if o.get("sev") not in SEV:
            E(f"{p}.sev must be one of {', '.join(SEV)}")
        if o.get("ev") not in ("obs", "hyp"):
            E(f"{p}.ev must be obs (observed) or hyp (hypothesis)")
        if o.get("l") not in AREAS:
            E(f"{p}.l '{o.get('l')}' is not an area id")
        if not o.get("t") or not o.get("ln"):
            E(f"{p} needs t (title) and ln (area label)")
        if o.get("ev") == "hyp" and o.get("sev") in ("blocker", "critical"):
            W(f"{p} is a hypothesis marked {o['sev']}: confirm it before calling it critical")
        if o.get("ev") == "hyp" and isinstance(o.get("C"), int) and o["C"] > 7:
            W(f"{p} is a hypothesis with confidence {o['C']}: confidence above 7 needs evidence")
        d = detail.get(str(oid))
        if not d:
            E(f"{p} has no detail[\"{oid}\"]: every bug needs steps, expected, actual and evidence")
            continue
        if not isinstance(d.get("steps") or [], list) or len(d.get("steps") or []) < 2:
            E(f"detail[\"{oid}\"].steps needs at least 2 steps to reproduce (a list)")
        for k in ("fix", "alt", "evid"):
            if d.get(k) is not None and not isinstance(d[k], list):
                E(f"detail[\"{oid}\"].{k} must be a list")
        for k in ("exp", "act", "effort", "risk"):
            if not str(d.get(k, "")).strip():
                E(f"detail[\"{oid}\"].{k} is missing")
        if not d.get("fix"):
            E(f"detail[\"{oid}\"].fix needs at least one step")
        ev = d.get("evid") if isinstance(d.get("evid"), list) else []
        if o.get("ev") == "obs" and not ev:
            E(f"detail[\"{oid}\"].evid is empty: an observed bug needs a screenshot or a log line")
        for j, e in enumerate(ev):
            if not isinstance(e, dict):
                E(f"detail[\"{oid}\"].evid[{j}] must be an object")
                continue
            if e.get("k") not in EVID_KINDS:
                E(f"detail[\"{oid}\"].evid[{j}].k must be one of {', '.join(sorted(EVID_KINDS))}")
            if not e.get("src") and not e.get("t"):
                E(f"detail[\"{oid}\"].evid[{j}] needs src (image) or t (log text)")
            src = e.get("src")
            if src and not isinstance(src, str):
                E(f"detail[\"{oid}\"].evid[{j}].src must be a string")
            elif src:
                if re.match(r"^(https?:|data:)", src):
                    W(f"detail[\"{oid}\"].evid[{j}].src should be a relative path next to the report (e.g. shots/01.jpg)")
                elif unsafe_path(src):
                    E(f"detail[\"{oid}\"].evid[{j}].src '{src}' leaves the audit folder (absolute or ..): keep evidence under the audit.json folder, e.g. shots/01.jpg")
                elif not os.path.exists(os.path.join(base, src)):
                    E(f"detail[\"{oid}\"].evid[{j}].src '{src}' does not exist next to audit.json")
        if d.get("test") and tests and key(d.get("test")) not in tests:
            E(f"detail[\"{oid}\"].test '{d['test']}' is not in tests")
        if not o.get("where"):
            W(f"{p} has no where (url / selector / file / plugin / setting): the agent hand-off needs a location")
        for k in ("code", "codeLang"):
            if d.get(k) is not None and not isinstance(d[k], str):
                E(f"detail[\"{oid}\"].{k} must be a string")
        if d.get("owner") is not None and not (isinstance(d["owner"], str) and d["owner"] in ("code", "admin", "decision")):
            E(f"detail[\"{oid}\"].owner must be code, admin or decision")
        if not d.get("test") and o.get("x") == "bug":
            W(f"{p} has no automated test: add one to the suite so the fix is checked after each deploy")
    for k in detail:
        if not k.isdigit() or not 1 <= int(k) <= len(bugs):
            E(f"detail[\"{k}\"] does not match any bug")

    ranked = sorted(range(1, len(bugs) + 1), key=lambda j: (rank(bugs[j - 1]), j))
    plans = obj(a, "plans", E)
    for oid in ranked[:3]:
        pl = plans.get(str(oid))
        if not isinstance(pl, dict) or not all(str(pl.get(k, "")).strip() for k in ("h", "m", "t")):
            E(f"top-3 bug #{oid} needs plans[\"{oid}\"] with h (what is broken), m (done when), t (how to verify)")
        d = detail.get(str(oid)) or {}
        for k in ("alt", "thr", "pm"):
            if not d.get(k):
                E(f"top-3 bug #{oid} needs detail.{k} (fix options, done-when threshold, pre-mortem)")

    # checklist, tests, suite
    for i, c in objs(a, "checklist", E):
        if c.get("st") not in CHECK_ST or not c.get("t"):
            E(f"checklist[{i}] needs t and st ({', '.join(sorted(CHECK_ST))})")
    seen = set()
    for i, t in objs(a, "tests", E):
        if not t.get("id") or not t.get("t"):
            E(f"tests[{i}] needs id and t")
        if key(t.get("id")) in seen:
            E(f"tests[{i}].id '{t.get('id')}' is used twice")
        seen.add(key(t.get("id")))
        if t.get("st") not in TEST_ST:
            E(f"tests[{i}].st must be one of {', '.join(sorted(TEST_ST))}")
        if t.get("area") not in AREAS:
            E(f"tests[{i}].area '{t.get('area')}' is not an area id")
        if t.get("skipReason") and t["skipReason"] not in SKIP_REASONS:
            E(f"tests[{i}].skipReason must be one of {', '.join(sorted(SKIP_REASONS))}")
    suite = a.get("suite")
    if suite is not None and not isinstance(suite, dict):
        E("suite must be an object {baseURL, checks}")
    elif suite:
        err2, warn2 = validate_suite(suite)
        err += err2
        warn += warn2
        sids = {key(c.get("id")) for _, c in objs(suite, "checks", lambda m: None)}
        for _, t in objs(a, "tests", lambda m: None):
            if key(t.get("id")) not in sids:
                E(f"tests '{t.get('id')}' has no check with that id in suite.checks")
    elif a.get("tests"):
        W("tests are listed but there is no suite: the user cannot rerun them")

    # sources and numbers
    sources = [s for _, s in objs(a, "sources", E)]
    names = {key(s.get("name")) for s in sources} | {key(s.get("id")) for s in sources if s.get("id")}
    by_ref = {key(s.get("id")): s for s in sources if s.get("id")}
    by_ref.update({key(s.get("name")): s for s in sources})
    if not sources:
        E("sources is empty: list what was used and what was missing")
    # every source field the builders join or print must be a string (a number there crashes them)
    for _i, _s in enumerate(a.get("sources") if isinstance(a.get("sources"), list) else []):
        if not isinstance(_s, dict):
            continue
        if not (isinstance(_s.get("name"), str) and _s["name"].strip()):
            E(f"sources[{_i}].name must be a non-empty string")
        for _k in ("note", "url", "period", "date", "via"):
            if _s.get(_k) is not None and not isinstance(_s[_k], str):
                E(f"sources[{_i}].{_k} must be a string")
    for i, s in enumerate(sources):
        if s.get("status") not in STATUSES:
            E(f"sources[{i}].status must be ok, demo or no")
    for i, k in objs(a, "kpis", E):
        val = str(k.get("v", ""))
        if not TOKENS.search(val) and re.search(r"\d", val):
            if not k.get("src"):
                E(f"kpis[{i}] '{val}' has a number but no src")
            elif not isinstance(k["src"], str) or k["src"] not in names:
                E(f"kpis[{i}].src '{k['src']}' is not a source id or name")
            elif by_ref.get(k["src"], {}).get("status") == "no":
                E(f"kpis[{i}] cites '{k['src']}', which is marked as not available")
    for i, q in objs(a, "answers", E):
        if not q.get("q") or not q.get("a"):
            E(f"answers[{i}] needs q and a (for a skipped question, a = the assumption taken)")
    st = a.get("stack")
    if st is not None and not (isinstance(st, list) and all(isinstance(x, str) for x in st)):
        E("stack must be a list of strings (detected CMS, plugins, analytics)")
    gl = obj(a, "glossary", E)
    for k, val in gl.items():
        if not k.strip():
            E("glossary has an empty key: every term needs a name")
        if not isinstance(val, dict):
            E(f"glossary['{k}'] must be an object {{g, d}}")
        elif not val.get("g") or not val.get("d"):
            E(f"glossary['{k}'] needs g and d")
    if not gl:
        W("glossary is empty: terms will have no tooltips")
    core_err, core_warn = validate_core(a)
    err += core_err
    warn += core_warn
    return err, warn


def audit_date(a):
    tg = a.get("target") if isinstance(a.get("target"), dict) else {}
    for v in (tg.get("audited"), tg.get("date")):
        d = parse_date(v)
        if d:
            return d
    return None


def validate_core(a):
    """Optional fields shared by the audit family (core v2): skill, launch, prev,
    decisions, attachments, next_audit, source metadata, depends, glossary aliases."""
    err, warn = [], []
    E, W = err.append, warn.append
    if "skill" in a and a["skill"] != "qa-audit":
        W(f"skill is '{a['skill']}': this file may belong to another skill of the family")
    ln = a.get("launch")
    if ln is not None:
        if not isinstance(ln, dict) or not isinstance(ln.get("candidate"), str) or not isinstance(ln.get("ready"), bool):
            E("launch needs candidate (host) and ready (true/false)")
        elif ln.get("blockers") is not None and not (isinstance(ln["blockers"], list)
                                                     and all(isinstance(x, str) for x in ln["blockers"])):
            E("launch.blockers must be a list of strings")
        elif ln["ready"] is False and not ln.get("blockers"):
            W("launch.ready is false but launch.blockers is empty: say what blocks the launch")
        if isinstance(ln, dict) and ln.get("baseline") is not None and not isinstance(ln["baseline"], str):
            E("launch.baseline must be a URL string")
        st = a.get("suite") if isinstance(a.get("suite"), dict) else None
        if isinstance(ln, dict) and st:
            # launch mode: the suite runs on the candidate and compares with the live site
            if isinstance(ln.get("candidate"), str) and host(st.get("baseURL")) != host(ln["candidate"]):
                E(f"suite.baseURL ({st.get('baseURL')}) is not launch.candidate ({ln['candidate']}): in launch mode the tests run on the candidate")
            if isinstance(ln.get("baseline"), str):
                if not st.get("baseline"):
                    W(f"launch.baseline is set but suite.baseline is not: add \"baseline\": \"{ln['baseline']}\" so every check also runs on the live site")
                elif host(st.get("baseline")) != host(ln["baseline"]):
                    E(f"suite.baseline ({st.get('baseline')}) is not launch.baseline ({ln['baseline']})")
    for i, p in objs(a, "prev", E):
        if not p.get("id") or not p.get("t"):
            E(f"prev[{i}] needs id and t")
        if p.get("st") not in PREV_ST:
            E(f"prev[{i}].st must be one of {', '.join(sorted(PREV_ST))}")
    dec = [d for _, d in objs(a, "decisions", E)]
    for i, d in enumerate(dec):
        if not d.get("id") or not d.get("what"):
            E(f"decisions[{i}] needs id and what")
    ids = [d["id"] for d in dec if isinstance(d.get("id"), str) and d.get("id")]
    detail = a.get("detail") if isinstance(a.get("detail"), dict) else {}
    bugs = [b for b in a.get("bugs") if isinstance(b, dict)] if isinstance(a.get("bugs"), list) else []
    if ids:
        for n, b in enumerate(bugs, 1):
            d = detail.get(str(n))
            blob = json.dumps([b.get("t"), d.get("fix") if isinstance(d, dict) else None], ensure_ascii=False)
            for did in ids:
                if re.search(r"(?<![\w-])" + re.escape(did) + r"(?![\w-])", blob):
                    W(f"bug #{n} mentions decided item {did}: do not re-propose what the owner decided")
    for i, at in objs(a, "attachments", E):
        if not at.get("name") or not at.get("path"):
            E(f"attachments[{i}] needs name and path")
        elif not isinstance(at["path"], str):
            E(f"attachments[{i}].path must be a string")
        elif not re.match(r"^https?:", at["path"]) and unsafe_path(at["path"]):
            E(f"attachments[{i}].path '{at['path']}' leaves the audit folder (absolute or ..): use a path under the audit.json folder")
        if at.get("rows") is not None and not isinstance(at["rows"], int):
            E(f"attachments[{i}].rows must be a whole number or null")
    tg = a.get("target") if isinstance(a.get("target"), dict) else {}
    if tg.get("audited") is not None and not parse_date(tg["audited"]):
        E("target.audited must be a real date YYYY-MM-DD")
    na = a.get("next_audit")
    if na is not None and not parse_date(na):
        E("next_audit must be a real date YYYY-MM-DD")
    when = audit_date(a)
    seen = set()
    for i, s in objs(a, "sources", lambda m: None):
        p = f"sources[{i}]"
        if s.get("id"):
            if not isinstance(s["id"], str):
                E(f"{p}.id must be a string")
            elif s["id"] in seen:
                E(f"{p}.id '{s['id']}' is used twice")
            seen.add(key(s["id"]))
        if s.get("url") and credential_param(str(s["url"])):
            E(f"{p}.url carries a credential-like parameter (key=, token=…): remove it, keys stay in env vars")
        if s.get("via") and s["via"] not in VIA:
            E(f"{p}.via must be one of {', '.join(sorted(VIA))}")
        if s.get("date"):
            sd = parse_date(s["date"])
            if not sd:
                E(f"{p}.date must be a real date YYYY-MM-DD")
            elif when:
                age = (when - sd).days
                if age > 14:
                    W(f"{p} is {age} days older than the audit date: re-fetch it or say why it is still valid")
        if len(str(s.get("note") or "")) > 80:
            W(f"{p}.note is longer than 80 characters: keep source notes short")
    for k, d in detail.items():
        if not isinstance(d, dict):
            continue
        deps = d.get("depends") or []
        if not isinstance(deps, list):
            E(f"detail[\"{k}\"].depends must be a list of task ids")
            deps = []
        for j, dep in enumerate(deps):
            if isinstance(dep, int):
                W(f"detail[\"{k}\"].depends[{j}] is a number: write \"BUG-{dep:02d}\" (build_handoff converts it)")
            elif not isinstance(dep, str) or not TASK_ID.match(dep):
                E(f"detail[\"{k}\"].depends[{j}] must be a task id like \"BUG-02\"")
            elif not 1 <= int(dep[4:]) <= len(a.get("bugs") if isinstance(a.get("bugs"), list) else []):
                E(f"detail[\"{k}\"].depends[{j}] '{dep}' does not match any bug")
    gl = a.get("glossary") if isinstance(a.get("glossary"), dict) else {}
    for k, g in gl.items():
        if not isinstance(g, dict) or "aliases" not in g:
            continue
        if not (isinstance(g["aliases"], list) and all(isinstance(x, str) for x in g["aliases"])):
            E(f"glossary['{k}'].aliases must be a list of strings")
        elif any(not x.strip() for x in g["aliases"]):
            E(f"glossary['{k}'].aliases has an empty alias")
    for i, b in enumerate(bugs):
        if "verified" in b and not isinstance(b["verified"], bool):
            E(f"bugs[{i}].verified must be true or false")
    titles = {}
    for i, b in enumerate(bugs, 1):
        t = re.sub(r"\W+", " ", str(b.get("t", "")).lower()).strip()
        if t in titles:
            W(f"bug #{i} has the same title as #{titles[t]}: merge repeats of one error into one bug (list the pages in where/evidence)")
        titles.setdefault(t, i)
    order = top3(a)
    allb = a.get("bugs") if isinstance(a.get("bugs"), list) else []
    if len(order) > 3:
        third, fourth = allb[order[2] - 1], allb[order[3] - 1]
        if rank(third) == rank(fourth):
            W(f"rank 3 is a tie: bug #{order[2]} and #{order[3]} have the same severity and ICE {ice(third)}; adjust one score")
    return err, warn


def validate_suite(s):
    err, warn = [], []
    E, W = err.append, warn.append
    if not isinstance(s, dict):
        return ["suite must be an object {baseURL, checks}"], []
    try:
        _suite(s, E, W)
    except Exception as e:  # last resort, see validate()
        E(f"malformed suite stopped the check ({type(e).__name__}: {e})")
    return err, warn


def _suite(s, E, W):
    rx = []  # (name, source, flags): every regex the JS runner will compile
    if not str(s.get("baseURL", "")).startswith("http"):
        E("suite.baseURL must be an http(s) URL")
    ids = set()
    for i, c in objs(s, "checks", E, "suite.checks"):
        p = f"suite.checks[{i}] ({c.get('id')})"
        if not c.get("id") or not isinstance(c.get("id"), str):
            E(f"{p} needs an id (string)")
        elif c["id"] in ids:
            E(f"{p} id is used twice")
        ids.add(c.get("id") if isinstance(c.get("id"), str) else None)
        if c.get("type") not in SUITE_TYPES:
            E(f"{p}.type '{c.get('type')}' is not supported ({', '.join(sorted(SUITE_TYPES))})")
        for need in SUITE_REQ.get(c.get("type"), []):
            alts = need if isinstance(need, tuple) else (need,)
            if not any(c.get(k) not in (None, "", [], {}) for k in alts):
                E(f"{p} ({c.get('type')}) needs {' or '.join(alts)}")
        if c.get("submit") or any("submit" in str(c.get(k, "")).lower() for k in ("click", "selector", "reject", "accept")):
            E(f"{p} would submit a form: tests must stop before submit")
        if c.get("type") == "tag_present" and c.get("ids") and not (isinstance(c["ids"], list) and all(isinstance(x, str) and x for x in c["ids"])):
            E(f"{p}.ids must be a list of ids (e.g. [\"GTM-XXXX\"])")
        for k in ("disallowed", "allowed", "viewports", "required", "expect", "dismiss"):
            if c.get(k) is not None and not isinstance(c[k], list):
                E(f"{p}.{k} must be a list")
        if c.get("type") == "consent" and c.get("ids") and not c.get("accept"):
            E(f"{p} lists ids that load after consent but has no accept selector")
        if c.get("type") == "form_event" and c.get("detail") not in (None, "formdata") and not isinstance(c.get("detail"), dict):
            E(f"{p}.detail must be an object or \"formdata\"")
        ki = c.get("knownIssues") or []
        if not isinstance(ki, list):
            E(f"{p}.knownIssues must be a list")
            ki = []
        for j, k in enumerate(ki):
            if not isinstance(k, dict) or not k.get("match"):
                E(f"{p}.knownIssues[{j}] needs match (regex) and a reason")
            else:
                regexes(E, f"{p}.knownIssues[{j}].match", [k["match"]], rx, "i")
        regexes(E, f"{p}.allow", c.get("allow"), rx)
        substrings(E, f"{p}.ignoreUrls", c.get("ignoreUrls"))
        if c.get("endpoint") is not None:
            regexes(E, f"{p}.endpoint", [c["endpoint"]], rx)
        if c.get("type") in ("text", "no_text") and c.get("pattern") not in (None, ""):
            fl = c.get("flags")
            if fl is not None and not (isinstance(fl, str) and re.fullmatch(r"[dgimsuvy]*", fl)):
                E(f"{p}.flags must be JavaScript regex flags (e.g. \"i\" or \"\")")
                fl = ""
            regexes(E, f"{p}.pattern", [c["pattern"]], rx, "i" if fl is None else fl)
        if c.get("type") == "ui_language" and c.get("forbid") not in (None, ""):
            regexes(E, f"{p}.forbid", [c["forbid"]], rx)
    if not s.get("checks"):
        E("suite.checks is empty")
    if s.get("baseline") and not str(s["baseline"]).startswith("http"):
        E("suite.baseline must be an http(s) URL")
    for k in ("block", "allowWrite"):
        regexes(E, f"suite.{k}", s.get(k), rx)
    for x in s.get("allowWrite") or [] if isinstance(s.get("allowWrite"), list) else []:
        try:
            broad = isinstance(x, str) and any(re.search(x, u) for u in WRITE_PROBES)
        except re.error:
            broad = False  # js_regexes reports syntax errors
        if broad:
            E(f"suite.allowWrite {x!r} matches any URL: list only specific read-only POST endpoints the owner confirmed")
    dm = s.get("dismiss")
    if dm is not None and not ((isinstance(dm, str) and dm.strip())
                               or (isinstance(dm, list) and all(isinstance(x, str) and x.strip() for x in dm))):
        E("suite.dismiss must be a selector or a list of selectors (strings)")
    substrings(E, "suite.ignoreUrls", s.get("ignoreUrls"))
    js_regexes(E, rx)
    d = s.get("delayMs")
    if d is not None and (not isinstance(d, (int, float)) or isinstance(d, bool)):
        E("suite.delayMs must be a number (milliseconds)")
    elif (d or 0) < 500:
        W("suite.delayMs below 500: many hosts block fast crawlers (429, captcha); keep 1000+")


# allowWrite must not match these: a regex that does is a catch-all and turns the write guard off.
WRITE_PROBES = ("https://qa-probe.invalid/", "https://qa-probe.invalid/contact",
                "https://qa-probe.invalid/wp-admin/admin-ajax.php")


def regexes(E, name, v, out, flags=""):
    """Each item must be a string; it is queued for js_regexes (the runner compiles it in JavaScript)."""
    if v is None:
        return
    if not isinstance(v, list):
        E(f"{name} must be a list of regexes")
        return
    for x in v:
        if not isinstance(x, str):
            E(f"{name} item {x!r} must be a string")
            continue
        out.append((name, x, flags))


def substrings(E, name, v):
    """ignoreUrls: plain substrings (the runner tests url.includes(item), not a regex)."""
    if v is None:
        return
    if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
        E(f"{name} must be a list of non-empty strings (URL substrings)")


# Python-only regex syntax that JavaScript rejects or reads differently.
PY_ONLY = [(re.compile(r"\(\?P[<=>]"), "named group (?P<...>): JavaScript uses (?<name>...)"),
           (re.compile(r"\(\?[aiLmsux]+\)"), "inline flags like (?i): JavaScript has none; use the check's flags field"),
           (re.compile(r"\(\?#"), "(?#comment)"),
           (re.compile(r"(?<!\\)[+*?}]\+"), "possessive quantifier (++, *+, ?+, }+)"),
           (re.compile(r"(?<!\\)\\[AZz]"), "\\A / \\Z anchors: use ^ and $")]
JS_CHECK = ("let a='';process.stdin.on('data',d=>a+=d).on('end',()=>process.stdout.write(JSON.stringify("
            "JSON.parse(a).map(([s,f])=>{try{new RegExp(s,f);return null}catch(e){return String(e.message)}}))))")


def js_regexes(E, items):
    """The runner compiles these with new RegExp() in Node. Python-only syntax is rejected
    always (JavaScript either refuses it or, like \\A, silently reads it as a letter); the rest
    is compiled by Node when it is installed, else by Python."""
    if not items:
        return
    left = []
    for name, src, flags in items:
        bad = next((why for pat, why in PY_ONLY if pat.search(src)), None)
        if bad:
            E(f"{name} '{src}' uses Python-only regex syntax: {bad}")
        else:
            left.append((name, src, flags))
    if not left:
        return
    node = shutil.which("node")
    res = None
    if node:
        try:
            r = subprocess.run([node, "-e", JS_CHECK], input=json.dumps([[s, f] for _, s, f in left]),
                               capture_output=True, text=True, timeout=20)
            res = json.loads(r.stdout) if r.returncode == 0 else None
        except (OSError, ValueError, subprocess.SubprocessError):
            res = None
    if isinstance(res, list) and len(res) == len(left):
        for (name, src, _), msg in zip(left, res):
            if msg:
                E(f"{name} '{src}' is not a valid JavaScript regex ({msg})")
        return
    for name, src, _ in left:
        try:
            re.compile(src)
        except re.error:
            E(f"{name} '{src}' is not a valid regex")


def main():
    args = [x for x in sys.argv[1:] if x != "--top3"]
    if len(args) != 1:
        print(__doc__)
        return 2
    path = args[0]
    with open(path, encoding="utf-8") as f:
        try:
            a = json.load(f)
        except json.JSONDecodeError as e:
            print(f"[ERROR] not valid JSON: {e}")
            return 1
    err, warn = validate(a, os.path.dirname(os.path.abspath(path)))
    for e in err:
        print("[ERROR]", e)
    for w in warn:
        print("[WARN] ", w)
    if "--top3" in sys.argv and isinstance(a, dict):
        for n in top3(a)[:3]:
            b = a["bugs"][n - 1]
            if not isinstance(b, dict):
                continue
            print(f"[TOP3] BUG-{n:02d} {b.get('sev')} ICE {ice(b)}: {b.get('t')}")
    print("OK" if not err else f"{len(err)} error(s)")
    return 1 if err else 0


if __name__ == "__main__":
    sys.exit(main())
