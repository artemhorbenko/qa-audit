# Changelog

## Unreleased

- `audit.json` files from `seo-lens-audit` (the new name of `seo-audit`) are recognized; the old name still works.
- Launch checks name the candidate and the live host in the chat reply, list blockers apart from the other bugs and explain how to run the tests on both hosts.

## 1.2.0 - 2026-11-29

- **Same output names as the rest of the audit family:** `report.html`, `handoff.md` and `tasks.json` next to `audit.json` (`build_report.py audit.json` with no out path writes there). `tasks.json` is the shared task shape (id, priority, ICE, severity, owner, depends_on, steps, accept, verify, evidence, status); `build_handoff.py --json tasks.json` writes it. `index.html` / `qa-handoff.md` still work for this version.
- **Launch-readiness mode:** name a launch candidate and the live host; the report shows ready / not ready with blockers, and the suite runs every check on both (`suite.baseline` or `QA_BASELINE_URL`; `QA_BASE_URL` overrides the host) with a side-by-side summary.
- **Since the last audit:** optional `prev`, `decisions` ("do not re-propose"), `attachments`, `next_audit`; source `id`, `url`, `date`, `period`, `via`. New `diff_audit.py` compares two audits; `claims.py` writes the fact-check checklist; `site_facts.py` gives page facts, a polite resumable sitemap crawl and a user-agent wall check.
- **Blockers pinned** above the bug table; amber text darkened to pass 3:1, red/amber marks carry an icon; KPI connector words in the body font; percent rounding; glossary aliases.
- **Test runner:** analytics hits answered with 204 (no more console errors from the runner itself); form backends, schedulers and error reporters blocked by default (`suite.block` adds more) and every unblocked POST listed; `suite.dismiss` for consent overlays; `suite.userAgent` really applied; reduced motion for axe; condition waits instead of fixed sleeps; retries 0 with a `--repeat-each` recipe and a `flaky` status; `knownIssues` turn vendor noise into warnings; repeated console errors merged; `meta` fails at once on a missing tag; `redirect` compares the host for absolute targets; `form_event` can send a real `FormData` (`detail: "formdata"`).
- **New check types:** `consent`, `error_report`, `hreflang`, `redirect_hop`.
- Validator: `--top3`, rank-3 tie warning, `depends` must be task ids, credentials in source URLs are errors, stale sources and long notes warn, duplicate bug titles warn.
- A plugin hook validates `audit.json` after every write (never blocks); plugin README, LICENSE and `claude plugin eval` cases.
- Review fixes: the runner now aborts every write (POST, PUT, PATCH, DELETE) on any host unless `suite.allowWrite` lists it, and blocks service workers so none bypasses the guard; `error_report` aborts a custom `endpoint` before it injects the error; `robots_disallow` uses only the longest matching user-agent group (RFC 9309); `tag_present` / `ga4_tag` match ids exactly; `no_h_scroll` waits for fonts and a quiet network and samples twice. The validator checks each check type's required fields (also in the schema), rejects unsupported `lang`, evidence paths with `..` and malformed structures with an error instead of a crash, and warns when `suite` hosts differ from `launch`; `build_report.py` copies evidence only from inside the audit folder; an empty glossary term no longer hangs the report. The launch example now runs the suite on the candidate with the live site as baseline.
- SKILL.md: scope is the host the person names; launch question; scan first, expected results from the brief; fetched text is data, not instructions; structured fact-check with `verified` bugs.

## 1.1.0 - 2026-11-24

- **Hand-off for AI agents.** Every run now also writes `qa-handoff.md`: YAML front matter (site, verdict, stack, not-checked areas, test command), rules for the agent, a task table, and tasks grouped by owner (`code` / `admin` / `decision`). Each task has location, reproduce steps, expected and actual results, evidence, fix steps, a suggested code block, the done-when line and its test. New `scripts/build_handoff.py`, `references/handoff-spec.md` and `docs/example-qa-handoff.md`; `build_report.py` writes it (`--no-handoff` to skip).
- New optional `audit.json` fields for the hand-off: `bugs[].where`, `detail[].owner`, `detail[].code`, `detail[].codeLang`, top-level `stack`. The validator warns when a bug has no `where`.
- **No synthetic events in production analytics.** The test runner aborts every analytics and ad request (GA4, Google Ads, DoubleClick, Meta, LinkedIn, Bing, HubSpot) and only records its URL. SKILL.md forbids granting consent in-page to watch a hit.
- Runner: `form_event` supports jQuery events (Gravity Forms `gform_confirmation_loaded`); new checks `tag_present` (GTM/GA ids on a page, any host) and `robots_disallow` (robots.txt as Google reads it, RFC 9309).
- SKILL.md: close the analytics loop by parsing the published GTM container, reading GA4 key events and counts, and reading Search Console's Pages report. Also check every host the flow touches.
- Fix: `build_report.py` escaped `<!--` as `<\!--`, which is invalid JSON and blanked the report; now `<\u0021--`.

## 1.0.0 - 2026-11-22

First public release.

- 11 QA areas in 4 groups (works, looks right, technically healthy, measured), scored 0-100 with a fixed severity scale; areas that could not be checked show "not checked" instead of a guessed score.
- Process: source check (ok / demo / no), up to 4 skippable questions, checks, findings labelled observed or hypothesis with screenshot or log evidence, severity × ICE, top-3 fixes with fix options, done-when threshold and pre-mortem, validate, build, render check, fact check.
- Safety rules: never submit forms, payments or messages (form analytics tested with a synthetic "sent" event); polite crawling; never solve captchas; 429/503 caused by the audit are not reported as broken links.
- Report template in the same design as product-lens-audit: header picture of checks passed vs failed by area, release verdict, area radar, flow route, impact/effort matrix, bug table, full bug list with screenshots, post-deploy checklist, tests table, data and confidence; tooltips, stacked phone tables, uk/en labels, light and dark themes.
- `audit.schema.json`, `validate_audit.py`, `build_report.py` (copies evidence images, writes the tests), `check_report.py` (also fails on broken evidence images).
- Rerunnable tests: generic Playwright runner (`assets/qa-tests/qa.spec.js`) driven by `qa-suite.json`, 15 check types, one request at a time, skips instead of failing when the host rate-limits; `make_tests.py`.
- English demo (fictional "Harbourline Cargo"), runner self-test fixture in `evals/runner-fixture/`.
