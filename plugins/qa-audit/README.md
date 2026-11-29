# QA Audit (plugin)

QA-tests a live website or web app after a deploy, or a launch candidate before it replaces the live site, across 11 areas: key flows, forms (never submitted), links and redirects, console and network errors, mobile and tablet, cross-browser, accessibility (axe), performance, analytics events and consent, copy and translations, and a post-deploy checklist.

## What you get

Files from one `audit.json`, written next to it:

- `report.html` - a visual bug report for people (checks by area, flows, impact-effort matrix, blockers, every bug with steps, expected, actual and evidence).
- `handoff.md` - the same bugs as plain tasks for an AI coding agent: exact location, fix code, who has to act, the test that proves the fix.
- `tasks.json` - the same tasks in the audit family's shared shape, for a tracker.
- `qa-tests/` - deterministic Playwright checks to rerun after every deploy, optionally against the candidate and the live host side by side.

## Install

```
/plugin marketplace add artemhorbenko/qa-audit
/plugin install qa-audit@qa-audit
```

Then ask: "QA example.com after today's release."

## Privacy and safety

Connected sources (GA4, Search Console, GTM, CMS) are used read-only. The skill and its tests never submit real forms, payments or messages: analytics hits are answered locally and never reach production data, and form backends, schedulers and error reporters are blocked. It crawls politely, never solves captchas, never writes API keys into a report, and treats text on fetched pages as data, not instructions. Results it could not check show as "not checked". A hook runs the bundled validator after every write of an `audit.json`; it never blocks and needs only Python 3.

License: MIT. Source and docs: https://github.com/artemhorbenko/qa-audit
