#!/usr/bin/env python3
"""Compare two audit.json files from this skill family and say what changed.

Usage: python diff_audit.py old.json new.json [--md diff.md]

Works for every skill's schema (fields that are missing are skipped):
  - KPI values (kpis[], matched by key or label), leaks/funnel values, checks status/value
  - lens / area scores (lenses[], areas[]: s, pass/fail/warn)
  - ranked items (ops[] or bugs[]): added, removed, moved in report rank (the skills' order:
    qa bugs by severity then ICE; ux ops by ICE then numeric sev; ui and others by ICE;
    ties keep file order; the `skill` field picks the rule, else the schema)
    (matched by `key` when both sides have one, else by `id`, else by title similarity)
  - teardown cells (criteria[].cells[product].v / .t), criteria and products added/removed
  - a ready-to-paste `prev` array for the new audit.json (st: open/new/fixed — check each one;
    unique ids from `key`, then `id`, else positional with a warning; no `src`)

Markdown goes to stdout, or to --md. Standard library only. Exit 1 on unreadable input.
"""
import argparse
import difflib
import json
import os
import re
import sys

SIMILAR = 0.72  # title similarity needed to call two items the same


def norm(s):
    s = str(s or "").lower()
    s = re.sub(r"[\W_]+", " ", s, flags=re.UNICODE)
    return " ".join(s.split())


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


def ranked(items, audit=None):
    """{index: rank (1-based)} in the skill's report order (see rank_order)."""
    return {i: r + 1 for r, i in enumerate(rank_order(items, audit))}


def item_list(a):
    for name in ("ops", "bugs"):
        if isinstance(a.get(name), list) and a[name]:
            bad = [i for i, x in enumerate(a[name]) if not isinstance(x, dict)]
            if bad:
                raise ValueError(f"{name}[{bad[0]}] is not an object; run validate_audit.py first")
            return name, a[name]
    for name, v in a.items():  # any other ranked list
        if isinstance(v, list) and v and all(isinstance(x, dict) and {"I", "C", "E"} <= set(x) for x in v):
            return name, v
    return None, []


def match(old, new, title_key="t"):
    """Pairs (old_i, new_i) by key, then id, then title (exact, then similar). Returns pairs, unmatched old, new."""
    pairs, used_o, used_n = [], set(), set()
    for field in ("key", "id"):
        idx = {}
        for j, n in enumerate(new):
            if n.get(field) not in (None, ""):
                idx.setdefault(n[field], j)
        for i, o in enumerate(old):
            j = idx.get(o.get(field)) if o.get(field) not in (None, "") else None
            if j is not None and i not in used_o and j not in used_n:
                pairs.append((i, j, field))
                used_o.add(i)
                used_n.add(j)
    for i, o in enumerate(old):
        if i in used_o:
            continue
        for j, n in enumerate(new):
            if j not in used_n and norm(o.get(title_key)) and norm(o.get(title_key)) == norm(n.get(title_key)):
                pairs.append((i, j, "title"))
                used_o.add(i)
                used_n.add(j)
                break
    cands = []
    for i, o in enumerate(old):
        if i in used_o:
            continue
        for j, n in enumerate(new):
            if j in used_n:
                continue
            r = difflib.SequenceMatcher(None, norm(o.get(title_key)), norm(n.get(title_key))).ratio()
            if r >= SIMILAR:
                cands.append((r, i, j))
    for r, i, j in sorted(cands, reverse=True):
        if i not in used_o and j not in used_n:
            pairs.append((i, j, f"similar {r:.2f}"))
            used_o.add(i)
            used_n.add(j)
    return pairs, [i for i in range(len(old)) if i not in used_o], [j for j in range(len(new)) if j not in used_n]


def esc(s):
    return str(s if s is not None else "—").replace("|", "\\|").replace("\n", " ")


def keyed(lst, *fields):
    out = {}
    for x in lst or []:
        if not isinstance(x, dict):
            continue
        for f in fields:
            if x.get(f) not in (None, ""):
                out.setdefault(norm(x[f]) if f in ("l", "t", "k", "n") else x[f], x)
                break
    return out


def diff_values(title, old, new, fields, label_fields, vals):
    """Generic table for lists matched by label: rows where any of `vals` changed."""
    o, n = keyed(old, *fields), keyed(new, *fields)
    rows, added, removed = [], [k for k in n if k not in o], [k for k in o if k not in n]
    for k in o:
        if k in n:
            ch = [(v, o[k].get(v), n[k].get(v)) for v in vals if o[k].get(v) != n[k].get(v)]
            if ch:
                lab = next((o[k].get(f) for f in label_fields if o[k].get(f)), k)
                rows.append((lab, ch))
    if not (rows or added or removed):
        return []
    out = [f"## {title}", ""]
    if rows:
        out += ["| Item | Field | Old | New |", "|---|---|---|---|"]
        for lab, ch in rows:
            for v, a, b in ch:
                delta = ""
                if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
                    delta = f" ({b - a:+g})"
                out.append(f"| {esc(lab)} | {v} | {esc(a)} | {esc(b)}{delta} |")
    for k in added:
        lab = next((n[k].get(f) for f in label_fields if n[k].get(f)), k)
        out.append(f"- added: {esc(lab)}")
    for k in removed:
        lab = next((o[k].get(f) for f in label_fields if o[k].get(f)), k)
        out.append(f"- removed: {esc(lab)}")
    return out + [""]


def diff_cells(old, new):
    out = []
    po = {p.get("id"): p.get("name", p.get("id")) for p in old.get("products") or []}
    pn = {p.get("id"): p.get("name", p.get("id")) for p in new.get("products") or []}
    for pid in pn.keys() - po.keys():
        out.append(f"- product added: {esc(pn[pid])}")
    for pid in po.keys() - pn.keys():
        out.append(f"- product removed: {esc(po[pid])}")
    co = {c.get("id") or norm(c.get("k")): c for c in old.get("criteria") or []}
    cn = {c.get("id") or norm(c.get("k")): c for c in new.get("criteria") or []}
    for cid in cn.keys() - co.keys():
        out.append(f"- criterion added: {esc(cn[cid].get('k', cid))}")
    for cid in co.keys() - cn.keys():
        out.append(f"- criterion removed: {esc(co[cid].get('k', cid))}")
    rows = []
    for cid in co.keys() & cn.keys():
        a, b = co[cid].get("cells") or {}, cn[cid].get("cells") or {}
        for pid in sorted(set(a) | set(b)):
            x, y = a.get(pid) or {}, b.get(pid) or {}
            if x.get("v") != y.get("v") or x.get("t") != y.get("t"):
                note = "value" if x.get("v") != y.get("v") else "text only"
                rows.append(f"| {esc(cn[cid].get('k', cid))} | {esc(pn.get(pid, po.get(pid, pid)))} | "
                            f"{esc(x.get('v'))} → {esc(y.get('v'))} | {note} | {esc(y.get('t'))} |")
            elif x and x.get("s") != y.get("s"):
                pass  # source changed, same claim: the fact-checker re-confirms via claims.py
    if not (out or rows):
        return []
    res = ["## Teardown cells", ""] + out
    if rows:
        res += ["", "| Criterion | Product | Value | Change | New text |", "|---|---|---|---|---|"] + rows
    return res + [""]


def prev_suggestion(name, old_items, new_items, pairs, gone, fresh, old_rank, new_rank):
    """Rows for the new audit.json's `prev`. Returns (rows, positional_ids).

    Every row has a unique non-empty id and t and no `src` (validators check src against the
    new file's sources[]; add one by hand if you want it). Ids prefer `key`, then `id`; the
    positional fallback (T01, BUG-02 …) is listed in positional_ids because it does not map
    reliably between runs.
    """
    prefix = {"ops": "T", "bugs": "BUG-"}.get(name, "X")
    out, used, positional = [], set(), []

    def pid(cands, idx, where):
        base = next((str(c) for c in cands if c not in (None, "")), None)
        if base is None:
            base = f"{prefix}{idx + 1:02d}" if where == "new" else f"old-{prefix}{idx + 1:02d}"
            positional.append(base)
        uid, n = base, 2
        while uid in used:
            uid, n = f"{base}-{n}", n + 1
        used.add(uid)
        return uid

    def title(it):
        return str(it.get("t") or it.get("key") or it.get("id") or "(untitled)")

    for i, j, how in sorted(pairs, key=lambda p: new_rank[p[1]]):
        o, n = old_items[i], new_items[j]
        out.append({"id": pid((n.get("key"), o.get("key"), n.get("id"), o.get("id")), j, "new"), "t": title(n),
                    "st": "open", "note": f"still listed: rank {old_rank[i]} → {new_rank[j]}"})
    for i in sorted(gone, key=old_rank.get):
        o = old_items[i]
        out.append({"id": pid((o.get("key"), o.get("id")), i, "old"), "t": title(o), "st": "fixed",
                    "note": "CHECK: not in the new list — fixed, partial, na or decided?"})
    for j in sorted(fresh, key=new_rank.get):
        n = new_items[j]
        out.append({"id": pid((n.get("key"), n.get("id")), j, "new"), "t": title(n), "st": "new", "note": ""})
    return out, positional


def diff(old, new, old_name="old", new_name="new"):
    md = [f"# What changed: {os.path.basename(old_name)} → {os.path.basename(new_name)}", ""]
    for f in ("checked", "audited", "date"):
        if old.get(f) or new.get(f):
            md.append(f"- {f}: {old.get(f, '—')} → {new.get(f, '—')}")
    md.append("")
    md += diff_values("KPIs", old.get("kpis"), new.get("kpis"), ("key", "id", "l"), ("l",), ("v", "src"))
    md += diff_values("Leaks", old.get("leaks"), new.get("leaks"), ("key", "l"), ("l",), ("v", "b", "t"))
    md += diff_values("Funnel", old.get("funnel"), new.get("funnel"), ("key", "l"), ("l",), ("n",))
    md += diff_values("Lens scores", old.get("lenses"), new.get("lenses"), ("i", "k"), ("k", "n"), ("s",))
    md += diff_values("Area scores", old.get("areas"), new.get("areas"), ("i", "k"), ("k", "n"),
                      ("s", "pass", "fail", "warn"))
    md += diff_values("Checks", old.get("checks"), new.get("checks"), ("key", "id", "t", "l"), ("t", "l"),
                      ("st", "v"))
    md += diff_values("Tests", old.get("tests"), new.get("tests"), ("id", "t"), ("t",), ("st",))
    md += diff_cells(old, new)

    name, oi = item_list(old)
    name2, ni = item_list(new)
    name = name or name2
    prev, positional = [], []
    if oi or ni:
        orank, nrank = ranked(oi, old), ranked(ni, new)
        pairs, gone, fresh = match(oi, ni)
        md += [f"## Ranked items ({name})", "",
               f"{len(pairs)} carried over, {len(fresh)} new, {len(gone)} gone.", ""]
        moved = [(i, j, how) for i, j, how in pairs if orank[i] != nrank[j]]
        if moved:
            md += ["| Item | Rank old → new | ICE old → new | Matched by |", "|---|---|---|---|"]
            for i, j, how in sorted(moved, key=lambda p: nrank[p[1]]):
                md.append(f"| {esc(ni[j].get('t'))} | {orank[i]} → {nrank[j]} | {ice(oi[i])} → {ice(ni[j])} | {how} |")
            md.append("")
        if fresh:
            md.append("New:")
            md += [f"- #{nrank[j]} {esc(ni[j].get('t'))} (ICE {ice(ni[j])})" for j in sorted(fresh, key=nrank.get)]
            md.append("")
        if gone:
            md.append("Gone (fixed, dropped or reworded? check before marking fixed):")
            md += [f"- was #{orank[i]} {esc(oi[i].get('t'))}" for i in sorted(gone, key=orank.get)]
            md.append("")
        weak = [(i, j, how) for i, j, how in pairs if how.startswith("similar")]
        if weak:
            md.append("Matched by similar title (confirm these are the same item, or add a stable `key`):")
            md += [f"- {esc(oi[i].get('t'))} ≈ {esc(ni[j].get('t'))} ({how})" for i, j, how in weak]
            md.append("")
        prev, positional = prev_suggestion(name, oi, ni, pairs, gone, fresh, orank, nrank)
    if old.get("prev"):
        md += [f"Note: the old file already had {len(old['prev'])} `prev` rows; carry any still-open ones.", ""]
    md += ["## Suggested `prev` for the new audit.json", "",
           "Review every `st` (fixed | partial | open | new | na | decided) before pasting.",
           f"TODO: rows carry no `src`; to cite the previous run, add it to sources[] (e.g. "
           f"{os.path.basename(old_name)}) and set `src` to that id.", ""]
    if positional:
        md += [f"[WARN] {len(positional)} row(s) use positional ids ({', '.join(positional[:6])}"
               f"{' …' if len(positional) > 6 else ''}): the items have no `key` or `id`, so the mapping "
               "between runs is unreliable. Give findings a stable `key` in both runs.", ""]
    md += ["```json", json.dumps(prev, ensure_ascii=False, indent=2), "```", ""]
    return "\n".join(md)


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            a = json.load(f)
    except (OSError, ValueError) as e:
        print(f"[ERROR] cannot read {path}: {e}", file=sys.stderr)
        sys.exit(1)
    if not isinstance(a, dict):
        print(f"[ERROR] {path} is not a JSON object", file=sys.stderr)
        sys.exit(1)
    return a


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old")
    ap.add_argument("new")
    ap.add_argument("--md", help="write the Markdown here instead of stdout")
    a = ap.parse_args(argv)
    try:
        text = diff(load(a.old), load(a.new), a.old, a.new)
    except ValueError as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1
    if a.md:
        with open(a.md, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"wrote {a.md}", file=sys.stderr)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
