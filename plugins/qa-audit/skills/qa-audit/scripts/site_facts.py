#!/usr/bin/env python3
"""Polite, read-only facts about web pages, for audits. Standard library only.

Usage:
  python site_facts.py page URL [URL ...] [--out facts.json] [--save-html DIR]
  python site_facts.py crawl --sitemap URL [--rate 1] [--max N] [--out crawl.jsonl] [--save-html DIR]
  python site_facts.py crawl --urls urls.txt [...]
  python site_facts.py ua-check URL [--json]

page      JSON per URL: final status, manual redirect chain, title, meta description,
          canonical, robots meta + X-Robots-Tag, <html lang>, hreflang alternates, H1s,
          forms, tel:/mailto:/messenger links, JSON-LD @types, GTM/GA ids, generator,
          CMS hints (WordPress theme, plugins, Polylang/WPML markers) and a script-language
          signal (Ukrainian/Russian/Latin letter counts in visible text and in the title).
crawl     Every <loc> of a sitemap (sitemap indexes and .gz followed), one JSON line per
          URL. Resumable: URLs already in --out are skipped. Stops on the first 429 or
          captcha / "security check" page and says so (exit code 3).
ua-check  Status + title of one URL for desktop Chrome, HeadlessChrome, Googlebot and the
          AI search bots, to spot user-agent based bot walls.

Rules built in: at most 1 request per second by default (--rate), a real desktop Chrome
User-Agent by default (--ua), redirects are never followed automatically (each hop is
recorded), non-ASCII paths are percent-encoded, one retry on a network error, timeouts.
The script never solves captchas, never sends forms and never takes credentials.

Exit codes: 0 done, 1 bad input or every request failed, 3 stopped at a bot wall.
"""
import argparse
import gzip
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from html.parser import HTMLParser
from xml.etree import ElementTree

CHROME_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36")
# Bot tokens are what bot walls match on; the strings follow each vendor's published pattern
# (see data-sources-common.md for the pages). Claude-SearchBot's full string is not published.
UAS = {
    "chrome-desktop": CHROME_UA,
    "headless-chrome": CHROME_UA.replace("Chrome/", "HeadlessChrome/"),
    "googlebot": ("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Googlebot/2.1; "
                  "+http://www.google.com/bot.html) Chrome/142.0.0.0 Safari/537.36"),
    "oai-searchbot": ("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; OAI-SearchBot/1.4; "
                      "+https://openai.com/searchbot"),
    "perplexitybot": "Mozilla/5.0 (compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot)",
    "claude-searchbot": "Mozilla/5.0 (compatible; Claude-SearchBot/1.0; +https://www.anthropic.com)",
}
MAX_BYTES = 8 * 1024 * 1024
MAX_HOPS = 10
NET_ERRORS = (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError)

# Title markers are strong on their own; body markers only count on an error status or a
# near-empty page, because normal pages embed reCAPTCHA/Turnstile widgets in forms.
TITLE_MARKERS = ("captcha", "security check", "just a moment", "attention required", "access denied",
                 "verify you are human", "are you a robot", "перевірка безпеки", "проверка безопасности",
                 "ddos-guard", "bot verification")
BODY_STRONG = ("cf-chl-", "challenge-platform", "/cdn-cgi/challenge", "ddos-guard", "перевірка безпеки",
               "проверка безопасности", "verify you are human", "security check")
BODY_WEAK = ("captcha",)

UK_ONLY = set("іїєґІЇЄҐ")
RU_ONLY = set("ыэъёЫЭЪЁ")
CYR = re.compile(r"[Ѐ-ӿ]")
LAT = re.compile(r"[A-Za-z]")
GTM = re.compile(r"\bGTM-[A-Z0-9]{4,9}\b")
GA4 = re.compile(r"\bG-[A-Z0-9]{6,12}\b")
UA_ID = re.compile(r"\bUA-\d{4,10}-\d{1,4}\b")
WP_THEME = re.compile(r"/wp-content/themes/([A-Za-z0-9_.-]+)/")
WP_PLUGIN = re.compile(r"/wp-content/plugins/([A-Za-z0-9_.-]+)/")
MESSENGERS = ("t.me/", "telegram.me/", "wa.me/", "api.whatsapp.com/", "viber:", "invite.viber.com",
              "m.me/", "signal.me/")


def die(msg, code=1):
    print(f"[ERROR] {msg}", file=sys.stderr)
    sys.exit(code)


def encode_url(url):
    """Percent-encode non-ASCII path/query characters and IDNA-encode the host."""
    p = urllib.parse.urlsplit(url.strip())
    if p.scheme not in ("http", "https"):
        raise ValueError(f"not an http(s) URL: {url}")
    host = p.hostname or ""
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        pass
    netloc = host + (f":{p.port}" if p.port else "")
    path = urllib.parse.quote(p.path or "/", safe="/%:@!$&'()*+,;=-._~")
    query = urllib.parse.quote(p.query, safe="=&%:@!$'()*+,;/?-._~")
    return urllib.parse.urlunsplit((p.scheme, netloc, path, query, ""))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _decode_body(raw, enc):
    enc = (enc or "").lower()
    if raw[:2] == b"\x1f\x8b" or enc == "gzip":
        try:
            return gzip.decompress(raw)
        except OSError:
            return raw
    if enc == "deflate":
        for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
            try:
                return zlib.decompress(raw, wbits)
            except zlib.error:
                pass
    return raw


def fetch_once(url, ua, timeout):
    """One GET without following redirects. Returns (status, headers, body_bytes)."""
    req = urllib.request.Request(url, headers={
        "User-Agent": ua,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en;q=0.8,*;q=0.5",
        "Accept-Encoding": "gzip, deflate",
    })
    try:
        resp = _OPENER.open(req, timeout=timeout)
    except urllib.error.HTTPError as e:  # 3xx (not followed), 4xx, 5xx
        resp = e
    try:
        raw = resp.read(MAX_BYTES) or b""
    except Exception:
        raw = b""
    headers = resp.headers
    return resp.status if hasattr(resp, "status") else resp.code, headers, _decode_body(raw, headers.get("Content-Encoding"))


def fetch(url, ua, timeout, retries=1):
    for attempt in range(retries + 1):
        try:
            return fetch_once(url, ua, timeout)
        except NET_ERRORS as e:
            if attempt == retries:
                raise
            time.sleep(2)


class Pacer:
    """Keeps requests at most `rate` per second across the whole run."""

    def __init__(self, rate):
        self.gap = 1.0 / rate if rate and rate > 0 else 0
        self.last = 0.0

    def wait(self):
        delay = self.last + self.gap - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        self.last = time.monotonic()


def get_chain(url, ua, timeout, pacer):
    """Follow redirects by hand. Returns (chain, final_status, headers, body, final_url)."""
    chain, cur = [], encode_url(url)
    for _ in range(MAX_HOPS + 1):
        pacer.wait()
        status, headers, body = fetch(cur, ua, timeout)
        loc = headers.get("Location")
        if 300 <= status < 400 and loc:
            nxt = encode_url(urllib.parse.urljoin(cur, loc))
            chain.append({"url": cur, "status": status, "location": nxt})
            if any(h["url"] == nxt for h in chain):
                chain.append({"url": nxt, "status": None, "location": None, "note": "redirect loop"})
                return chain, status, headers, body, nxt
            cur = nxt
            continue
        return chain, status, headers, body, cur
    chain.append({"url": cur, "status": None, "note": f"more than {MAX_HOPS} hops"})
    return chain, None, {}, b"", cur


def to_text(body, headers):
    ctype = headers.get("Content-Type", "") if headers else ""
    m = re.search(r"charset=([\w-]+)", ctype, re.I)
    enc = m.group(1) if m else None
    if not enc:
        m = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", body[:4096], re.I)
        enc = m.group(1).decode("ascii", "ignore") if m else "utf-8"
    try:
        return body.decode(enc, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


class FactParser(HTMLParser):
    SKIP_TEXT = {"script", "style", "noscript", "template", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.f = {"title": None, "description": None, "canonical": None, "robots_meta": None,
                  "lang": None, "hreflang": [], "h1": [], "forms": [], "generator": None,
                  "tel": [], "mailto": [], "messengers": [], "jsonld_raw": []}
        self.text, self.skip, self.in_title, self.title_buf = [], 0, False, []
        self.h1_depth, self.h1_buf = 0, []
        self.form, self.ld, self.ld_buf = None, False, []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "html" and a.get("lang"):
            self.f["lang"] = a["lang"]
        elif tag == "title" and self.f["title"] is None:
            self.in_title = True
        elif tag == "meta":
            name = (a.get("name") or a.get("property") or "").lower()
            if name == "description" and self.f["description"] is None:
                self.f["description"] = a.get("content", "").strip()
            elif name == "robots":
                self.f["robots_meta"] = a.get("content", "").strip()
            elif name == "generator":
                self.f["generator"] = a.get("content", "").strip()
        elif tag == "link":
            rel = a.get("rel", "").lower().split()
            if "canonical" in rel and self.f["canonical"] is None:
                self.f["canonical"] = a.get("href")
            if "alternate" in rel and a.get("hreflang"):
                self.f["hreflang"].append({"lang": a["hreflang"], "href": a.get("href")})
        elif tag == "h1":
            self.h1_depth += 1
        elif tag == "a":
            href = a.get("href", "").strip()
            low = href.lower()
            if low.startswith("tel:"):
                self.f["tel"].append(href[4:])
            elif low.startswith("mailto:"):
                self.f["mailto"].append(href[7:].split("?")[0])
            elif any(m in low for m in MESSENGERS):
                self.f["messengers"].append(href)
        elif tag == "form":
            self.form = {"action": a.get("action", ""), "method": (a.get("method") or "get").lower(),
                         "id": a.get("id") or None, "fields": 0, "required": 0}
        elif tag in ("input", "select", "textarea") and self.form is not None:
            if tag != "input" or a.get("type", "text").lower() not in ("hidden", "submit", "button", "reset", "image"):
                self.form["fields"] += 1
                if "required" in a or a.get("aria-required") == "true":
                    self.form["required"] += 1
        elif tag == "script" and "ld+json" in a.get("type", "").lower():
            self.ld, self.ld_buf = True, []
        if tag in self.SKIP_TEXT:
            self.skip += 1

    def handle_endtag(self, tag):
        if tag == "title" and self.in_title:
            self.in_title = False
            self.f["title"] = " ".join("".join(self.title_buf).split())
        elif tag == "h1" and self.h1_depth:
            self.h1_depth -= 1
            if not self.h1_depth:
                self.f["h1"].append(" ".join("".join(self.h1_buf).split()))
                self.h1_buf = []
        elif tag == "form" and self.form is not None:
            self.f["forms"].append(self.form)
            self.form = None
        elif tag == "script" and self.ld:
            self.ld = False
            self.f["jsonld_raw"].append("".join(self.ld_buf))
        if tag in self.SKIP_TEXT and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if self.in_title:
            self.title_buf.append(data)
        if self.ld:
            self.ld_buf.append(data)
        if self.skip:
            return
        if self.h1_depth:
            self.h1_buf.append(data)
        if not self.in_title:
            self.text.append(data)


def lang_signal(s):
    uk = sum(ch in UK_ONLY for ch in s)
    ru = sum(ch in RU_ONLY for ch in s)
    cyr, lat = len(CYR.findall(s)), len(LAT.findall(s))
    if cyr > lat:
        guess = "uk" if uk > ru else "ru" if ru > uk else "cyrillic"
    elif lat:
        guess = "latin"
    else:
        guess = None
    return {"uk_letters": uk, "ru_letters": ru, "cyrillic": cyr, "latin": lat, "guess": guess}


def jsonld_types(raws):
    out = []

    def walk(o):
        if isinstance(o, dict):
            t = o.get("@type")
            for x in (t if isinstance(t, list) else [t]):
                if isinstance(x, str) and x not in out:
                    out.append(x)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    bad = 0
    for raw in raws:
        try:
            walk(json.loads(raw))
        except ValueError:
            bad += 1
    return out, bad


def detect_challenge(status, title, body_text, visible_len):
    t = (title or "").lower()
    if status == 429:
        return "HTTP 429 (rate limited)"
    for m in TITLE_MARKERS:
        if m in t:
            return f"title contains '{m}'"
    low = body_text.lower()
    for m in BODY_STRONG:
        if m in low and (status in (403, 503) or visible_len < 2000):
            return f"page contains '{m}'"
    if status in (403, 503) or visible_len < 400:
        for m in BODY_WEAK:
            if m in low:
                return f"HTTP {status} page mentions '{m}'"
    return None


def page_facts(url, ua, timeout, pacer, save_html=None):
    started = time.time()
    rec = {"url": url, "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "ua": ua}
    try:
        chain, status, headers, body, final = get_chain(url, ua, timeout, pacer)
    except ValueError as e:
        rec["error"] = str(e)
        return rec
    except NET_ERRORS as e:
        rec["error"] = f"network error after one retry: {e}"
        return rec
    rec.update(status=status, final_url=final, redirects=chain, content_type=headers.get("Content-Type") if headers else None,
               x_robots_tag=headers.get("X-Robots-Tag") if headers else None, bytes=len(body))
    html = to_text(body, headers)
    is_html = "html" in (rec["content_type"] or "").lower() or html.lstrip()[:200].lower().startswith(("<!doctype html", "<html"))
    p = FactParser()
    if is_html:
        try:
            p.feed(html)
            p.close()
        except Exception as e:  # html.parser is lenient; keep whatever was parsed
            rec["parse_warning"] = str(e)
    f = p.f
    visible = " ".join(" ".join(p.text).split())
    types, bad_ld = jsonld_types(f.pop("jsonld_raw"))
    rec.update({k: f[k] for k in ("title", "description", "canonical", "robots_meta", "lang", "hreflang", "h1",
                                  "forms", "generator")})
    rec["links"] = {"tel": sorted(set(f["tel"])), "mailto": sorted(set(f["mailto"])),
                    "messengers": sorted(set(f["messengers"]))}
    rec["jsonld_types"] = types
    if bad_ld:
        rec["jsonld_invalid_blocks"] = bad_ld
    rec["analytics"] = {"gtm": sorted(set(GTM.findall(html))), "ga4": sorted(set(GA4.findall(html))),
                        "ua": sorted(set(UA_ID.findall(html)))}
    low = html.lower()
    rec["cms"] = {"wordpress": "/wp-content/" in low or "wp-json" in low,
                  "wp_theme": sorted(set(WP_THEME.findall(html))),
                  "wp_plugins": sorted(set(WP_PLUGIN.findall(html))),
                  "polylang": "pll_" in low or "polylang" in low,
                  "wpml": "wpml" in low}
    rec["script_lang"] = {"text": lang_signal(visible), "title": lang_signal(f["title"] or "")}
    rec["visible_chars"] = len(visible)
    rec["challenge"] = detect_challenge(status, f["title"], html, len(visible))
    rec["elapsed_ms"] = int((time.time() - started) * 1000)
    if save_html:
        os.makedirs(save_html, exist_ok=True)
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", final.split("://", 1)[-1])[:150] or "index"
        path = os.path.join(save_html, name + ".html")
        with open(path, "wb") as fh:
            fh.write(body)
        rec["saved_html"] = path
    return rec


# ---------------- sitemap ----------------

def sitemap_urls(url, ua, timeout, pacer, seen=None, depth=0):
    seen = seen if seen is not None else set()
    if url in seen or depth > 4:
        return []
    seen.add(url)
    chain, status, headers, body, final = get_chain(url, ua, timeout, pacer)
    if status != 200:
        print(f"[WARN] sitemap {url} answered {status}; skipped", file=sys.stderr)
        return []
    body = _decode_body(body, None)  # .xml.gz served as a file
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError as e:
        print(f"[WARN] sitemap {url} is not valid XML ({e}); skipped", file=sys.stderr)
        return []
    tag = root.tag.split("}")[-1]
    locs = [el.text.strip() for el in root.iter() if el.tag.split("}")[-1] == "loc" and el.text]
    if tag == "sitemapindex":
        out = []
        for loc in locs:
            out += sitemap_urls(loc, ua, timeout, pacer, seen, depth + 1)
        return out
    return locs


def read_done(path):
    done = set()
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("url") and not r.get("error") and not r.get("challenge"):
                    done.add(r["url"])
    return done


def cmd_crawl(a):
    pacer = Pacer(a.rate)
    if a.sitemap:
        urls = sitemap_urls(a.sitemap, a.ua, a.timeout, pacer)
    else:
        with open(a.urls, encoding="utf-8") as fh:
            urls = [ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")]
    urls = list(dict.fromkeys(urls))
    if not urls:
        die("no URLs found (check the sitemap address or the --urls file)")
    done = read_done(a.out)
    todo = [u for u in urls if u not in done]
    if a.max:
        todo = todo[: a.max]
    print(f"{len(urls)} URLs, {len(done)} already in {a.out}, crawling {len(todo)} at <= {a.rate} req/s",
          file=sys.stderr)
    stats, ok = {}, 0
    with open(a.out, "a", encoding="utf-8") as out:
        for i, u in enumerate(todo, 1):
            rec = page_facts(u, a.ua, a.timeout, pacer, a.save_html)
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()
            key = rec.get("status") if not rec.get("error") else "error"
            stats[key] = stats.get(key, 0) + 1
            ok += not rec.get("error")
            if rec.get("challenge"):
                print(f"\n[STOP] bot wall at {u}: {rec['challenge']}.\n"
                      f"Do not solve captchas or retry faster. Run `ua-check` on this URL, wait, and re-run the same\n"
                      f"command later: finished URLs in {a.out} are skipped. Record it as an environment note.",
                      file=sys.stderr)
                return 3
            if i % 25 == 0:
                print(f"  {i}/{len(todo)} …", file=sys.stderr)
    print("status counts: " + ", ".join(f"{k}: {v}" for k, v in sorted(stats.items(), key=str)), file=sys.stderr)
    return 0 if ok or not todo else 1


def cmd_page(a):
    pacer = Pacer(a.rate)
    recs = [page_facts(u, a.ua, a.timeout, pacer, a.save_html) for u in a.urls]
    data = json.dumps(recs if len(recs) > 1 else recs[0], ensure_ascii=False, indent=2)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(data + "\n")
        print(f"wrote {a.out}", file=sys.stderr)
    else:
        print(data)
    walls = [r for r in recs if r.get("challenge")]
    for r in walls:
        print(f"[STOP] bot wall at {r['url']}: {r['challenge']} (run ua-check; never solve captchas)", file=sys.stderr)
    if walls:
        return 3
    return 1 if all(r.get("error") for r in recs) else 0


def cmd_ua(a):
    pacer = Pacer(a.rate)
    rows = []
    for name, ua in UAS.items():
        r = page_facts(a.url, ua, a.timeout, pacer)
        rows.append({"agent": name, "status": r.get("status"), "final_url": r.get("final_url"),
                     "redirects": len(r.get("redirects") or []), "title": r.get("title"),
                     "bytes": r.get("bytes"), "challenge": r.get("challenge"), "error": r.get("error")})
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            mark = "WALL" if r["challenge"] else ("ERR " if r["error"] else "ok  ")
            print(f"{mark} {r['agent']:<17} {str(r['status']):<5} {(r['title'] or r['error'] or '')[:70]}")
    base = rows[0]
    diff = [r["agent"] for r in rows[1:] if (r["status"], bool(r["challenge"])) != (base["status"], bool(base["challenge"]))]
    if diff:
        print(f"\nNote: these agents get a different answer from desktop Chrome: {', '.join(diff)}. "
              "Record it (environment note, or a finding if real users, Googlebot or AI search bots are blocked).",
              file=sys.stderr)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--ua", default=CHROME_UA, help="User-Agent (default: desktop Chrome)")
        p.add_argument("--rate", type=float, default=1.0, help="max requests per second (default 1)")
        p.add_argument("--timeout", type=float, default=20, help="seconds per request (default 20)")

    p = sub.add_parser("page", help="facts for one or more URLs")
    p.add_argument("urls", nargs="+")
    p.add_argument("--out", help="write JSON here instead of stdout")
    p.add_argument("--save-html", metavar="DIR", help="cache each fetched body in DIR (for the fact-checker)")
    common(p)
    p.set_defaults(fn=cmd_page)

    p = sub.add_parser("crawl", help="facts for every sitemap URL, as resumable JSONL")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--sitemap", help="sitemap or sitemap index URL")
    g.add_argument("--urls", help="text file with one URL per line")
    p.add_argument("--max", type=int, default=0, help="crawl at most N new URLs this run")
    p.add_argument("--out", default="crawl.jsonl", help="JSONL output, appended (default crawl.jsonl)")
    p.add_argument("--save-html", metavar="DIR", help="cache each fetched body in DIR")
    common(p)
    p.set_defaults(fn=cmd_crawl)

    p = sub.add_parser("ua-check", help="compare answers for browser and bot user agents")
    p.add_argument("url")
    p.add_argument("--json", action="store_true")
    common(p)
    p.set_defaults(fn=cmd_ua)

    a = ap.parse_args(argv)
    if getattr(a, "rate", 1) <= 0:
        die("--rate must be above 0")
    try:
        return a.fn(a)
    except ValueError as e:
        die(str(e))
    except KeyboardInterrupt:
        print("\ninterrupted; re-run the same command to resume", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
