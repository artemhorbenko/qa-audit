// qa-audit: deterministic post-deploy checks, driven by qa-suite.json.
// Never submits forms, payments or messages: form checks read fields and
// fire a synthetic "sent" event to see whether analytics reacts.
// Every request goes through one route. Analytics and ad hits are answered
// locally with 204 (never reach production GA4, Ads, Meta or LinkedIn); form
// backends, schedulers and error reporters are aborted (suite.block, plus a
// default list); every other non-GET/HEAD/OPTIONS request is aborted too unless
// it matches suite.allowWrite. Stopped requests are listed as "blocked", allowed
// writes as "sent". The route is on the browser context and is set before the
// first navigation, so popups and new pages opened by the site are guarded too.
// The context also cancels every form submit (submit event, form.submit(),
// requestSubmit()), and the runner never clicks a submit control (click_event,
// dismiss, consent): a test that would has to fail, not send.
const { test, expect } = require('@playwright/test');
const fs = require('fs');
const path = require('path');

const suite = JSON.parse(fs.readFileSync(path.join(__dirname, 'qa-suite.json'), 'utf8'));
const DELAY = suite.delayMs ?? 1500;
const WAIT = (suite.waitS ?? 8) * 1000;  // longest condition wait (event, hit, tag)
const VIEWPORTS = { phone: [390, 844], tablet: [820, 1180], desktop: [1280, 900], ...(suite.viewports || {}) };
const IGNORE = (suite.ignoreUrls || []).concat(['/cdn-cgi/l/email-protection']);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const only = (process.env.QA_ONLY || '').split(',').filter(Boolean);
const baseOf = () => test.info().project.use.baseURL || process.env.QA_BASE_URL || suite.baseURL;

// Records dataLayer pushes; stops tel:/mailto: from leaving the page.
const SPY = () => {
  window.__qa = { pushes: [] };
  const hook = dl => {
    if (!dl || dl.__qaHooked) return dl;
    const orig = dl.push.bind(dl);
    dl.push = (...a) => { a.forEach(x => window.__qa.pushes.push(x)); return orig(...a); };
    dl.__qaHooked = true;
    return dl;
  };
  let dl = hook(window.dataLayer || []);
  try {
    Object.defineProperty(window, 'dataLayer', { configurable: true, get: () => dl, set: v => { dl = hook(v); } });
  } catch (e) { /* page defined it first */ }
  addEventListener('click', e => { if (e.target.closest && e.target.closest('a[href^="tel:"],a[href^="mailto:"]')) e.preventDefault(); }, true);
};

const ANALYTICS = /google-analytics\.com|analytics\.google\.com|\/g\/collect|googleadservices\.com|doubleclick\.net|\/ccm\/collect|facebook\.com\/tr|px\.ads\.linkedin\.com|bat\.bing\.com|hs-analytics|track\.hubspot/;
// Side-effect hosts aborted by default: form backends, schedulers, error reporters.
// suite.block adds regexes; suite.blockDefaults: false drops this list.
const BLOCK_DEFAULT = [
  'formspree\\.io', 'getform\\.io', 'usebasin\\.com', 'forms\\.hsforms\\.com', 'api\\.hsforms\\.com', '/submissions/v3/',
  'calendly\\.com', 'chilipiper\\.com',
  'ingest\\.[a-z.]*sentry\\.io', 'sentry\\.io/api/', '/api/\\d+/(envelope|store)/', 'notify\\.bugsnag\\.com', 'sessions\\.bugsnag\\.com',
  'api\\.rollbar\\.com', 'browser-intake-[a-z0-9-]*datadoghq',
];
const BLOCK = new RegExp((suite.blockDefaults === false ? [] : BLOCK_DEFAULT).concat(suite.block || []).join('|') || '(?!)');
// Writes (POST, PUT, PATCH, DELETE...) are aborted unless the URL matches one of
// these regexes: an explicit opt-in per endpoint, never a default.
const ALLOW_WRITE = (suite.allowWrite || []).length ? new RegExp(suite.allowWrite.join('|')) : null;
// A catch-all allowWrite (".*", "https?://", "/") would turn the guard off: refuse to run.
if (ALLOW_WRITE && ['https://qa-probe.invalid/', 'https://qa-probe.invalid/contact', 'https://qa-probe.invalid/wp-admin/admin-ajax.php'].some(u => ALLOW_WRITE.test(u))) {
  throw new Error('suite.allowWrite matches any URL: list only specific read-only POST endpoints (see references/test-suite.md)');
}
// OPTIONS is a CORS preflight: it carries no body and the browser sends the real request
// (a write, aborted unless allowWrite) only after it.
const READ = new Set(['GET', 'HEAD', 'OPTIONS']);
const isStopped = u => ANALYTICS.test(u) || BLOCK.test(u);

// One route for every request of the browser context (every page, popups included):
// analytics hits get an empty 204 (the page sees success, no console noise);
// block-list hosts and non-allow-listed writes are aborted. All are recorded in one
// state shared by the context's pages; nothing stopped reaches the host.
// Cancels every form submission in every page of the context, before the site's own handlers.
const NO_SUBMIT = () => {
  addEventListener('submit', e => { e.preventDefault(); e.stopImmediatePropagation(); }, true);
  try { HTMLFormElement.prototype.submit = function () { /* qa-audit: never submit */ }; } catch (e) { /* */ }
};
// A control whose click submits a form: <button> (type submit or none) or <input type=submit|image> with a form.
const IS_SUBMIT = el => {
  const t = (el.getAttribute('type') || '').toLowerCase();
  if (el.tagName === 'BUTTON') return !!el.form && (t === '' || t === 'submit');
  if (el.tagName === 'INPUT') return t === 'submit' || t === 'image';
  return false;
};
// Clicks `el` unless it is a submit control (then throws, so the check fails with the reason).
async function safeClick(el, what, opts = {}) {
  if (await el.evaluate(IS_SUBMIT).catch(() => false)) {
    throw new Error(`${what} is a submit control: the runner never clicks it (tests must stop before submit)`);
  }
  return el.click({ noWaitAfter: true, ...opts });
}

async function guard(ctx) {
  if (ctx.__qa) return ctx.__qa;
  const st = ctx.__qa = { hits: [], blocked: [], sent: [], stopped: new Set() };  // stopped: URLs the runner itself stopped
  await ctx.addInitScript(NO_SUBMIT);
  await ctx.route('**/*', r => {
    const q = r.request(), u = q.url(), m = q.method();
    if (ANALYTICS.test(u)) { st.hits.push(u); st.stopped.add(u); return r.fulfill({ status: 204, body: '' }); }
    if (BLOCK.test(u) || (!READ.has(m) && !(ALLOW_WRITE && ALLOW_WRITE.test(u)))) {
      st.blocked.push(`${m} ${u}`); st.stopped.add(u);
      return r.abort('blockedbyclient');
    }
    if (!READ.has(m)) st.sent.push(`${m} ${u}`);
    return r.fallback();
  });
  return st;
}
const qa = page => page.context().__qa || { hits: [], blocked: [], sent: [], stopped: new Set() };

async function dismiss(page) {
  for (const sel of [].concat(suite.dismiss || [])) {
    const el = page.locator(sel).filter({ visible: true }).first();
    if (await el.count().catch(() => 0)) {
      await safeClick(el, `dismiss ${sel}`, { timeout: 3000 }).catch(() => {});
      await el.waitFor({ state: 'hidden', timeout: 3000 }).catch(() => {});
    }
  }
}

async function open(page, url, opts = {}) {
  await guard(page.context());
  await sleep(DELAY);
  const resp = await page.goto(url, { waitUntil: 'load', timeout: 45000 });
  const status = resp ? resp.status() : 0;
  const blocked = status === 429 || status === 503 ||
    await page.locator('input[name=response], iframe[src*="captcha"], #challenge-form').count() > 0;
  test.skip(blocked, `The host blocked the test runner (status ${status} or a captcha). Not checked: slow down (delayMs), set suite.userAgent to a real Chrome UA, or allowlist the runner IP. Never solve the captcha automatically.`);
  if (!opts.noDismiss) await dismiss(page);
  return resp;
}

// Network quiet for a moment, capped: never a fixed sleep, never hangs on long polling.
const settle = (page, ms = 5000) => page.waitForLoadState('networkidle', { timeout: ms }).catch(() => {});

function eventsSeen(pushes, hits) {
  const names = new Set();
  for (const p of pushes) {
    if (p && typeof p === 'object') {
      if (p.event) names.add(String(p.event));
      if (p[0] === 'event' && p[1]) names.add(String(p[1]));
    }
  }
  for (const u of hits) { const m = u.match(/[?&]en=([^&]+)/); if (m) names.add(decodeURIComponent(m[1])); }
  return names;
}
const pushesOf = page => page.evaluate(() => (window.__qa ? window.__qa.pushes : []).map(x => JSON.parse(JSON.stringify(x))));

// Waits until the event shows up in dataLayer or in a stopped GA4 hit.
async function expectEvent(page, event, msg) {
  await expect.poll(async () => [...eventsSeen(await pushesOf(page), qa(page).hits)], { message: msg, timeout: WAIT }).toContain(event);
}

// knownIssues: [{match: regex, reason}]: matching failures become warnings
// (test annotation "warn"), so the run shows real regressions only.
function known(c, items) {
  const ki = (c.knownIssues || []).map(k => ({ re: new RegExp(k.match, 'i'), reason: k.reason || k.match }));
  if (!ki.length) return items;
  return items.filter(it => {
    const k = ki.find(x => x.re.test(it));
    if (k) test.info().annotations.push({ type: 'warn', description: `${it.slice(0, 160)} (known: ${k.reason})` });
    return !k;
  });
}

// Whole-token match: G-ABC must not match G-ABCD, GTM-X not GTM-XY or GTM-X-2 (no
// letter, digit, _ or - on either side). Ids inside JS or HTML comments do not count.
const idRe = id => `(?<![A-Za-z0-9_-])${id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![A-Za-z0-9_-])`;
const SCRIPT_HAS = ([src, all]) => {
  const re = new RegExp(src);
  const code = t => t.replace(/<!--[\s\S]*?-->/g, ' ').replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/(^|[^:\\'"`])\/\/[^\n]*/g, '$1');
  return [...document.scripts].some(s => re.test(s.src || '') || re.test(code(s.textContent || ''))) ||
    (all && performance.getEntriesByType('resource').some(r => re.test(r.name)));
};
const hasId = (page, id) => page.evaluate(SCRIPT_HAS, [idRe(id), true]);
// Exact GA4 measurement id of a stopped hit (tid=), not a substring.
const tidOf = u => { try { return new URL(u).searchParams.get('tid'); } catch (e) { return null; } };

const RUN = {
  async status(page, c) {
    const r = await open(page, c.url);
    expect(r.status(), `${c.url} status`).toBe(c.expect ?? 200);
  },

  // Path compare by default. An absolute `to` (or toHost) also compares the host,
  // so www -> apex and http -> https are testable.
  async redirect(page, c) {
    await open(page, c.from);
    const got = new URL(page.url());
    const want = new URL(c.to, baseOf());
    const abs = /^https?:/.test(c.to);
    if (abs) expect(got.origin + got.pathname, `${c.from} should end at ${c.to}`).toBe(want.origin + want.pathname);
    else expect(got.pathname, `${c.from} should end at ${c.to}`).toBe(want.pathname);
    if (c.toHost) expect(got.host, `${c.from} should end on host ${c.toHost}`).toBe(c.toHost);
  },

  // One hop, exact status and Location, and the target answers 200 without redirecting again.
  async redirect_hop(page, c, request) {
    await sleep(DELAY);
    const from = new URL(c.from, baseOf()).href;
    const r = await request.get(from, { maxRedirects: 0, failOnStatusCode: false, timeout: 30000 });
    const loc = r.headers().location ? new URL(r.headers().location, from).href : '';
    expect(r.status(), `${c.from} status`).toBe(c.status ?? 301);
    expect(loc, `${c.from} Location`).toBe(new URL(c.to, baseOf()).href);
    await sleep(DELAY);
    const t = await request.get(loc, { maxRedirects: 0, failOnStatusCode: false, timeout: 30000 });
    expect(t.status(), `${loc} should answer 200 in one hop`).toBe(200);
  },

  // A page_view hit is generated and stopped (never reaches GA4). Sites with consent
  // mode "basic" send nothing before consent: use tag_present there instead.
  async ga4_tag(page, c) {
    await open(page, c.url);
    const tag = await page.evaluate(SCRIPT_HAS, [idRe(c.measurementId), false]);
    expect(tag, `gtag with ${c.measurementId} on the page`).toBeTruthy();
    await expect.poll(() => qa(page).hits.some(u => tidOf(u) === c.measurementId), { message: `a GA4 hit with tid=${c.measurementId}`, timeout: WAIT }).toBe(true);
  },

  async click_event(page, c) {
    await page.addInitScript(SPY);
    await open(page, c.url);
    const el = page.locator(c.selector).filter({ visible: true }).first();
    await expect(el, `${c.selector} exists`).toHaveCount(1);
    await el.scrollIntoViewIfNeeded();
    await safeClick(el, c.selector);
    await expectEvent(page, c.event, `GA4 event "${c.event}" after clicking ${c.selector}`);
  },

  // Synthetic "sent" signal, never a submit. domEvent: a DOM CustomEvent on the form
  // (CF7: wpcf7mailsent; Formspree: formspree:success with detail "formdata").
  // jqueryEvent + jqueryArgs: a jQuery event on document (Gravity Forms).
  // detail: an object, or "formdata" = a real FormData built from the form plus `fields`.
  // With "formdata" the page's own success branch runs (it may load a scheduler with
  // the answers): form backends and schedulers stay blocked (suite.block).
  async form_event(page, c) {
    await page.addInitScript(SPY);
    await open(page, c.url);
    const ok = await page.evaluate(({ form, domEvent, jq, args, detail, fields }) => {
      const f = document.querySelector(form);
      if (!f) return false;
      if (jq) { if (!window.jQuery) return 'no-jquery'; window.jQuery(document).trigger(jq, args || []); return true; }
      let d = detail || { status: 'mail_sent', qaSynthetic: true };
      if (detail === 'formdata') {
        const el = f.tagName === 'FORM' ? f : f.querySelector('form');
        d = el ? new FormData(el) : new FormData();
        for (const [k, v] of Object.entries(fields || {})) d.set(k, v);
      }
      f.dispatchEvent(new CustomEvent(domEvent, { bubbles: true, detail: d }));
      return true;
    }, { form: c.form, domEvent: c.domEvent || 'wpcf7mailsent', jq: c.jqueryEvent, args: c.jqueryArgs, detail: c.detail, fields: c.fields });
    expect(ok, `form ${c.form} exists (and jQuery, if needed)`).toBe(true);
    await expectEvent(page, c.event, `event "${c.event}" after ${c.jqueryEvent || c.domEvent || 'wpcf7mailsent'} (no real submit, hits stopped)`);
  },

  async tag_present(page, c) {
    await open(page, c.url);
    for (const id of c.ids) {
      await expect.poll(() => hasId(page, id), { message: `${id} on ${c.url}`, timeout: WAIT }).toBe(true);
    }
  },

  // Consent banner: shows on a fresh visit, gtag consent default matches `default`,
  // reject hides it, accept hides it and loads every id in `ids` (hits stopped).
  async consent(page, c) {
    await page.addInitScript(SPY);
    await open(page, c.url, { noDismiss: true });
    if (c.banner) await expect(page.locator(c.banner).first(), `consent banner ${c.banner} visible`).toBeVisible({ timeout: WAIT });
    if (c.default) {
      const def = (await pushesOf(page)).filter(p => p && p[0] === 'consent' && p[1] === 'default').reduce((o, p) => ({ ...o, ...(p[2] || {}) }), {});
      for (const [k, v] of Object.entries(c.default)) expect(def[k], `gtag consent default ${k}`).toBe(v);
    }
    const fresh = async () => {
      await page.context().clearCookies();
      await page.evaluate(() => { try { localStorage.clear(); sessionStorage.clear(); } catch (e) { /* */ } });
      await open(page, c.url, { noDismiss: true });
    };
    if (c.reject) {
      await safeClick(page.locator(c.reject).filter({ visible: true }).first(), c.reject);
      if (c.banner) await expect(page.locator(c.banner).first(), 'banner hidden after reject').toBeHidden({ timeout: WAIT });
      if (c.accept) await fresh();
    }
    if (c.accept) {
      await safeClick(page.locator(c.accept).filter({ visible: true }).first(), c.accept);
      if (c.banner) await expect(page.locator(c.banner).first(), 'banner hidden after accept').toBeHidden({ timeout: WAIT });
      for (const id of c.ids || []) await expect.poll(() => hasId(page, id), { message: `${id} loads after accept`, timeout: WAIT }).toBe(true);
    }
  },

  // Error monitoring: a same-origin script that throws (SDKs drop errors from
  // page.evaluate or foreign origins), then a report to `endpoint` must be
  // attempted. The report is aborted: nothing reaches the error tracker.
  async error_report(page, c) {
    const re = new RegExp(c.endpoint || '/api/\\d+/(envelope|store)/|sentry|bugsnag|rollbar');
    // The report endpoint is aborted before anything runs, whatever its method or
    // host (a custom endpoint may not be on the block list or may use GET beacons).
    const st = await guard(page.context());
    await page.context().route(u => re.test(u.href), r => {
      // the SDK itself (script) and pages still load; only the report is stopped
      if (['script', 'document', 'stylesheet'].includes(r.request().resourceType())) return r.fallback();
      const u = r.request().url();
      st.blocked.push(`${r.request().method()} ${u}`); st.stopped.add(u);
      return r.abort('blockedbyclient');
    });
    await open(page, c.url);
    const origin = new URL(page.url()).origin;
    await page.route(`${origin}/__qa_error.js`, r => r.fulfill({ contentType: 'text/javascript', body: "throw new Error('qa-audit synthetic error (ignore)')" }));
    await page.evaluate(() => { const s = document.createElement('script'); s.src = '/__qa_error.js'; document.head.appendChild(s); });
    await expect.poll(() => qa(page).blocked.some(u => re.test(u)), { message: `an error report to /${re.source}/ (aborted)`, timeout: WAIT }).toBe(true);
  },

  // Every hreflang alternate answers 200 without a redirect; `expect` codes and x-default present.
  async hreflang(page, c, request) {
    await open(page, c.url);
    const alts = await page.$$eval('link[rel~="alternate"][hreflang]', ls => ls.map(l => [l.getAttribute('hreflang'), l.href]));
    const codes = alts.map(a => a[0]);
    for (const l of c.expect || []) expect(codes, `hreflang ${l} on ${c.url}`).toContain(l);
    if (c.xDefault) expect(codes, `x-default on ${c.url}`).toContain('x-default');
    expect(alts.length, `hreflang alternates on ${c.url}`).toBeGreaterThan(0);
    const bad = [];
    for (const [l, h] of alts) {
      await sleep(DELAY);
      const r = await request.get(h, { maxRedirects: 0, failOnStatusCode: false, timeout: 30000 }).catch(() => ({ status: () => 0, headers: () => ({}) }));
      if (r.status() !== 200) bad.push(`${l} ${r.status()} ${h}${r.headers().location ? ' -> ' + r.headers().location : ''}`);
    }
    expect(known(c, bad), `hreflang targets that do not answer 200`).toEqual([]);
  },

  // robots.txt as Google reads it (RFC 9309): the most specific user-agent group
  // wins on its own; inside it the longest matching rule wins, Allow on a tie.
  async robots_disallow(page, c, request) {
    await sleep(DELAY);
    const txt = await (await request.get(new URL(c.url || '/robots.txt', baseOf()).href)).text();
    const groups = []; let cur = null, lastUA = false;
    for (const raw of txt.split(/\r?\n/)) {
      const line = raw.replace(/#.*/, '').trim(); if (!line) continue;
      const m = line.match(/^([A-Za-z-]+)\s*:\s*(.*)$/); if (!m) continue;
      const k = m[1].toLowerCase(), v = m[2].trim();
      if (k === 'user-agent') { if (!lastUA) { cur = { agents: [], rules: [] }; groups.push(cur); } cur.agents.push(v.toLowerCase()); lastUA = true; }
      else { lastUA = false; if (cur && (k === 'allow' || k === 'disallow')) cur.rules.push({ allow: k === 'allow', path: v }); }
    }
    // RFC 9309 / Google: only the group(s) with the longest matching user-agent
    // token apply (groups naming the same token are merged); else the * group(s).
    const ua = c.agent.toLowerCase();
    const len = x => Math.max(-1, ...x.agents.filter(a => a !== '*' && ua.startsWith(a)).map(a => a.length));
    const best = Math.max(-1, ...groups.map(len));
    let g = best > 0 ? groups.filter(x => len(x) === best) : [];
    if (!g.length) g = groups.filter(x => x.agents.includes('*'));
    const rules = g.flatMap(x => x.rules).filter(r => r.path);
    const rx = p => new RegExp('^' + p.replace(/[.+?^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\\\$$/, '$'));
    const blocked = path => {
      let best = null;
      for (const r of rules) if (rx(r.path).test(path) && (!best || r.path.length > best.path.length || (r.path.length === best.path.length && r.allow))) best = r;
      return best ? !best.allow : false;
    };
    const wrong = (c.disallowed || []).filter(p => !blocked(p)).map(p => `${p} is crawlable by ${c.agent}`)
      .concat((c.allowed || []).filter(p => blocked(p)).map(p => `${p} is blocked for ${c.agent}`));
    expect(known(c, wrong), `robots.txt rules for ${c.agent}`).toEqual([]);
  },

  async form_fields(page, c) {
    await open(page, c.url);
    const form = page.locator(c.form).first();
    await expect(form, `form ${c.form}`).toHaveCount(1);
    for (const name of c.required || []) {
      const f = form.locator(`[name="${name}"]`).first();
      await expect(f, `field ${name}`).toHaveCount(1);
      const req = await f.evaluate(e => e.required || e.getAttribute('aria-required') === 'true');
      expect(req, `field ${name} is required`).toBeTruthy();
    }
    for (const [name, type] of Object.entries(c.types || {})) {
      expect(await form.locator(`[name="${name}"]`).first().getAttribute('type', { timeout: 5000 }), `field ${name} type`).toBe(type);
    }
  },

  async text(page, c) {
    await open(page, c.url);
    const items = await page.locator(c.selector).evaluateAll((els, f) => els.filter(e => !f || e.innerText.includes(f)).map(e => e.innerText.replace(f || '', '').replace(/\s+/g, ' ').trim()), c.filter || '');
    expect(items.length, `${c.selector}${c.filter ? ` with "${c.filter}"` : ''} found`).toBeGreaterThan(0);
    const re = c.pattern ? new RegExp(c.pattern, c.flags || 'i') : null;
    for (const t of items) {
      if (re) expect(t, `text should match /${c.pattern}/`).toMatch(re);
      else expect(t).toContain(c.text);
    }
  },

  // selector "title" reads document.title (the <title> element is not rendered).
  async no_text(page, c) {
    await open(page, c.url);
    const sel = c.selector || 'body';
    const body = sel === 'title' ? await page.title() : await page.locator(sel).first().innerText({ timeout: 10000 });
    if (c.pattern) expect(body).not.toMatch(new RegExp(c.pattern, c.flags ?? 'i'));
    else expect(body).not.toContain(c.text);
  },

  async ui_language(page, c) {
    await open(page, c.url);
    const bad = await page.locator(c.selector).evaluateAll((els, forbid) => {
      const re = new RegExp(forbid);
      return [...new Set(els.filter(e => e.offsetParent && re.test((e.value || e.innerText || '').trim())).map(e => (e.value || e.innerText).trim().replace(/\s+/g, ' ').slice(0, 60)))];
    }, c.forbid);
    expect(known(c, bad), `UI text in the wrong language on ${c.url}`).toEqual([]);
  },

  // Errors the runner caused itself (stopped analytics, blocked hosts) and ignoreUrls are
  // not counted; repeats are merged into one line with a count.
  async console_clean(page, c) {
    const errors = [];
    const skip = u => !u ? false : isStopped(u) || qa(page).stopped.has(u) || IGNORE.some(i => u.includes(i)) || /^chrome-extension:\/\//.test(u);
    page.on('pageerror', e => errors.push(`pageerror: ${e.message.split('\n')[0]}`));
    page.on('console', m => { if (m.type() === 'error' && !skip(m.location().url)) errors.push(`console: ${m.text().split('\n')[0]}`); });
    page.on('response', r => { if (r.status() >= 400 && !skip(r.url())) errors.push(`${r.status()} ${r.request().method()} ${r.url()}`); });
    page.on('requestfailed', q => { if (!skip(q.url())) errors.push(`failed ${q.method()} ${q.url()} ${q.failure() ? q.failure().errorText : ''}`); });
    await open(page, c.url);
    await settle(page);
    const allow = (c.allow || []).map(a => new RegExp(a));
    const counts = new Map();
    for (const e of errors.filter(e => !allow.some(r => r.test(e)))) counts.set(e, (counts.get(e) || 0) + 1);
    const merged = [...counts].map(([e, n]) => n > 1 ? `${e} (x${n})` : e);
    expect(known(c, merged), `errors on ${c.url}`).toEqual([]);
  },

  async no_h_scroll(page, c) {
    for (const v of c.viewports || ['phone', 'tablet']) {
      const [w, h] = VIEWPORTS[v];
      await page.setViewportSize({ width: w, height: h });
      await open(page, c.url);
      // Late fonts, images and widgets widen pages after load: wait for fonts and a
      // bounded network quiet period, then sample across the whole window (7 readings over
      // ~2.4 s) and keep the widest: two equal readings early do not end it.
      await page.evaluate(() => Promise.race([document.fonts ? document.fonts.ready : null, new Promise(r => setTimeout(r, 5000))]));
      await settle(page, 4000);
      const width = () => page.evaluate(() => document.documentElement.scrollWidth);
      let sw = await width();
      for (let i = 0; i < 6; i++) { await sleep(400); sw = Math.max(sw, await width()); }
      await page.screenshot({ path: test.info().outputPath(`${c.id}-${v}.png`) });
      expect(sw, `${c.url} at ${v} ${w}px: page width`).toBeLessThanOrEqual(w + 1);
    }
  },

  async page_links(page, c, request) {
    await open(page, c.url);
    const origin = new URL(page.url()).origin;
    let links = await page.$$eval('a[href]', as => as.map(a => a.href.split('#')[0]));
    links = [...new Set(links)].filter(h => h.startsWith('http') && (c.external || h.startsWith(origin)) && !IGNORE.some(i => h.includes(i))).slice(0, c.max || 60);
    const bad = [];
    for (const h of links) {
      await sleep(DELAY);
      const r = await request.get(h, { maxRedirects: 5, failOnStatusCode: false, timeout: 30000 }).catch(e => ({ status: () => 0, e }));
      if (r.status() === 429 || r.status() === 503) test.skip(true, 'The host started rate limiting the link check: raise delayMs.');
      if (r.status() >= 400 || r.status() === 0) bad.push(`${r.status()} ${h}`);
    }
    expect(known(c, bad), `broken links on ${c.url}`).toEqual([]);
  },

  async sitemap(page, c, request) {
    const seen = new Set(), urls = [];
    const walk = async u => {
      if (seen.has(u) || urls.length >= (c.max || 40)) return;
      seen.add(u);
      await sleep(DELAY);
      const x = await (await request.get(new URL(u, baseOf()).href)).text();
      const locs = [...x.matchAll(/<loc>(.*?)<\/loc>/g)].map(m => m[1].trim());
      if (/<sitemapindex/.test(x)) { for (const l of locs) await walk(l); } else urls.push(...locs);
    };
    await walk(c.url || '/sitemap.xml');
    const bad = [];
    for (const u of urls.slice(0, c.max || 40)) {
      await sleep(DELAY);
      const r = await request.get(u, { maxRedirects: 0, failOnStatusCode: false, timeout: 30000 });
      if (r.status() === 429 || r.status() === 503) test.skip(true, 'The host started rate limiting the sitemap check: raise delayMs.');
      if (r.status() !== 200) bad.push(`${r.status()} ${u}${r.headers().location ? ' -> ' + r.headers().location : ''}`);
    }
    expect(urls.length, 'sitemap has URLs').toBeGreaterThan(0);
    expect(known(c, bad), 'every sitemap URL answers 200 without a redirect').toEqual([]);
  },

  // Runs with prefers-reduced-motion (config) and waits for finite animations,
  // so reveal-on-scroll fades do not show up as contrast failures.
  async axe(page, c) {
    let AxeBuilder;
    try { AxeBuilder = require('@axe-core/playwright').default; } catch (e) { test.skip(true, 'npm i -D @axe-core/playwright to run accessibility checks'); }
    await open(page, c.url);
    await page.evaluate(() => Promise.race([
      Promise.all(document.getAnimations().filter(a => a.effect && a.effect.getTiming().iterations !== Infinity).map(a => a.finished.catch(() => {}))),
      new Promise(r => setTimeout(r, 4000)),
    ]));
    const r = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze();
    const bad = r.violations.filter(v => (c.impact || ['serious', 'critical']).includes(v.impact)).map(v => `${v.impact} ${v.id}: ${v.nodes.length} element(s)`);
    expect(known(c, bad), `axe violations on ${c.url}`).toEqual([]);
  },

  // hasTitle: <title> not empty (`title: true` still works; a string `title` is the display name).
  async meta(page, c) {
    await open(page, c.url);
    const attr = async (sel, a) => (await page.locator(sel).count()) ? await page.locator(sel).first().getAttribute(a, { timeout: 2000 }) : null;
    if (c.description) expect((await attr('meta[name=description]', 'content')) || '', 'meta description').not.toBe('');
    if (c.hasTitle || c.title === true) expect(await page.title(), '<title>').not.toBe('');
    for (const l of c.hreflang || []) expect(await page.locator(`link[rel~="alternate"][hreflang="${l}"]`).count(), `hreflang ${l}`).toBeGreaterThan(0);
    if (c.lang) expect((await attr('html', 'lang')) || '', '<html lang>').toMatch(new RegExp('^' + c.lang));
  },
};

for (const c of suite.checks) {
  if (only.length && !only.includes(c.id)) continue;
  const name = `${c.id} ${c.type}${typeof c.title === 'string' && c.title ? ' - ' + c.title : ''}`;
  if (c.skip) { test.skip(name, () => {}); continue; }
  test(name, async ({ page, request }) => {
    test.setTimeout((c.timeoutS || 120) * 1000);
    await guard(page.context());  // before any navigation: every page of the context is routed
    try {
      await RUN[c.type](page, c, request);
    } finally {
      for (const s of [...new Set(qa(page).sent)]) test.info().annotations.push({ type: 'sent', description: s });
      for (const s of [...new Set(qa(page).blocked)]) test.info().annotations.push({ type: 'blocked', description: s });
    }
  });
}
