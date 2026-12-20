#!/usr/bin/env python3
"""List every checkable claim in an audit.json as a checklist for the fact-checker.

Usage:
  python claims.py audit.json [--out claims.md]   write the checklist (stdout without --out)
  python claims.py --check claims.md audit.json   read it back; exit 1 if a top-3 claim is
                                                  unresolved, rejected or has no source cited

A claim is any text field that contains a digit or a quotation (flagged "has: digits, quote"),
every populated teardown cell text (criteria[].cells[*].t), win/lose `d` and evidence line
(detail.*.evidence[].t / evid[].t), plus every KPI, leak, funnel and check value. Each line carries its JSON path, the cited source (the nearest
`src` / `s` / `source` field, resolved against `sources[]` by id or name) and a status
for the fact-checker to set:

  - [ ] `ops[0].t` [top-3] · Show a price on 3 of 5 pages · Pricing page (2026-11-20) · status: unresolved

Set `status:` to confirmed, rejected or unresolved (a short note may follow, e.g.
"status: rejected (page says 11, not 12)"); the box is cosmetic, only the status counts.
The file starts with a `<!-- claims-top3: [...] -->` comment listing the top-3 paths: --check
fails unless every one of them is present, parseable, confirmed and cites a source (a top-3
line showing "no source cited" fails even when marked confirmed). Pass audit.json with --check:
the top-3 paths are then recomputed from it, and a header that does not match (lines dropped
from both the header and the list) fails; without it only a warning is printed. A checklist without the header
fails too, unless --legacy is given (old checklists: only lines tagged [top-3] are gated). Top-3 = the three
first ops/bugs in the skill's report order (see rank_order), with their `detail` and `plans` entries.
Standard library only.
"""
import argparse
import json
import re
import sys

STATUSES = ("confirmed", "rejected", "unresolved")
# Keys whose values are ids, enums, scores or links, not claims.
SKIP_KEYS = {"id", "i", "g", "x", "ev", "lang", "key", "kind", "status", "st", "by", "url", "href", "src", "s",
             "source", "date", "shot", "marks", "vp", "I", "C", "E", "sev", "hot", "cur", "vs",
             "l", "ln", "lens", "steps", "copy", "alt", "pm", "effort", "thr", "rtype", "icon", "depends", "owner", "type", "via", "id_", "path", "area", "task", "step"}
# Plans, proposed copy and section legends describe what to do, not what was found.
SKIP_PATHS = re.compile(r"^(plans\.\w+\.(t|m)|text\.(label|footer|\w+Note)"
                        r"|(kpis|leaks|funnel|checks)\[\d+\]\.(v|b|n|st))$")  # values: added with their label below
SKIP_TREES = {"glossary", "sources", "suite", "prev"}
VALUE_LISTS = {"kpis": ("v",), "leaks": ("v", "b"), "funnel": ("n",), "checks": ("v", "st")}
QUOTE = re.compile(r"[\"“”«»„]|(^|\s)'[^']+'")
DIGIT = re.compile(r"\d")
TOKEN = re.compile(r"^\{\w+\}")
# Always claims, with or without digits/quotes: teardown cell texts, win/lose descriptions, evidence lines.
ALWAYS = re.compile(r"^(criteria\[\d+\]\.cells\.[^.\[]+\.t|(win|lose)\[\d+\]\.d"
                    r"|detail\.[^.\[]+\.(evidence|evid)\[\d+\]\.t)$")
# Greedy (.*): the status is the LAST "· status:" on the line, never one inside the claim text.
LINE = re.compile(r"^- \[( |x|X)\] `([^`]+)`(\s+\[top-3\])?\s+·\s+(.*)\s+·\s+status:\s*([A-Za-z-]+)(.*)$")
ITEM = re.compile(r"^\s*- \[[^\]]*\]")  # anything that looks like a checklist line
NO_SOURCE = "no source cited"
HEADER = re.compile(r"^<!--\s*claims-top3:\s*(\[.*\])\s*-->\s*$")


# --- shared ranking (identical in claims.py and diff_audit.py; tests check they match) ---
SEV_ORDER = ("blocker", "critical", "major", "minor", "trivial")
# The report order each skill's build_handoff uses (keep in sync with them):
#   qa-audit  bugs: severity (blocker..trivial), then ICE, then file order
#   ux-review ops:  ICE desc, then numeric sev desc, then file order
#   ui-review and every other skill: ICE desc, then file order
RANK_RULES = {"qa-audit": "sev", "ux-review": "ice_sev", "ui-review": "ice", "seo-lens-audit": "ice",
              "seo-audit": "ice",  # old name of seo-lens-audit, still in older audit.json files
              "product-lens-audit": "ice", "competitor-teardown": "ice"}


def ice(o):
    try:
        return int(o.get("I", 0)) * int(o.get("C", 0)) * int(o.get("E", 0))
    except (TypeError, ValueError, AttributeError):
        return 0


def _sev_name(x):
    s = x.get("sev")
    return s.lower() if isinstance(s, str) and s.lower() in SEV_ORDER else None


def _sev_num(x):
    s = x.get("sev")
    return s if isinstance(s, (int, float)) and not isinstance(s, bool) else None


def rank_rule(audit, items):
    """'sev' | 'ice_sev' | 'ice'. The explicit top-level `skill` field wins; else the schema signature
    (bugs -> qa; numeric sev + tasks -> ux; numeric sev + shots -> ui); else ICE only."""
    a = audit if isinstance(audit, dict) else {}
    skill = a.get("skill")
    if isinstance(skill, str) and skill.strip() in RANK_RULES:
        return RANK_RULES[skill.strip()]
    if "bugs" in a or (not a and any(_sev_name(x) for x in items)):
        return "sev"
    if any(_sev_num(x) is not None for x in items) and "tasks" in a and "shots" not in a:
        return "ice_sev"
    return "ice"


def rank_order(items, audit=None):
    """Indices of `items` (an audit's ops[] or bugs[]) in the skill's report order; see RANK_RULES.
    Pass the whole audit.json as `audit` so the rule follows its `skill` field or schema."""
    items = [x if isinstance(x, dict) else {} for x in items or []]
    rule = rank_rule(audit, items)
    if rule == "sev":
        def key(i):
            n = _sev_name(items[i])
            return (SEV_ORDER.index(n) if n else len(SEV_ORDER), -ice(items[i]), i)
    elif rule == "ice_sev":
        def key(i):
            return (-ice(items[i]), -(_sev_num(items[i]) or 0), i)
    else:
        def key(i):
            return (-ice(items[i]), i)
    return sorted(range(len(items)), key=key)
# --- end shared ranking ---


def top3_prefixes(a):
    for name in ("ops", "bugs"):
        items = a.get(name)
        if isinstance(items, list) and items:
            order = rank_order(items, a)[:3]
            pre = []
            for i in order:
                pre += [f"{name}[{i}]", f"detail.{i + 1}", f"plans.{i + 1}"]
                k = items[i].get("key") if isinstance(items[i], dict) else None
                if k:
                    pre += [f"detail.{k}", f"plans.{k}"]
            return pre
    return []


def source_index(a):
    idx = {}
    for s in a.get("sources") or []:
        if not isinstance(s, dict):
            continue
        label = s.get("name") or s.get("id") or "?"
        if s.get("date"):
            label += f" ({s['date']})"
        for k in ("id", "name"):
            if s.get(k):
                idx[str(s[k])] = label
    return idx


def cite(stack, idx):
    """Nearest src/source/s string (or list of strings) in the containing dicts, innermost first."""
    for d in reversed(stack):
        for k in ("src", "source", "s"):
            v = d.get(k)
            if isinstance(v, str) and v:
                return idx.get(v, v)
            if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
                return "; ".join(idx.get(x, x) for x in v)
    return NO_SOURCE


def clean(s, n=220):
    # "·" separates the fields of a checklist line: a claim may not contain one (or a newline),
    # or its text could fake a "· status: confirmed" field.
    s = " ".join(str(s).replace("·", " - ").split()).replace("`", "'")
    return s if len(s) <= n else s[: n - 1] + "…"


def extract(a):
    idx, out = source_index(a), []

    def walk(o, path, stack, key):
        if isinstance(o, dict):
            for k, v in o.items():
                if path == "" and k in SKIP_TREES:
                    continue
                walk(v, f"{path}.{k}" if path else k, stack + [o], k)
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]", stack, key)
        elif isinstance(o, str):
            if key in SKIP_KEYS or TOKEN.match(o) or SKIP_PATHS.match(path):
                return
            flags = [f for f, rx in (("digits", DIGIT), ("quote", QUOTE)) if rx.search(o)]
            if (flags or ALWAYS.match(path)) and o.strip():
                text = clean(o) + (f" · has: {', '.join(flags)}" if flags else "")
                out.append((path, text, cite(stack, idx)))

    walk(a, "", [], None)
    # values of KPI-like lists, including enum-ish ones skipped above (e.g. checks[].st)
    seen = {p for p, _, _ in out}
    for name, fields in VALUE_LISTS.items():
        for i, row in enumerate(a.get(name) or []):
            if not isinstance(row, dict):
                continue
            label = row.get("l") or row.get("t") or ""
            for f in fields:
                v = row.get(f)
                p = f"{name}[{i}].{f}"
                if v is None or p in seen or (isinstance(v, str) and TOKEN.match(v)):
                    continue
                out.append((p, clean(f"{label}: {v}" if label else v), cite([row], idx)))
    return out


def _in_top(p, tops):
    return any(p == t or p.startswith(t + ".") or p.startswith(t + "[") for t in tops)


def write(a, out_path):
    tops = top3_prefixes(a)

    def is_top(p):
        return _in_top(p, tops)

    claims = extract(a)
    top = [c for c in claims if is_top(c[0])]
    rest = [c for c in claims if not is_top(c[0])]
    lines = [f"<!-- claims-top3: {json.dumps([p for p, _, _ in top], ensure_ascii=False)} -->",
             "# Claims to fact-check", "",
             f"{len(claims)} claims ({len(top)} in the top 3). For each line set `status:` to confirmed, rejected "
             "or unresolved, citing the cached source. Unresolved or rejected claims cannot stay in the top 3: "
             "fix or drop them in audit.json, rebuild, and re-run this script.", "",
             "## Top 3", ""]
    lines += [f"- [ ] `{p}` [top-3] · {c} · {clean(s)} · status: unresolved" for p, c, s in top] or ["(none)"]
    lines += ["", "## Everything else", ""]
    lines += [f"- [ ] `{p}` · {c} · {clean(s)} · status: unresolved" for p, c, s in rest] or ["(none)"]
    text = "\n".join(lines) + "\n"
    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"wrote {out_path}: {len(claims)} claims, {len(top)} in the top 3", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


def check(path, legacy=False, audit=None):
    counts = {s: 0 for s in STATUSES}
    top = {s: 0 for s in STATUSES}
    bad, expected, seen, unparsed = [], None, {}, 0
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        print(f"[ERROR] cannot read {path}: {e}")
        return 1
    for ln in text.splitlines():
        h = HEADER.match(ln.strip())
        if h and expected is None:
            try:
                expected = [str(p) for p in json.loads(h.group(1))]
            except ValueError:
                print("[ERROR] the claims-top3 header is not valid JSON")
                return 1
            continue
        m = LINE.match(ln.rstrip())
        if not m:
            if ITEM.match(ln):
                unparsed += 1
                print(f"[WARN] cannot parse checklist line: {clean(ln, 120)}")
            continue
        p, st = m.group(2), m.group(5).lower()
        if st not in STATUSES:
            print(f"[WARN] unknown status '{st}' for `{p}`: counted as unresolved")
            st = "unresolved"
        counts[st] += 1
        is_top = bool(m.group(3)) or (expected is not None and p in expected)
        if is_top:
            top[st] += 1
            seen[p] = st
            if st != "confirmed":
                bad.append(f"top-3 claim {st}: `{p}` · {m.group(4)}")
            elif m.group(4).endswith(NO_SOURCE):
                bad.append(f"top-3 claim has no source cited (add `src` in audit.json): `{p}` · {m.group(4)}")
    if audit is not None:
        want = [p for p, _, _ in extract(audit) if _in_top(p, top3_prefixes(audit))]
        if expected is None or sorted(set(expected)) != sorted(set(want)):
            print("[ERROR] the claims-top3 header does not match the top 3 of the audit.json "
                  "(re-run claims.py audit.json --out claims.md; restore lines, don't delete them)")
            return 1
    else:
        print("[WARN] no audit.json given: the top 3 is taken from the checklist's own header; "
              "pass it (claims.py --check claims.md audit.json) to verify the header")
    total = sum(counts.values())
    if not total and not expected:
        print(f"[ERROR] no checklist lines found in {path}")
        return 1
    if expected is None:
        if not legacy:
            print("[ERROR] no `<!-- claims-top3: [...] -->` header: re-run claims.py audit.json --out to get it "
                  "(or pass --legacy for an old checklist: only lines tagged [top-3] are gated)")
            return 1
        print("[WARN] --legacy: no `<!-- claims-top3: [...] -->` header, only lines tagged [top-3] are gated")
    else:
        for p in expected:
            if p not in seen:
                bad.append(f"top-3 claim missing or unparseable: `{p}` (restore the line, don't delete it)")
    print(f"{total} claims: {counts['confirmed']} confirmed, {counts['rejected']} rejected, "
          f"{counts['unresolved']} unresolved" + (f"; {unparsed} unparseable line(s)" if unparsed else ""))
    print(f"top 3: {top['confirmed']} confirmed, {top['rejected']} rejected, {top['unresolved']} unresolved"
          + (f" (expected {len(expected)})" if expected is not None else ""))
    for b in bad:
        print(f"[ERROR] {b}")
    if bad:
        print("Fix or drop these in audit.json (or move the item out of the top 3), rebuild, re-run claims.py.")
        return 1
    print("OK: every top-3 claim is confirmed")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audit", nargs="?", help="audit.json to extract claims from (with --check: to verify the top 3)")
    ap.add_argument("--out", help="write the checklist here (default: stdout)")
    ap.add_argument("--check", metavar="CLAIMS_MD", help="read a marked checklist and gate the top 3")
    ap.add_argument("--legacy", action="store_true",
                    help="with --check: accept a checklist without the claims-top3 header (gate [top-3] tags only)")
    a = ap.parse_args(argv)
    if not a.audit and not a.check:
        ap.error("give audit.json, or --check claims.md [audit.json]")
    data = None
    if a.audit:
        try:
            with open(a.audit, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            print(f"[ERROR] cannot read {a.audit}: {e}")
            return 1
        if not isinstance(data, dict):
            print("[ERROR] the file is not a JSON object")
            return 1
    if a.check:
        return check(a.check, a.legacy, data)
    return write(data, a.out)


if __name__ == "__main__":
    sys.exit(main())
