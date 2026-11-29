#!/usr/bin/env python3
"""PostToolUse hook: validate an audit.json right after Claude writes or edits it.

Reads the hook event JSON on stdin. When the edited file ends with `audit.json`, runs this
plugin's skills/*/scripts/validate_audit.py on it and hands the output to Claude as
`additionalContext` (Claude reads it next to the tool result). Silent for every other
file. Never blocks and never fails: it always exits 0, whatever goes wrong.

The same file ships in every plugin of the audit family. When several of them are
installed, each hook fires on the same write, so a hook stays silent when the audit.json
clearly belongs to another skill (top-level "skill" field, or the schema's own keys).
Standard library only.
"""
import glob
import json
import os
import subprocess
import sys

MAX_CHARS = 6000
# Top-level keys that tell the family's schemas apart (first match wins).
SIGNATURES = [
    ("competitor-teardown", lambda a: "criteria" in a or "products" in a),
    ("qa-audit", lambda a: "bugs" in a),
    ("ui-review", lambda a: "shots" in a or "maturity" in a),
    ("ux-review", lambda a: "persona" in a or "testplan" in a),
    ("seo-audit", lambda a: "checks" in a and "stage" in a),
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
    """Which skill wrote this audit.json, or None when it cannot tell."""
    try:
        with open(path, encoding="utf-8") as f:
            a = json.load(f)
    except (OSError, ValueError):
        return None  # broken JSON: every validator should speak up
    if not isinstance(a, dict):
        return None
    if isinstance(a.get("skill"), str):
        return a["skill"]
    for name, test in SIGNATURES:
        if test(a):
            return name
    return None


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
    owner = owner_of(path)
    if me and owner and owner != me:
        return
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
    say(f"validate_audit.py ({me or 'audit'}) on {path}: {verdict}.\n{out}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # a hook must never break the session
        try:
            say(f"audit validation hook failed quietly: {e}")
        except Exception:
            pass
    sys.exit(0)
