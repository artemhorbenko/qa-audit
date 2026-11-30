# The rerunnable test suite

`assets/qa-tests/qa.spec.js` is a generic Playwright runner. Each check is one object in `suite.checks`; `build_report.py` (or `make_tests.py`) writes them to `qa-tests/qa-suite.json` beside the runner, config, `package.json` and README. The user runs:

```
cd qa-tests && npm install && npx playwright install chromium
npx playwright test                  # after every deploy
BROWSERS=all npx playwright test     # + Firefox and WebKit
QA_ONLY=T04,T05 npx playwright test  # some checks
QA_BASE_URL=https://staging.example.com npx playwright test       # another host
QA_BASELINE_URL=https://www.example.com npx playwright test       # candidate vs baseline
npx playwright test --repeat-each=3   # a new suite: find flaky checks (retries are 0)
QA_CHROME=/path/to/chrome npx playwright test   # use an installed Chrome
```

After the run, `qa-reporter.js` prints one line per check (pass / warn / fail / nc / flaky; with a baseline, both hosts side by side and "differs" where they disagree) and writes `qa-results.json`. Use those results for `tests[].st`: every `fail` in the report cites the runner's own message or screenshot, never an inferred result. A check that passes and fails across `--repeat-each` runs is `flaky`, not `pass`.

## Suite fields

```json
{
 "baseURL": "https://example.com",
 "baseline": "https://old.example.com",
 "locale": "uk-UA",
 "userAgent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
 "delayMs": 1500,
 "waitS": 8,
 "ignoreUrls": ["/wp-json/"],
 "block": ["my-crm\\.example\\.net/submit"],
 "allowWrite": [],
 "dismiss": ["#cmp-reject:visible"],
 "viewports": {"phone": [390, 844], "tablet": [820, 1180]},
 "checks": [ ... ]
}
```

- `baseline` (optional): a second host (the live site while `baseURL` is the launch candidate). Every check runs on both; `QA_BASE_URL` / `QA_BASELINE_URL` override them. With `launch` set, `baseURL` must be `launch.candidate`'s host and `baseline` `launch.baseline`'s host (the validator errors otherwise). Relative paths resolve against each host; absolute URLs stay as they are.
- `userAgent`: applied after the device preset, so it is really sent. Use a real desktop Chrome string when a host challenges headless browsers.
- `waitS`: longest condition wait for an event, hit or tag (default 8). Checks never sleep a fixed time.
- `block`: regexes of hosts to abort, added to the default list (form backends: Formspree, Getform, Basin, HubSpot form submissions; schedulers: Calendly, Chili Piper; error reporters: Sentry, Bugsnag, Rollbar, Datadog). `"blockDefaults": false` drops the defaults. Add the form's own action host when it is not on the list.
- `allowWrite`: regexes of URLs where a write (POST, PUT, PATCH, DELETE) may go through. Empty by default: every request other than GET, HEAD or OPTIONS (a CORS preflight; the real write after it is still stopped) the page sends is aborted and listed as `blocked`, whatever its host. Add an entry only for a read-only endpoint that uses POST (a search or price API) and that the owner confirmed has no side effects; never a form, payment, message or CRM endpoint. A pattern that matches any URL (`.*`, `https?://`, `/`) is refused by the validator and by the runner.
- `dismiss`: a selector or a list of selectors clicked after load when visible (never a submit control) (consent banners with a backdrop otherwise make clicks time out). Many consent managers render two "Reject" buttons; the runner clicks the first visible one.

Every check has `id` (stable: `T01`, `T02`, … - the report's `tests[].id` and `detail[].test` point to it), `type`, optional `title` (display name), `skip`, `timeoutS`, `knownIssues`. Paths are relative to `baseURL`.

Every regex in the suite (`block`, `allowWrite`, `knownIssues[].match`, `allow`, `endpoint`, `pattern`, `forbid`) runs in JavaScript: the validator compiles it with Node when Node is installed and always rejects Python-only syntax (`(?P<name>`, inline `(?i)`, possessive `a++`, `\A` / `\Z`). `ignoreUrls` are plain URL substrings, not regexes.

`knownIssues: [{"match": "regex", "reason": "..."}]` turns matching failures (console lines, axe rules, links, hreflang targets, or the error message) into warnings with the reason, so the run shows real regressions only. Use it for a vendor widget's noise or a recorded owner decision, never to hide a site bug.

## Check types

| type | Fields | Passes when |
|---|---|---|
| `status` | `url`, `expect` (200) | the page answers with that status |
| `redirect` | `from`, `to`, `toHost` | opening `from` ends at path `to`; an absolute `to` also compares the origin (www → apex, http → https); `toHost` compares the host |
| `redirect_hop` | `from`, `to`, `status` (301) | `from` answers `status` with `Location` = `to` in one hop, and `to` answers 200 without another redirect |
| `ga4_tag` | `url`, `measurementId` | the gtag script with that id is on the page and a `/g/collect` hit whose `tid` is exactly that id is generated (and aborted). Consent-mode "basic" sites send nothing before consent: use `tag_present` |
| `tag_present` | `url`, `ids` ["GTM-…", "G-…"] | each id appears as a whole token (G-ABC does not match G-ABCD, GTM-X not GTM-X-2) in a script src, inline script code (JS and HTML comments ignored) or loaded resource. `url` may be absolute to check another host |
| `click_event` | `url`, `selector`, `event` | clicking the first visible match (tel:/mailto: navigation is prevented) pushes `event` to dataLayer or sends a GA4 hit with `en=event` |
| `form_event` | `url`, `form`, `event`, and either `domEvent` (default `wpcf7mailsent`, a DOM event on the form) or `jqueryEvent` + `jqueryArgs` (Gravity Forms: `gform_confirmation_loaded`, `[4]`); optional `detail` (object, or `"formdata"` = a real `FormData` from the form plus `fields` {name: value}) | the synthetic success signal produces `event` in dataLayer or in a (stopped) GA4 hit. **No submit.** Use `"formdata"` when the page's success branch checks `detail instanceof FormData` (Formspree: `formspree:success`). That branch may then call a scheduler or CRM with the answers: keep those hosts in `block` (the defaults cover Calendly and Chili Piper) |
| `consent` | `url`, `banner`, `reject`, `accept`, `default` {analytics_storage: "denied", …}, `ids` | on a fresh visit the banner shows and `gtag('consent','default')` has those values; reject hides it; after clearing storage, accept hides it and every id in `ids` loads (hits stopped). `suite.dismiss` is not applied here |
| `error_report` | `url`, `endpoint` (regex; default Sentry/Bugsnag/Rollbar paths) | a same-origin script that throws makes the page's error SDK send a report to `endpoint` (routed and aborted before the error is thrown, whatever the method or host; the SDK script itself still loads, so the report never reaches the tracker). Same origin matters: most SDKs drop errors from `page.evaluate` or foreign scripts, so a naive test says "not reporting" by mistake |
| `hreflang` | `url`, `expect` [codes], `xDefault` | the codes (and x-default) are present and every alternate answers 200 without a redirect |
| `form_fields` | `url`, `form`, `required` [names], `types` {name: type} | each field exists, is required (`required` or `aria-required`), has the type |
| `text` | `url`, `selector`, `filter`, `pattern` or `text`, `flags` | every element whose text contains `filter` has, in the rest of its text, a match for `pattern` (catches copy-paste in cards) |
| `no_text` | `url`, `selector`, `pattern` or `text` | the text is not there. `selector: "title"` reads the document title (wrong-language titles on multilingual sites) |
| `ui_language` | `url`, `selector`, `forbid` (regex) | no visible element matching `selector` has text matching `forbid` (e.g. `[іїєґІЇЄҐ]` on a RU page) |
| `console_clean` | `url`, `allow` [regex] | no page errors, console errors, failed requests or responses ≥ 400 while loading. Requests the runner stopped itself and `ignoreUrls` do not count (also their console lines); repeats are merged with a count. Vendor widgets (Turnstile, reCAPTCHA, Calendly) log errors in headless runs: add them to `allow` or `knownIssues` and classify them as third-party noise |
| `no_h_scroll` | `url`, `viewports` | page width ≤ viewport width at each viewport, measured after web fonts load and the network is quiet (capped), sampled 7 times over about 2.4 s (the widest counts); saves screenshots |
| `page_links` | `url`, `max`, `external` | links found on the page (same origin unless `external`) answer < 400, checked one by one |
| `sitemap` | `url`, `max` | every URL in the sitemap (index followed) answers 200 without a redirect |
| `axe` | `url`, `impact` | no axe violations of those impacts (needs `@axe-core/playwright`, in package.json). Runs with reduced motion and after finite animations end, so reveal-on-scroll fades do not count as contrast failures |
| `robots_disallow` | `url` (/robots.txt), `agent`, `disallowed` [paths], `allowed` [paths] | robots.txt read as Google does (RFC 9309: only the group(s) with the longest matching user-agent token, groups naming the same token merged, else `*`; longest rule wins) blocks / allows those paths for that agent |
| `meta` | `url`, `description`, `hasTitle`, `hreflang` [codes], `lang` | those head tags exist (a missing tag fails at once; `title: true` still works as `hasTitle`) |

If the host answers 429/503 or shows a captcha, the check is **skipped** ("not checked"), not failed.

Every check answers analytics and ad hits (GA4 `/g/collect`, Google Ads, DoubleClick, Meta, LinkedIn, Bing, HubSpot tracking) locally with an empty 204 and records their URLs, so a synthetic event never reaches production data and the page logs no errors for them. Every request of the browser context goes through one route, set before the first navigation, so popups and new windows are covered: block-list hosts are aborted, and so is every other non-GET/HEAD/OPTIONS request unless it matches `allowWrite` (service workers are blocked so none bypasses the route). Stopped requests are listed on the test as `blocked`, allowed writes as `sent`: the proof that nothing was submitted.

## What to cover

1. One check per bug, written so it **fails today** and passes after the fix (state `st: "fail"` in `tests`).
2. Regression checks for things that broke before or matter most: GA4 tag, key redirects, form fields, key pages' status, no console errors.
3. One `no_h_scroll` for phone and tablet, one `axe` on the key page, one `sitemap`, one `page_links` - slow but cheap insurance. With a consent banner: one `consent`. With an error tracker: one `error_report`. Multilingual: one `hreflang` and one `no_text` on `title` per language.
4. Keep it under ~25 checks and ~5 minutes; the point is that people actually run it after each deploy.

Never add a check that clicks a submit button, pays, signs up, or sends a message. `validate_audit.py` refuses checks with `"submit": true` or a `click` / `selector` / `reject` / `accept` that names a submit control; at run time the runner never clicks a submit-capable control (a `<button>` in a form, `<input type=submit|image>`) in `click_event`, `consent` or `dismiss`, and every form submit in the browser context is cancelled (submit event, `form.submit()`, `requestSubmit()`).

## Fit for a WordPress QA service

The suite is data, so a service can store one `qa-suite.json` per site, run it after each deploy (CI, a cron, or a WP deploy hook), and keep the HTML report from `npx playwright show-report`. WordPress specifics live in the data (CF7 event names, Polylang paths, `wp-sitemap.xml`), not in the runner.
