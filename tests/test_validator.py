#!/usr/bin/env python3
"""Validator regressions for the test suite: launch host mismatches are errors, suite regexes
are checked as JavaScript (the runner compiles them in Node). Standard library only.

Usage: python tests/test_validator.py   (exit 1 on a failure)
"""
import copy
import json
import pathlib
import sys

S = pathlib.Path(__file__).resolve().parent.parent / "plugins/qa-audit/skills/qa-audit"
sys.path.insert(0, str(S / "scripts"))
import validate_audit as v  # noqa: E402

BASE = json.loads((S / "assets/example-audit.en.json").read_text(encoding="utf-8"))
fails = []


def errors(mut):
    a = copy.deepcopy(BASE)
    mut(a)
    return v.validate(a, str(S / "assets"))[0]


def expect(name, mut, needle):
    err = errors(mut)
    if not any(needle in e for e in err):
        fails.append(f"{name}: expected an error with {needle!r}, got {err[:3]}")


if v.validate(copy.deepcopy(BASE), str(S / "assets"))[0]:
    fails.append("example should validate")


def launch(cand, base_live, suite_base):
    def m(a):
        a["launch"] = {"candidate": cand, "baseline": base_live, "ready": True}
        a["suite"]["baseline"] = suite_base
    return m


url = BASE["suite"]["baseURL"]
expect("candidate is not suite.baseURL", launch("https://new.other.example", None, None), "launch.candidate")
expect("suite.baseline is not launch.baseline", launch(url, "https://live.example", "https://other.example"), "launch.baseline")


def check(**kw):
    def m(a):
        a["suite"]["checks"].append({"id": "TX1", "type": "text", "url": "/", "selector": "h1", **kw})
    return m


expect("(?P< named group", check(pattern="(?P<x>a)"), "Python-only")
expect("(?i) inline flag", check(pattern="(?i)abc"), "Python-only")
expect("possessive", check(pattern="a++"), "Python-only")
expect("\\A anchor", lambda a: a["suite"].__setitem__("block", ["\\Aformspree"]), "Python-only")
expect("bad JS regex in allowWrite", lambda a: a["suite"].__setitem__("allowWrite", ["["]), "allowWrite")
expect("bad flags", check(pattern="x", flags="zz"), "flags")
if any("ignoreUrls" in e for e in errors(lambda a: a["suite"].__setitem__("ignoreUrls", ["/wp-json/?x"]))):
    fails.append("ignoreUrls are substrings, not regexes: '?x' must be accepted")
# review round 3
expect("catch-all allowWrite", lambda a: a["suite"].__setitem__("allowWrite", [".*"]), "matches any URL")
expect("suite.dismiss not a selector", lambda a: a["suite"].__setitem__("dismiss", 1), "suite.dismiss")
expect("click_event selector on a submit control",
       lambda a: a["suite"]["checks"].append({"id": "TX2", "type": "click_event", "url": "/", "selector": "button[type=submit]", "event": "x"}),
       "would submit")
expect("launch.blockers as an object",
       lambda a: a.__setitem__("launch", {"candidate": BASE["suite"]["baseURL"], "ready": False, "blockers": {"x": "y"}}), "launch.blockers")
expect("source without a name", lambda a: a["sources"][0].pop("name"), "sources[0].name")
expect("detail.code not a string", lambda a: next(iter(a["detail"].values())).__setitem__("code", 7), ".code")
expect("detail.owner as a list", lambda a: next(iter(a["detail"].values())).__setitem__("owner", []), ".owner")
expect("areas missing", lambda a: a.pop("areas"), "areas")
expect("NaN", lambda a: a["kpis"][0].__setitem__("v", float("nan")) if a.get("kpis") else a.__setitem__("x", float("inf")), "NaN")
if any("allowWrite" in e for e in errors(lambda a: a["suite"].__setitem__("allowWrite", ["^https://api\\.example\\.com/search$"]))):
    fails.append("a specific allowWrite endpoint must be accepted")

for f in fails:
    print("FAIL", f)
print("OK" if not fails else f"{len(fails)} failure(s)")
sys.exit(1 if fails else 0)
