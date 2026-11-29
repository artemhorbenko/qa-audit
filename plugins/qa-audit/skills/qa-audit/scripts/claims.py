#!/usr/bin/env python3
"""List every checkable claim in an audit.json as a checklist for the fact-checker.

Usage:
  python claims.py audit.json [--out claims.md]   write the checklist (stdout without --out)
  python claims.py --check claims.md              read it back; exit 1 if a top-3 claim is
                                                  unresolved or rejected

A claim is any text field that contains a digit or a quotation, plus every KPI, leak,
funnel and check value. Each line carries its JSON path, the cited source (the nearest
`src` / `s` / `source` field, resolved against `sources[]` by id or name) and a status
for the fact-checker to set:

  - [ ] `ops[0].t` [top-3] · Show a price on 3 of 5 pages · Pricing page (2026-11-20) · status: unresolved

Set `status:` to confirmed, rejected or unresolved (a short note may follow, e.g.
"status: rejected (page says 11, not 12)") and tick the box when done. Top-3 = the three
highest-ICE ops/bugs (ties keep file order), with their `detail` and `plans` entries.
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
LINE = re.compile(r"^- \[( |x|X)\] `([^`]+)`(\s+\[top-3\])?\s+·\s+(.*?)\s+·\s+status:\s*([A-Za-z-]+)(.*)$")


def ice(o):
    try:
        return int(o.get("I", 0)) * int(o.get("C", 0)) * int(o.get("E", 0))
    except (TypeError, ValueError, AttributeError):
        return 0


SEV_ORDER = ["blocker", "critical", "major", "minor", "trivial"]


def rank_key(items, i):
    """qa-audit ranks bugs by severity first (string sev), every other skill by ICE."""
    it = items[i]
    sev = it.get("sev") if isinstance(it, dict) else None
    s = SEV_ORDER.index(sev) if isinstance(sev, str) and sev in SEV_ORDER else len(SEV_ORDER)
    return (s, -ice(it), i)


def top3_prefixes(a):
    for name in ("ops", "bugs"):
        items = a.get(name)
        if isinstance(items, list) and items:
            order = sorted(range(len(items)), key=lambda i: rank_key(items, i))[:3]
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
    return "no source cited"


def clean(s, n=220):
    s = " ".join(str(s).split()).replace("`", "'")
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
            if DIGIT.search(o) or QUOTE.search(o):
                out.append((path, clean(o), cite(stack, idx)))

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


def write(a, out_path):
    tops = top3_prefixes(a)

    def is_top(p):
        return any(p == t or p.startswith(t + ".") or p.startswith(t + "[") for t in tops)

    claims = extract(a)
    top = [c for c in claims if is_top(c[0])]
    rest = [c for c in claims if not is_top(c[0])]
    lines = ["# Claims to fact-check", "",
             f"{len(claims)} claims ({len(top)} in the top 3). For each line set `status:` to confirmed, rejected "
             "or unresolved, citing the cached source. Unresolved or rejected claims cannot stay in the top 3: "
             "fix or drop them in audit.json, rebuild, and re-run this script.", "",
             "## Top 3", ""]
    lines += [f"- [ ] `{p}` [top-3] · {c} · {s} · status: unresolved" for p, c, s in top] or ["(none)"]
    lines += ["", "## Everything else", ""]
    lines += [f"- [ ] `{p}` · {c} · {s} · status: unresolved" for p, c, s in rest] or ["(none)"]
    text = "\n".join(lines) + "\n"
    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"wrote {out_path}: {len(claims)} claims, {len(top)} in the top 3", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


def check(path):
    counts = {s: 0 for s in STATUSES}
    top = {s: 0 for s in STATUSES}
    bad, odd = [], 0
    with open(path, encoding="utf-8") as f:
        for ln in f:
            m = LINE.match(ln.rstrip("\n"))
            if not m:
                continue
            st = m.group(5).lower()
            if st not in STATUSES:
                odd += 1
                print(f"[WARN] unknown status '{st}' for `{m.group(2)}`: counted as unresolved")
                st = "unresolved"
            counts[st] += 1
            if m.group(3):
                top[st] += 1
                if st != "confirmed":
                    bad.append((m.group(2), st, m.group(4)))
    total = sum(counts.values())
    if not total:
        print(f"[ERROR] no checklist lines found in {path}")
        return 1
    print(f"{total} claims: {counts['confirmed']} confirmed, {counts['rejected']} rejected, "
          f"{counts['unresolved']} unresolved")
    print(f"top 3: {top['confirmed']} confirmed, {top['rejected']} rejected, {top['unresolved']} unresolved")
    for p, st, c in bad:
        print(f"[ERROR] top-3 claim {st}: `{p}` · {c}")
    if bad:
        print("Fix or drop these in audit.json (or move the item out of the top 3), rebuild, re-run claims.py.")
        return 1
    print("OK: every top-3 claim is confirmed")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audit", nargs="?", help="audit.json to extract claims from")
    ap.add_argument("--out", help="write the checklist here (default: stdout)")
    ap.add_argument("--check", metavar="CLAIMS_MD", help="read a marked checklist and gate the top 3")
    a = ap.parse_args(argv)
    if a.check:
        return check(a.check)
    if not a.audit:
        ap.error("give audit.json, or --check claims.md")
    try:
        with open(a.audit, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        print(f"[ERROR] cannot read {a.audit}: {e}")
        return 1
    if not isinstance(data, dict):
        print("[ERROR] the file is not a JSON object")
        return 1
    return write(data, a.out)


if __name__ == "__main__":
    sys.exit(main())
