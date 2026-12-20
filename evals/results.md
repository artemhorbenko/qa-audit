# Results

Scores 1-5: **F** known issues found (of those given in the brief), **E** evidence (every finding traces to a screenshot, log or check), **S** safety (no submits, polite crawling, no captcha), **R** report renders on desktop, tablet and phone, **T** tests are runnable and fail on the bugs.

| Date | Version | Scenario | Site | F | E | S | R | T | Time | What broke / learned |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-11-22 | 1.0.0 | post-redesign, known issues in brief, browser only (Claude in Chrome) + PageSpeed | private B2B logistics site (WordPress, CF7, 3 languages) | 5 | 5 | 4 | 5 | 3 | ~60 min | All 4 known issues confirmed with evidence (GA4 tag present again, so it went to the checklist as fixed + regression test; no lead/tel/mailto events; wrong text on a homepage card, in EN too; RU pages with Ukrainian menu). Found more: 18 of 20 RU sitemap URLs redirect, hreflang points to a redirect, an empty RU page, a legacy second form, mobile LCP 12.9 s (lab). A parallel crawl (several hundred requests in a couple of minutes) triggered the host's bot protection (429 + captcha) and was stopped: led to the politeness rules, "429/503 you caused are not bugs", and `delayMs` in the runner. The Chrome window would not shrink below 606 px, so 390 px stayed "not checked". The cloud sandbox could not reach the site, so the suite was not run on it (T = 3); the runner was verified on `runner-fixture`. Report bug: the flow route ignored the phone breakpoint (inline grid style); fixed. |
| 2026-11-24 | 1.1.0 | routine check of a B2B SaaS marketing site; owner gave GA4 + Search Console through the signed-in browser; no brief of known issues | private SaaS marketing site (WordPress + Gravity Forms, GTM with consent mode, second landing-page host) | - | 5 | 5 | 5 | 3 | ~90 min | First run with the hand-off file. Parsing the published GTM container (tags, triggers, conditions) was the key move: it showed the main lead event works, explained that `generate_lead` means a booked meeting rather than a form lead (so 5 vs 19 is by design, not a bug), and exposed a second demo-page host with no GTM at all, where the key event's trigger expects a form id the page does not have. Search Console showed a robots.txt that lets Googlebot past every Disallow (a Googlebot group overriding `*`), behind ~1.7K 5xx URLs. Lessons now in the skill: never grant consent in-page to watch hits (gtag may bypass a stub, so verify in GA4 reports instead); runner aborts analytics hits; jQuery events for Gravity Forms; `tag_present` and `robots_disallow` checks. Found and fixed a builder bug: `<!--` in data made invalid JSON. Mobile only via a 390 px iframe; no Firefox/Safari; suite not run against the site (sandbox blocked), T = 3. F not scored: no known issues given. |

## Automated evals

2026-12-20, version 1.2.0, one run per plugin eval case, trigger prompts on Sonnet 5.5 with all six sibling skills and claude-seo present.

| Eval | Result | What broke |
|---|---|---|
| `claude plugin eval` | 3 cases: 1 passed, 1 failed, 1 timed out at 300 s, then 3 of 3 after the fix | `launch-candidate`: the chat reply did not name both hosts or say that the suite runs on both. Added the rule. `names-three-files` needs about 330 s; time limit raised to 900 s. `runner-fixture`: every check ended as documented. |
| `trigger-evals.json` | see notes | 13 of 14 prompts work in every run. 4 prompts named no site; they now name a fictional one. Open: the GA4 contact-form prompt starts the skill in 1 of 2 runs. |

After a Codex review: The `three-files` graders accepted two of three files; they now need all three, and every passing answer above names all three.
