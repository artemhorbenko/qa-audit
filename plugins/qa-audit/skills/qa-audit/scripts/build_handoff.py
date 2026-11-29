#!/usr/bin/env python3
"""Write the hand-off file for AI coding agents from a QA audit.json.

Usage: python build_handoff.py audit.json [out/handoff.md] [--json out/tasks.json] [--report report.html]

Default output: handoff.md next to audit.json. --json also writes tasks.json, the
task list in the shape shared by every skill of the audit family:
{skill, version, site, audited, launch?, tasks: [{id, title, priority, ice, severity,
type, owner, depends_on, steps, accept, verify, evidence, status}], previous?, decisions?}

The human report (report.html) is for people; this file is for the agent that
will implement the fixes: plain Markdown, YAML front matter, no design, one
fact per line, every task with location, steps, expected/actual, evidence,
fix, the test that proves it and who has to act. Same order and ids as the
report (BUG-01 = bug #1). Standard library only.
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

SEV = ["blocker", "critical", "major", "minor", "trivial"]
OWNER = {
    "code": "Agent can do it in code (theme, plugin code, templates, config in the repo)",
    "admin": "Needs CMS / tool admin access (WordPress admin, GTM, GA4, Search Console, hosting panel)",
    "decision": "Needs a decision or wording from the site owner before anyone changes it",
}
VERDICT = ["blocks-release", "fix-before-next-deploy", "fix-in-backlog", "ready"]


def strip(s):
    """Drop report-only markup: [[red]] highlights."""
    return re.sub(r"\[\[(.+?)\]\]", r"\1", str(s or "")).strip()


def ice(b):
    return b["I"] * b["C"] * b["E"]


def ordered(bugs):
    idx = list(range(1, len(bugs) + 1))
    return sorted(idx, key=lambda i: (SEV.index(bugs[i - 1]["sev"]), -ice(bugs[i - 1]), i))


def yaml_val(v):
    if isinstance(v, list):
        return "[" + ", ".join(yaml_val(x) for x in v) + "]"
    s = str(v)
    return json.dumps(s, ensure_ascii=False) if re.search(r"[:#\[\]{},&*!|>'\"%@`]|^\s|\s$", s) or s == "" else s


def pct(x):
    """Percent with 2 decimals below 1 %, 1 decimal below 10 %, else whole."""
    x = float(x)
    if abs(x) < 1:
        return f"{x:.2f} %"
    if abs(x) < 10:
        return f"{x:.1f} %"
    return f"{round(x)} %"


def plural_uk(n, one, few, many):
    """Ukrainian (and Russian) plural form: 1 завдання, 2 завдання, 5 завдань."""
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def deps(d):
    """depends as task ids; numbers are coerced (validate_audit warns about them)."""
    out = []
    for x in d.get("depends") or []:
        if isinstance(x, int):
            out.append(f"BUG-{x:02d}")
        elif isinstance(x, str) and x.strip():
            out.append(x.strip())
    return out


def unverified(b):
    return b.get("ev") == "hyp" or b.get("verified") is False


def plugin_version():
    try:
        with open(os.path.join(HERE, "..", "..", "..", ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
            return json.load(f).get("version", "")
    except (OSError, ValueError):
        return ""


def owner_of(b, d):
    o = d.get("owner")
    if o in OWNER:
        return o
    return "code"


def render(a, report="report.html"):
    bugs = a.get("bugs") or []
    detail = a.get("detail") or {}
    tests = {t["id"]: t for t in a.get("tests") or []}
    suite = {c["id"]: c for c in (a.get("suite") or {}).get("checks", [])}
    tg = a.get("target") or {}
    order = ordered(bugs)
    nc = [x.get("n") or x.get("k") for x in a.get("areas", []) if x.get("s") is None]
    L = []
    fm = {
        "type": "qa-handoff",
        "schema": 1,
        "site": tg.get("url", ""),
        "environment": tg.get("env", ""),
        "deploy": tg.get("deploy", ""),
        "audited": tg.get("date", ""),
        "verdict": VERDICT[a["verdict"]["cur"]] if a.get("verdict") else "",
        "stack": a.get("stack") or [],
        "tasks": len(bugs),
        "by_severity": {s: sum(1 for b in bugs if b["sev"] == s) for s in SEV if any(b["sev"] == s for b in bugs)},
        "not_checked": nc,
        "tests_dir": "qa-tests/" if a.get("suite") else "",
        "tests_run": "cd qa-tests && npm install && npx playwright install chromium && npx playwright test" if a.get("suite") else "",
        "report": report,
        "tasks_json": "tasks.json",
    }
    if a.get("launch"):
        fm["launch_ready"] = bool(a["launch"].get("ready"))
    if a.get("next_audit"):
        fm["next_audit"] = a["next_audit"]
    L.append("---")
    for k, v in fm.items():
        if isinstance(v, dict):
            L.append(f"{k}:")
            for kk, vv in v.items():
                L.append(f"  {kk}: {vv}")
        else:
            L.append(f"{k}: {yaml_val(v)}")
    L.append("---")
    L.append("")
    L.append(f"# QA hand-off: {tg.get('url') or a.get('title', '')}")
    L.append("")
    L.append(f"Task list for an implementing agent, generated by the qa-audit skill. The human report (`{report}`) has the same findings with charts and screenshots; ids match (BUG-01 = #1 there). The same tasks as JSON: `tasks.json`.")
    L.append("")
    if a.get("lang") == "uk" and bugs:
        L.append(f"{len(bugs)} {plural_uk(len(bugs), 'завдання', 'завдання', 'завдань')}.")
        L.append("")
    ln = a.get("launch")
    if ln:
        L.append("## Launch readiness")
        L.append("")
        L.append(f"Candidate: {ln.get('candidate', '')}")
        if ln.get("baseline"):
            L.append(f"Baseline (live today): {ln['baseline']}")
        L.append(f"Ready to launch: {'yes' if ln.get('ready') else 'no'}")
        if ln.get("blockers"):
            L.append("Blockers:")
            for x in ln["blockers"]:
                L.append(f"- {strip(x)}")
        L.append("")
    L.append("## Rules for the agent")
    L.append("")
    rules = [
        "Work in the order below (severity, then ICE). One commit or PR per BUG id; put the id in the message.",
        "Never submit real forms, payments or messages on production, and never send test events into production analytics. Use the synthetic checks in `qa-tests/`.",
        "Tasks marked `owner: decision` need the site owner's answer first: ask, do not guess business facts (prices, terms, legal text, which language versions to keep).",
        "Tasks marked `owner: admin` happen in an admin UI (CMS, GTM, GA4, Search Console, hosting). If you have no access, prepare the exact change and hand it to a human.",
        "Status `hypothesis` or `verify first` means: reproduce first. If it does not reproduce, report that and skip the fix.",
        "Items under **Decided** are settled by the owner: do not re-propose them.",
        "A task with **Depends on** waits for those tasks.",
        "A task is done only when its **Done when** line holds and its test passes. Then rerun the whole suite to catch regressions.",
    ]
    for r in rules:
        L.append(f"- {r}")
    if nc:
        L.append(f"- Not checked in this audit (do not assume they are fine): {', '.join(nc)}.")
    L.append("")

    # summary table
    L.append("## Tasks")
    L.append("")
    L.append("| ID | Severity | Area | Status | Owner | Test | Title |")
    L.append("|---|---|---|---|---|---|---|")
    for i in order:
        b, d = bugs[i - 1], detail.get(str(i), {})
        stt = "hypothesis" if b["ev"] == "hyp" else ("verify first" if b.get("verified") is False else "observed")
        L.append(f"| BUG-{i:02d} | {b['sev']} | {b['l']} | {stt} | {owner_of(b, d)} | {d.get('test') or '-'} | {strip(b['t']).replace('|', '/')} |")
    L.append("")

    for group in ("code", "admin", "decision"):
        ids = [i for i in order if owner_of(bugs[i - 1], detail.get(str(i), {})) == group]
        if not ids:
            continue
        L.append(f"## {OWNER[group]}")
        L.append("")
        for i in ids:
            b, d = bugs[i - 1], detail.get(str(i), {})
            stt = "hypothesis — verify first" if b["ev"] == "hyp" else ("observed, not yet verified — verify first" if b.get("verified") is False else "observed")
            L.append(f"### BUG-{i:02d} · {b['sev']} · {b['l']} · {stt}")
            L.append("")
            L.append(f"Title: {strip(b['t'])}")
            L.append(f"Type: {b['x']} · ICE {ice(b)} (I{b['I']} C{b['C']} E{b['E']})")
            w = b.get("where")
            if w:
                if isinstance(w, dict):
                    for k in ("url", "selector", "file", "template", "plugin", "setting", "tool"):
                        if w.get(k):
                            L.append(f"Where ({k}): `{w[k]}`" if k in ("selector", "file") else f"Where ({k}): {w[k]}")
                else:
                    L.append(f"Where: {w}")
            if d.get("env"):
                L.append(f"Environment: {strip(d['env'])}")
            if deps(d):
                L.append(f"Depends on: {', '.join(deps(d))}")
            L.append("")
            if d.get("steps"):
                L.append("Reproduce:")
                for n, s in enumerate(d["steps"], 1):
                    L.append(f"{n}. {strip(s)}")
                L.append("")
            L.append(f"Expected: {strip(d.get('exp'))}")
            L.append(f"Actual: {strip(d.get('act'))}")
            ev = d.get("evid") or []
            if ev:
                L.append("Evidence:")
                for e in ev:
                    t = strip(e.get("t"))
                    L.append(f"- {e.get('k')}: {t}" + (f" (file: `{e['src']}`)" if e.get("src") else ""))
            L.append("")
            if d.get("fix"):
                L.append("Fix:")
                for n, s in enumerate(d["fix"], 1):
                    L.append(f"{n}. {strip(s)}")
            if d.get("code"):
                L.append("")
                L.append("Suggested change:")
                L.append("")
                lang = d.get("codeLang", "")
                L.append(f"```{lang}")
                L.append(d["code"].rstrip())
                L.append("```")
            if d.get("alt"):
                L.append("")
                L.append("Options considered:")
                for s in d["alt"]:
                    L.append(f"- {strip(s)}")
            L.append("")
            done = d.get("thr") or (a.get("plans", {}).get(str(i), {}) or {}).get("m")
            t = d.get("test")
            if done:
                L.append(f"Done when: {strip(done)}")
            if t:
                c = suite.get(t, {})
                L.append(f"Test: `{t}` ({c.get('type', '')}) — {strip(tests.get(t, {}).get('t', ''))}. Run: `QA_ONLY={t} npx playwright test`")
            else:
                L.append("Test: none automated; verify by hand with the steps above.")
            L.append(f"Owner action: {OWNER[owner_of(b, d)]}")
            if d.get("risk"):
                L.append(f"Risk: {strip(d['risk'])}")
            if d.get("pm"):
                L.append(f"Pre-mortem: {strip(d['pm'])}")
            L.append("")

    prev = a.get("prev") or []
    if prev:
        L.append("## Since the last audit")
        L.append("")
        L.append("| ID | Finding | Now | Note |")
        L.append("|---|---|---|---|")
        for p in prev:
            L.append(f"| {p.get('id', '')} | {strip(p.get('t')).replace('|', '/')} | {p.get('st', '')} | {strip(p.get('note')).replace('|', '/')} |")
        L.append("")
    dec = a.get("decisions") or []
    if dec:
        L.append("## Decided — do not re-propose")
        L.append("")
        for x in dec:
            L.append(f"- {x.get('id', '')}: {strip(x.get('what'))}" + (f" (cost: {strip(x['cost'])})" if x.get("cost") else "") + (f" [source: {x['src']}]" if x.get("src") else ""))
        L.append("")
    cl = a.get("checklist") or []
    if cl:
        L.append("## Post-deploy checklist (state at audit time)")
        L.append("")
        mark = {"pass": "x", "fail": " ", "warn": "~", "nc": "?"}
        for c in cl:
            L.append(f"- [{mark.get(c['st'], ' ')}] {strip(c['t'])} — {c['st']}" + (f": {strip(c['note'])}" if c.get("note") else ""))
        L.append("")
    if tests:
        L.append("## Tests")
        L.append("")
        L.append("| ID | Checks | Area | At audit |")
        L.append("|---|---|---|---|")
        for t in a.get("tests"):
            L.append(f"| {t['id']} | {strip(t['t']).replace('|', '/')} | {t['area']} | {t['st']} |")
        L.append("")
    src = a.get("sources") or []
    if src:
        L.append("## Sources used")
        L.append("")
        for s in src:
            extra = ", ".join(x for x in (s.get("date"), s.get("period"), s.get("via"), s.get("url")) if x)
            L.append(f"- {strip(s['name'])}: {s['status']} ({strip(s.get('note'))})" + (f" [{extra}]" if extra else ""))
        L.append("")
    att = a.get("attachments") or []
    if att:
        L.append("## Attachments")
        L.append("")
        for x in att:
            rows = f", {x['rows']} rows" if isinstance(x.get("rows"), int) else ""
            L.append(f"- `{x.get('path', '')}`: {strip(x.get('name'))}{rows}" + (f" — {strip(x['note'])}" if x.get("note") else ""))
        L.append("")
    if a.get("next_audit"):
        L.append(f"Re-run on: {a['next_audit']}")
        L.append("")
    return "\n".join(L).rstrip() + "\n"


def tasks(a):
    """tasks.json: the family-wide task shape (same in every audit skill)."""
    bugs = a.get("bugs") or []
    detail = a.get("detail") or {}
    tests = {t["id"]: t for t in a.get("tests") or []}
    tg = a.get("target") or {}
    out = []
    for prio, i in enumerate(ordered(bugs), 1):
        b, d = bugs[i - 1], detail.get(str(i), {})
        t = d.get("test")
        ev = [f"{e.get('k')}: {strip(e.get('t'))}" + (f" ({e['src']})" if e.get("src") else "") for e in d.get("evid") or []]
        task = {
            "id": f"BUG-{i:02d}",
            "title": strip(b["t"]),
            "priority": prio,
            "ice": ice(b),
            "severity": b["sev"],
            "type": b["x"],
            "owner": owner_of(b, d),
            "depends_on": deps(d),
            "steps": [strip(x) for x in d.get("fix") or []],
            "accept": strip(d.get("thr") or ((a.get("plans") or {}).get(str(i)) or {}).get("m") or d.get("exp")),
            "verify": f"QA_ONLY={t} npx playwright test" + (f" ({strip(tests[t].get('t'))})" if t in tests else "") if t else "manual: " + "; ".join(strip(x) for x in d.get("steps") or []),
            "evidence": ev,
            "status": "verify-first" if unverified(b) else "open",
        }
        if b.get("key"):
            task["key"] = b["key"]
        if b.get("where"):
            task["where"] = b["where"]
        if d.get("code"):
            task["code"] = d["code"]
        out.append(task)
    doc = {"skill": "qa-audit", "version": plugin_version(), "site": tg.get("url", ""),
           "audited": tg.get("audited") or tg.get("date", ""), "tasks": out}
    if a.get("launch"):
        doc["launch"] = a["launch"]
    if a.get("prev"):
        doc["previous"] = a["prev"]
    if a.get("decisions"):
        doc["decisions"] = a["decisions"]
    if a.get("next_audit"):
        doc["next_audit"] = a["next_audit"]
    return doc


def write_tasks(audit, out):
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(tasks(audit), f, ensure_ascii=False, indent=1)
        f.write("\n")
    return out


def write_handoff(audit, out, report="report.html"):
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    md = render(audit, report)
    with open(out, "w", encoding="utf-8") as f:
        f.write(md)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audit")
    ap.add_argument("out", nargs="?", help="hand-off path (default: handoff.md next to audit.json)")
    ap.add_argument("--json", dest="json_out", help="also write tasks.json to this path")
    ap.add_argument("--report", default="report.html", help="report file name the hand-off points to")
    x = ap.parse_args()
    try:
        with open(x.audit, encoding="utf-8") as f:
            a = json.load(f)
    except (OSError, ValueError) as e:
        print(f"[ERROR] cannot read {x.audit}: {e}")
        return 1
    if not isinstance(a, dict) or not isinstance(a.get("bugs"), list):
        print("[ERROR] not a qa-audit audit.json (no bugs list); run validate_audit.py")
        return 1
    try:
        out = x.out or os.path.join(os.path.dirname(os.path.abspath(x.audit)), "handoff.md")
        print("Written", write_handoff(a, out, x.report))
        if x.json_out:
            print("Written", write_tasks(a, x.json_out))
    except (KeyError, TypeError, ValueError) as e:
        print(f"[ERROR] audit.json is incomplete ({e!r}); run validate_audit.py")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
