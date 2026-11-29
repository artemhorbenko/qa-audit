# Evals

- `evals.json` - end-to-end scenarios: what a run must do (`expectations`) and must not do (`forbidden`). Run each in a fresh session with the plugin installed, then grade the result against the lists.
- `trigger-evals.json` - prompts that should and should not start the skill (QA vs product strategy is the main boundary).
- `results.md` - one row per run. Real sites stay private: record the scenario and the scores, not the site's name or data.
- `runner-fixture/` - a tiny local site and suite that exercise every runner check type, including ones that must fail:

```
cd evals/runner-fixture/site && python3 -m http.server 8765 &   # and 8766 for the baseline run
cp -r ../../plugins/qa-audit/skills/qa-audit/assets/qa-tests /tmp/qt && cp ../qa-suite.json /tmp/qt/
cd /tmp/qt && npm i && npx playwright install chromium && npx playwright test
# expected: every check titled "expected to FAIL" fails (F03, F06x, F11, F12, F15, F22x, F23x, F24, F26x, F27x, F28,
# F32, F33, F37, F39x, F39y, F40), F23 ends as "warn" (known issue), F35 lists its allowed POST as "sent",
# F38 passes (a popup's POST is aborted by the context route), everything else passes
QA_ONLY=F01,F26,F27 QA_BASELINE_URL=http://127.0.0.1:8766 npx playwright test
# expected summary: F01 and F26 pass on both; F27 differs (its `to` is absolute, so the baseline host fails)
```

Node via nvm lazy-load functions: `unset -f node npx npm` and put `~/.nvm/versions/node/<v>/bin` on `PATH` first. Use Playwright's bundled browsers.

Every report must also pass:

```
python plugins/qa-audit/skills/qa-audit/scripts/validate_audit.py audit.json
python plugins/qa-audit/skills/qa-audit/scripts/check_report.py report.html
```
