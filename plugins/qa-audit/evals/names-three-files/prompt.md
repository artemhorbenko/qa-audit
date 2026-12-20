---
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Bash]
tags: [smoke]
---

QA-audit the fictional site described in `brief.md` below after its redesign. You cannot open any website and no analytics are connected; skip every start question and continue with assumptions. Build the report, the hand-off files and the tests, then tell me which files you wrote.

brief.md: "Northbeam Logistics relaunched its WordPress site with a new theme. Contact Form 7 quote form, GA4 via gtag.js, two languages (EN, DE). The owner says the quote form 'looks odd on phones'. No other data."
