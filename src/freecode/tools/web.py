"""Web tools: fetch a URL as readable text, and search the web (DuckDuckGo, no API key)."""
from __future__ import annotations

import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import List, Tuple

from .base import Tool, ToolError, ToolResult

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/126.0 Safari/537.36")


class _HTMLToText(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head", "iframe", "template", "canvas"}
    BLOCK = {"p", "div", "section", "article", "header", "footer", "main", "aside", "nav", "table", "tr",
             "ul", "ol", "dl", "form", "blockquote", "figure", "figcaption", "br", "hr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: List[str] = []
        self.skip = 0
        self.in_pre = 0
        self.href = None
        self.link_text: List[str] = []
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
            if tag == "head":
                pass
            return
        if tag == "title":
            self._in_title = True
        if self.skip:
            return
        a = dict(attrs)
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.out.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "li":
            self.out.append("\n- ")
        elif tag == "pre":
            self.in_pre += 1
            self.out.append("\n```\n")
        elif tag == "code" and not self.in_pre:
            self.out.append("`")
        elif tag == "a":
            self.href = a.get("href")
            self.link_text = []
        elif tag in ("td", "th"):
            self.out.append(" | ")
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if tag == "title":
            self._in_title = False
        if self.skip:
            return
        if tag == "pre":
            self.in_pre = max(0, self.in_pre - 1)
            self.out.append("\n```\n")
        elif tag == "code" and not self.in_pre:
            self.out.append("`")
        elif tag == "a":
            text = "".join(self.link_text).strip()
            if self.href and text and self.href.startswith("http") and len(self.href) < 200:
                self.out.append(f" ({self.href})")
            self.href = None
        elif tag in self.BLOCK or tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.out.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self.skip:
            return
        if self.href is not None:
            self.link_text.append(data)
        if self.in_pre:
            self.out.append(data)
        else:
            self.out.append(re.sub(r"\s+", " ", data))

    def text(self) -> str:
        t = "".join(self.out)
        t = re.sub(r"[ \t]+\n", "\n", t)
        t = re.sub(r"\n{3,}", "\n\n", t)
        return t.strip()


def html_to_text(raw: str) -> Tuple[str, str]:
    p = _HTMLToText()
    try:
        p.feed(raw)
        p.close()
    except Exception:
        pass
    return p.title.strip(), p.text()


def http_get(url: str, timeout: float = 25, data: bytes = None, headers: dict = None) -> Tuple[str, str, str]:
    h = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/json,text/plain;q=0.9,*/*;q=0.8",
         "Accept-Language": "en-US,en;q=0.9"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        ctype = resp.headers.get("Content-Type", "")
        raw = resp.read(4_000_000)
        charset = "utf-8"
        m = re.search(r"charset=([\w\-]+)", ctype, re.I)
        if m:
            charset = m.group(1)
        try:
            text = raw.decode(charset, errors="replace")
        except LookupError:
            text = raw.decode("utf-8", errors="replace")
        return resp.geturl(), ctype, text


class WebFetch(Tool):
    name = "web_fetch"
    category = "web"
    description = ("Fetch a web page / URL (docs, API references, GitHub raw files, JSON) and return it as "
                   "readable text.")
    parameters = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "http(s) URL"},
            "max_chars": {"type": "integer", "description": "Max characters to return (default 20000)"},
        },
        "required": ["url"],
    }

    def title(self, args):
        return f"Fetch({args.get('url', '?')})"

    def run(self, args, ctx):
        url = str(args.get("url") or "").strip()
        if not url:
            raise ToolError("url is required")
        if not re.match(r"^https?://", url):
            url = "https://" + url
        try:
            limit = max(1000, min(100000, int(args.get("max_chars") or 20000)))
        except (TypeError, ValueError):
            limit = 20000
        try:
            final, ctype, body = http_get(url)
        except urllib.error.HTTPError as e:
            raise ToolError(f"HTTP {e.code} fetching {url}")
        except Exception as e:
            raise ToolError(f"Could not fetch {url}: {type(e).__name__}: {e}")
        if "html" in ctype.lower() or body.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
            title, text = html_to_text(body)
            if title:
                text = f"# {title}\n\n{text}"
        elif "json" in ctype.lower():
            try:
                text = json.dumps(json.loads(body), indent=2)
            except ValueError:
                text = body
        else:
            text = body
        total = len(text)
        if total > limit:
            text = text[:limit] + f"\n\n... [truncated {total - limit} chars; raise max_chars to see more]"
        return ToolResult(f"URL: {final}\n\n{text}", summary=f"{total} chars")


class WebSearch(Tool):
    name = "web_search"
    category = "web"
    description = ("Search the web (DuckDuckGo). Returns titles, URLs and snippets. Use for current docs, "
                   "error messages, library versions. Follow up with web_fetch to read a result.")
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "max_results": {"type": "integer", "description": "default 8"},
        },
        "required": ["query"],
    }

    def title(self, args):
        return f"WebSearch({args.get('query', '?')})"

    def run(self, args, ctx):
        q = str(args.get("query") or "").strip()
        if not q:
            raise ToolError("query is required")
        try:
            n = max(1, min(20, int(args.get("max_results") or 8)))
        except (TypeError, ValueError):
            n = 8
        results: List[Tuple[str, str, str]] = []
        errors = []
        for fn in (_ddg_html, _ddg_lite):
            try:
                results = fn(q)
                if results:
                    break
            except Exception as e:
                errors.append(f"{fn.__name__}: {type(e).__name__}: {e}")
        if not results:
            msg = "No results found." + (f" ({'; '.join(errors)})" if errors else "")
            return ToolResult(msg, is_error=bool(errors), summary="0 results")
        lines = []
        for i, (title, url, snip) in enumerate(results[:n], 1):
            lines.append(f"{i}. {title}\n   {url}\n   {snip}")
        return ToolResult("\n".join(lines), summary=f"{min(n, len(results))} results")


def _unwrap_ddg(href: str) -> str:
    href = html.unescape(href)
    if href.startswith("//"):
        href = "https:" + href
    parsed = urllib.parse.urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        qs = urllib.parse.parse_qs(parsed.query)
        if qs.get("uddg"):
            return qs["uddg"][0]
    return href


def _strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


def _ddg_html(q: str) -> List[Tuple[str, str, str]]:
    data = urllib.parse.urlencode({"q": q, "kl": "us-en"}).encode()
    _, _, body = http_get("https://html.duckduckgo.com/html/", data=data,
                          headers={"Content-Type": "application/x-www-form-urlencoded"})
    out = []
    blocks = re.split(r'<div class="result results_links', body)[1:]
    for b in blocks:
        m = re.search(r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not m:
            continue
        url = _unwrap_ddg(m.group(1))
        if "duckduckgo.com/y.js" in url:  # ads
            continue
        sm = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', b, re.S)
        out.append((_strip_tags(m.group(2)), url, _strip_tags(sm.group(1)) if sm else ""))
    return out


def _ddg_lite(q: str) -> List[Tuple[str, str, str]]:
    data = urllib.parse.urlencode({"q": q}).encode()
    _, _, body = http_get("https://lite.duckduckgo.com/lite/", data=data,
                          headers={"Content-Type": "application/x-www-form-urlencoded"})
    out = []
    links = re.findall(r"<a[^>]*class=['\"]result-link['\"][^>]*href=['\"]([^'\"]+)['\"][^>]*>(.*?)</a>", body, re.S)
    if not links:
        links = re.findall(r"<a[^>]*href=['\"]([^'\"]+)['\"][^>]*class=['\"]result-link['\"][^>]*>(.*?)</a>", body, re.S)
    snippets = re.findall(r"<td[^>]*class=['\"]result-snippet['\"][^>]*>(.*?)</td>", body, re.S)
    for i, (href, title) in enumerate(links):
        out.append((_strip_tags(title), _unwrap_ddg(href), _strip_tags(snippets[i]) if i < len(snippets) else ""))
    return out
