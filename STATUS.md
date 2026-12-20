# Status

Living state of the work. Update at the end of every session. Public repo: no real site names, client data or private links here.

**Version:** 1.2.0 (2026-11-29, pushed 2026-11-30). Release-prep changes from 2026-12-20 are on `main` without a version bump.

## Done recently

- Versioning (maintainer decision 2026-12-21): no version bump until the marketplace release, which will be 1.0.0. No one else has installed the plugins yet.
- Release prep, part 2 (2026-12-20): private demo link replaced by fresh screenshots and the example hand-off. GitHub description and topics set. Version, tag and release: maintainer.
- Release prep (2026-12-20, local): plugin evals 3 of 3, trigger evals 13 of 14, runner fixture as documented; the launch reply names both hosts. Details in `evals/results.md`.
- Review round 2 (local): runner routes the whole browser context before the first navigation with one shared record (popups and new pages are guarded); OPTIONS (CORS preflight) passes like GET/HEAD; tag_present ignores ids in JS/HTML comments and needs a token boundary on both sides (`-` included); no_h_scroll samples the whole window and keeps the max; launch candidate/baseline host mismatch with the suite is an error; suite regexes are checked as JavaScript (Node when installed; Python-only syntax always rejected); `ignoreUrls` are substrings, as the runner uses them. Runner fixture F38-F40 added; `tests/test_validator.py` added.
- Review round 3 (Codex, local): runner cancels every form submit in the context and never clicks a submit control (click_event, consent, dismiss); catch-all `allowWrite` refused by validator and runner; suite.dismiss, launch.blockers, areas, detail.code/owner type-checked; shared core: site_facts refuses a redirect or sitemap entry from a public site into a local/private address; claims.py --check takes audit.json and fails when the top-3 header was edited; diff_audit gives a clean error on a non-object item; the hook validates a file whose unknown "skill" matches no schema (with a warning) instead of staying silent; NaN/Infinity rejected; source fields type-checked; credential URLs caught in userinfo and percent-encoded names.
- 1.2.0 (core v2): outputs `report.html` / `handoff.md` / `tasks.json` (old names kept one version), launch-readiness mode, `prev` / `decisions` / `attachments` / `next_audit`, source metadata, blockers strip, amber contrast fix; shared `site_facts.py`, `diff_audit.py`, `claims.py`, validation hook, shared data-sources block; plugin README, LICENSE, 3 plugin eval cases.
- Runner fixes from the two 29 Nov runs: candidate vs baseline, UA order, analytics 204 (no runner console noise), default block list + `suite.block`, `suite.dismiss`, `form_event` FormData, condition waits, retries 0 + flaky status, `knownIssues`, `meta` timeout, redirect host compare; new types `consent`, `error_report`, `hreflang`, `redirect_hop`. Runner fixture: 36 checks, all expected results confirmed with Playwright 1.65 (bundled Chromium); the old runner fails F17/F18/F29 on the same fixture.

- 1.1.0: hand-off file for AI coding agents (`qa-handoff.md`, `build_handoff.py`, `references/handoff-spec.md`), tasks grouped by owner (code / admin / decision) with location, fix code, done-when and test.
- Test runner aborts every analytics and ad hit, so synthetic events never reach production data; new checks `tag_present` and `robots_disallow`; `form_event` supports Gravity Forms (jQuery events).
- SKILL.md: read the published GTM container, GA4 key events and Search Console's Pages report (all read-only) to close the analytics loop.
- Fixed `build_report.py` escaping `<!--` into invalid JSON.
- 1.0.0: skill, report template in the product-lens-audit design, generic Playwright runner with 15 check types, English demo (fictional), runner fixture.
- Test runs: WordPress logistics site after a redesign; B2B SaaS marketing site with GA4 and Search Console access. See `evals/results.md`.
- Repo docs: `CLAUDE.md`, `STATUS.md`.

## In progress

- Nothing open in this repo.

## Next

1. Maintainer: review and push the 1.2.0 commits; re-publish the public demo from `example-audit.en.json` if wanted (template changed), and optionally a second demo from `example-audit-launch.en.json`.
2. Remove the `index.html` / `qa-handoff.md` aliases in 1.3.0.
3. Shared core: `claims.py` picks the top 3 by ICE only, while qa-audit ranks severity first; make the core helper severity-aware (edit in `_research/core`, re-copy to all six repos).
4. Not done from the research (S/M, next): `single_hit` check (one action → one hit per destination), bug signatures with `occ[]` merged by the validator, `skipReason` shown in the report's coverage block, `title_language` type (today: `no_text` with `selector: "title"`), runner `--repeat-each` result import into `tests[].st`.
5. Run `claude plugin eval` on `plugins/qa-audit/evals/` and log the result in `evals/results.md`. Done 2026-12-20, see `evals/results.md`.
6. Maintainer: create git tags v1.0.0, v1.1.0 and v1.2.0 and a GitHub Release (the session cannot push tags).
7. Run a generated suite against a live site from a machine that can reach it (local or CI), then fix selector drift and update `tests[].st` from real results.
8. Test in Claude Code desktop and in the Claude app (upload the ZIP); run the trigger evals from `evals/trigger-evals.json` with the skill-creator skill.
9. Open roadmap items: `--handoff-lang`, and an eval in which an agent fixes the runner fixture from the hand-off alone.
10. Test on e-commerce (WooCommerce cart without checkout) and on a site with HubSpot forms.

## Open questions

- Should the WordPress QA service run `qa-suite.json` from a deploy hook or from scheduled CI?
- Is a public case study possible on a real site (owner consent needed)?
- Port the hand-off format back into product-lens-audit's shared core, or keep each skill's own?

## Links

- Public demo: EN https://claude.ai/artifact/4mXJrvNQ9Mb5NGobzLibgs (fictional "Harbourline Cargo"; the maintainer shares it publicly)
- Example hand-off: `docs/example-handoff.md`, `docs/example-tasks.json`
- Roadmap: `ROADMAP.md`
