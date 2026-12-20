#!/usr/bin/env python3
"""PostToolUse hook: validate an audit.json right after Claude writes or edits it.

Reads the hook event JSON on stdin. When the edited file ends with `audit.json`, runs this
plugin's skills/*/scripts/validate_audit.py on it and hands the output to Claude as
`additionalContext` (Claude reads it next to the tool result). Silent for every other
file. Never blocks and never fails: it always exits 0, whatever goes wrong.

The same file ships in every plugin of the audit family. When several of them are
installed, each hook fires on the same write, so a hook stays silent when the audit.json
clearly belongs to another skill of the family (top-level "skill" naming one of FAMILY,
or the schema's own keys). An unrecognized "skill" value falls back to the schema keys: the
plugin whose schema matches validates (with a one-line warning), every other one stays silent;
when no schema matches either (a typo in "skill" on a half-written file), every plugin validates
with the warning: a typo must never switch validation off.
Standard library only.
"""
import glob
import json
import os
import subprocess
import sys

MAX_CHARS = 6000
FAMILY = ("product-lens-audit", "seo-lens-audit", "qa-audit", "ui-review", "ux-review", "competitor-teardown")
# Old skill names that audit.json files and installed plugins may still carry.
RENAMED = {"seo-audit": "seo-lens-audit"}
# Top-level keys that tell the family's schemas apart (first match wins).
SIGNATURES = [
    ("competitor-teardown", lambda a: "criteria" in a or "products" in a),
    ("qa-audit", lambda a: "bugs" in a),
    ("ui-review", lambda a: "shots" in a or "maturity" in a),
    ("ux-review", lambda a: "persona" in a or "testplan" in a),
    ("seo-lens-audit", lambda a: "checks" in a and "stage" in a),
    ("product-lens-audit", lambda a: "stage" in a or "funnel" in a),
]


def say(text):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}))


def plugin_root():
    root = os.environ.get("CLAUDE_PLUGIN_ROOT")
    if root and os.path.isdir(root):
        return root
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def plugin_name(root):
    try:
        with open(os.path.join(root, ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
            return json.load(f).get("name")
    except (OSError, ValueError):
        return None


def owner_of(path):
    """(owner, unknown_skill): which family skill this audit.json belongs to (None when it cannot
    tell), and the top-level "skill" value when it is not a family name. With an unknown value
    the owner comes from the schema signature (None when none matches: everybody validates)."""
    try:
        with open(path, encoding="utf-8") as f:
            a = json.load(f)
    except (OSError, ValueError):
        return None, None  # broken JSON: every validator should speak up
    if not isinstance(a, dict):
        return None, None
    skill = a.get("skill")
    if isinstance(skill, str):
        name = RENAMED.get(skill.strip(), skill.strip())
        if name in FAMILY:
            return name, None
    unknown = str(skill) if skill not in (None, "") else None
    for name, test in SIGNATURES:
        if test(a):
            return name, unknown
    # No signature: validated by every plugin (better twice than never), with the unknown-skill
    # warning when "skill" holds a non-family value (most likely a typo).
    return None, unknown


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    ti = event.get("tool_input") or {}
    tr = event.get("tool_response") if isinstance(event.get("tool_response"), dict) else {}
    path = ti.get("file_path") or ti.get("path") or tr.get("filePath") or ""
    if not path.endswith("audit.json"):
        return
    if not os.path.isabs(path):
        path = os.path.join(event.get("cwd") or os.getcwd(), path)
    if not os.path.exists(path):
        return
    root = plugin_root()
    me = plugin_name(root)
    me = RENAMED.get(me, me)
    owner, unknown = owner_of(path)
    if owner and owner != me and (me or unknown):
        return
    how = f"its keys match {me}, so it was validated here" if owner else \
        "its keys match no skill either, so it was validated here anyway (fix \"skill\")"
    note = (f"\n[WARN] audit.json has \"skill\": \"{unknown[:60]}\", which is not a skill of this family "
            f"({', '.join(FAMILY)}); {how}.") if unknown else ""
    validators = sorted(glob.glob(os.path.join(root, "skills", "*", "scripts", "validate_audit.py")))
    if not validators:
        say(f"{me or 'audit'} hook: no skills/*/scripts/validate_audit.py under {root}; run the validator by hand.")
        return
    try:
        r = subprocess.run([sys.executable, validators[0], path], capture_output=True, text=True, timeout=60)
        out = (r.stdout + r.stderr).strip()
        verdict = "errors: fix them before building the report" if r.returncode else "no errors"
    except Exception as e:  # timeout, missing interpreter, anything
        say(f"{me or 'audit'} hook could not run validate_audit.py ({e}); run it by hand.")
        return
    if len(out) > MAX_CHARS:
        out = out[:MAX_CHARS] + "\n… (truncated; run validate_audit.py for the full list)"
    say(f"validate_audit.py ({me or 'audit'}) on {path}: {verdict}.{note}\n{out}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # a hook must never break the session
        try:
            say(f"audit validation hook failed quietly: {e}")
        except Exception:
            pass
    sys.exit(0)
