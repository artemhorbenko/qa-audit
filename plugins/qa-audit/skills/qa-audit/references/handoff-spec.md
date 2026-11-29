# Hand-off for AI agents (`handoff.md`, `tasks.json`)

The report is for people; the hand-off is for the coding agent (Claude Code, Cursor, Codex…) that will implement the fixes. Same findings, same ids (BUG-01 = #1 in the report), written so an agent that never saw the report can act. `scripts/build_handoff.py audit.json out/handoff.md --json out/tasks.json` renders both from `audit.json`; `build_report.py` calls it. (`qa-handoff.md` is the old name, still written when the report is built as `index.html`.)

## Shape

1. **YAML front matter**: `type: qa-handoff`, `schema: 1`, site, environment, deploy, audited, verdict (`blocks-release` / `fix-before-next-deploy` / `fix-in-backlog` / `ready`), stack, tasks count and by severity, not-checked areas, tests folder and run command, report and tasks.json names, `launch_ready` and `next_audit` when set.
1a. **Launch readiness** first when `launch` is set: candidate, baseline, ready yes/no, blockers.
2. **Rules for the agent**: order, one commit per BUG id, no real submits or production analytics events, ask before `decision` tasks, verify `hypothesis` tasks first, done = threshold + test, rerun the suite.
3. **Tasks table**: id, severity, area, observed/hypothesis, owner, test, title.
4. **Tasks grouped by owner**: `code` (agent can change it in the repo), `admin` (needs an admin UI: CMS, GTM, GA4, Search Console, hosting), `decision` (needs the owner's answer or wording). Each task: title, type and ICE, where (url / selector / file / template / plugin / setting / tool), environment, reproduce steps, expected, actual, evidence as text, fix steps, suggested change (code block), options considered, done when, test with its `QA_ONLY` command, owner action, risk, pre-mortem.
Tasks with `verified: false` or `ev: hyp` are marked "verify first". `depends` shows as "Depends on".
5. **Since the last audit** (`prev`), **Decided — do not re-propose** (`decisions`), **post-deploy checklist** as a task list, **tests table**, **sources used** (with date, period, via), **attachments**, re-run date.

## tasks.json

The same tasks in the shape every skill of the audit family uses:

```json
{"skill": "qa-audit", "version": "1.2.0", "site": "https://example.com/", "audited": "2026-11-20",
 "launch": {"candidate": "…", "baseline": "…", "ready": false, "blockers": ["…"]},
 "tasks": [{"id": "BUG-01", "title": "…", "priority": 1, "ice": 648, "severity": "critical", "type": "bug",
            "owner": "code", "depends_on": [], "steps": ["…"], "accept": "done-when", "verify": "QA_ONLY=T06 npx playwright test",
            "evidence": ["shot: … (shots/02.jpg)"], "status": "open", "where": {}, "key": "…"}],
 "previous": [], "decisions": [], "next_audit": "2026-12-20"}
```

`priority` follows the report order (severity, then ICE); `status` is `open` or `verify-first`; `launch`, `previous`, `decisions`, `next_audit`, `where`, `key` and `code` appear only when set.

No icons, colours, tooltips or persuasive headings; one fact per line; text in the language of `audit.json` (write it in English when the implementing team or agent works in English).

## What to put in audit.json for a good hand-off

- `bugs[].where`: be exact. A selector the agent can grep for, the file or template, the plugin and setting, or the admin screen path (`GA4 → Admin → Events → Key events`).
- `detail[].owner`: `code`, `admin` or `decision`. Mark it `decision` whenever the fix needs a business fact (copy, prices, which language versions or pages stay).
- `detail[].code` + `codeLang`: the snippet, rule or config to apply. Prefer a complete replacement (the whole robots.txt, the whole redirect rule) over a description.
- `stack`: what you detected; say "inferred" when you deduced it (from file names, hosts) rather than saw it.
