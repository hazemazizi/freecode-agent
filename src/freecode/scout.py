"""Model scout: watches provider model lists and public leaderboards for new LLMs, works out whether they are
free to use, refreshes the benchmark ratings, and tells the user where to get a key.

Sources (all public, no key needed): OpenRouter's model list (release dates + prices), NVIDIA NIM's model list,
LMArena leaderboards (arena.ai). Providers the user has keys for (Gemini, Groq, Cerebras, Mistral, Z.ai) are
checked too.
"""
from __future__ import annotations

import gzip
import json
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .config import HOME_DIR, IS_WINDOWS, ensure_dirs, log
from .providers import EXCLUDE, PROVIDERS, custom_provider_specs, fetch_models, get_api_key, provider_enabled
from .ratings import RATINGS_FILE, TASKS, Ratings, normalize

STATE_FILE = HOME_DIR / "scout_state.json"
UA = "Mozilla/5.0 (FreeCode model scout; +https://github.com/hazemazizi/freecode-agent)"

ARENA_BOARDS: Dict[str, str] = {
    "overall": "leaderboard/text",
    "coding": "leaderboard/text/coding",
    "creative_writing": "leaderboard/text/creative-writing",
    "writing": "leaderboard/text/industry-writing-and-literature-and-language",
    "instruction_following": "leaderboard/text/instruction-following",
    "math": "leaderboard/text/math",
    "longer_query": "leaderboard/text/longer-query",
    "webdev": "leaderboard/code/webdev",
    "vision": "leaderboard/vision",
}
ARENA_HOSTS = ("https://arena.ai", "https://lmarena.ai")

KEY_PAGES = {
    "nvidia": "https://build.nvidia.com",
    "openrouter": "https://openrouter.ai/keys",
    "gemini": "https://aistudio.google.com/apikey",
    "groq": "https://console.groq.com/keys",
    "cerebras": "https://cloud.cerebras.ai",
    "mistral": "https://console.mistral.ai/api-keys",
    "zai": "https://z.ai/manage-apikey/apikey-list",
}
PROVIDER_NAMES = {"nvidia": "NVIDIA NIM", "openrouter": "OpenRouter", "gemini": "Google AI Studio (Gemini)",
                  "groq": "Groq", "cerebras": "Cerebras", "mistral": "Mistral", "zai": "Z.ai"}
OPEN_LICENSE = re.compile(r"mit|apache|llama|gemma|qwen|open|bsd|cc-by|deepseek|community", re.I)


# ----------------------------------------------------------------------------- fetching

def http_get(url: str, timeout: float = 40.0, headers: Optional[Dict[str, str]] = None) -> bytes:
    h = {"User-Agent": UA, "Accept-Encoding": "gzip", "Accept": "text/html,application/json;q=0.9,*/*;q=0.8"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
        if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
            data = gzip.decompress(data)
    return data


def parse_arena_page(html: str) -> Tuple[Optional[Tuple[str, str]], List[Dict[str, Any]]]:
    """Extract the leaderboard entries embedded in an arena.ai page (Next.js RSC payload)."""
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)</script>', html, re.S)
    payload = []
    for c in chunks:
        try:
            payload.append(json.loads('"' + c + '"'))
        except ValueError:
            continue
    data = "".join(payload)
    meta = None
    start_at = 0
    m = re.search(r'"leaderboard":\{"arenaSlug":"([^"]+)","leaderboardSlug":"([^"]+)"', data)
    if m:
        meta = (m.group(1), m.group(2))
        start_at = m.start()
    i = data.find('"entries":[', start_at)
    if i < 0:
        return meta, []
    j = i + len('"entries":')
    depth = 0
    end = None
    in_str = False
    esc = False
    for k in range(j, len(data)):
        ch = data[k]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                end = k + 1
                break
    if end is None:
        return meta, []
    try:
        entries = json.loads(data[j:end])
    except ValueError:
        return meta, []
    return meta, [e for e in entries if isinstance(e, dict) and e.get("modelDisplayName")]


def fetch_arena(timeout: float = 40.0) -> Dict[str, Any]:
    out: Dict[str, Any] = {"source": "LMArena (arena.ai) public leaderboards",
                           "fetched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           "columns": ["name", "rating", "rank", "votes", "org", "license"], "boards": {}}
    errors = []
    lock = threading.Lock()

    def one(key: str, path: str) -> None:
        last = None
        for host in ARENA_HOSTS:
            url = f"{host}/{path}"
            try:
                html = http_get(url, timeout).decode("utf-8", "replace")
                _, entries = parse_arena_page(html)
                if not entries:
                    raise ValueError("no leaderboard entries found in page")
                rows = [[e["modelDisplayName"], round(float(e.get("rating") or 0), 1), int(e.get("rank") or 0),
                         e.get("votes"), e.get("modelOrganization"), e.get("license")] for e in entries]
                with lock:
                    out["boards"][key] = {"slug": path.replace("leaderboard/", ""), "url": url,
                                          "total": len(rows), "rows": rows}
                return
            except Exception as e:  # try the next host
                last = e
        with lock:
            errors.append(f"{key}: {type(last).__name__}: {last}")

    threads = [threading.Thread(target=one, args=(k, p), daemon=True) for k, p in ARENA_BOARDS.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout * 2 + 5)
    if not out["boards"]:
        raise RuntimeError("; ".join(errors) or "no boards fetched")
    out["errors"] = errors
    return out


STEALTH_NOTE = "stealth model: prompts may be logged by the provider"


def is_stealth(model_id: str, description: str) -> bool:
    """OpenRouter's unreleased "stealth" models: the provider logs prompts and answers."""
    mid = model_id.lower()
    if mid.startswith("stealth/"):
        return True
    if mid.startswith("openrouter/") and mid not in ("openrouter/free", "openrouter/auto"):
        return True
    desc = (description or "").lower()
    return "cloaked" in desc or "logged" in desc


def fetch_openrouter(timeout: float = 30.0) -> List[Dict[str, Any]]:
    d = json.loads(http_get("https://openrouter.ai/api/v1/models", timeout).decode("utf-8"))
    out = []
    for m in d.get("data", []):
        mid = m.get("id")
        if not mid:
            continue
        p = m.get("pricing") or {}
        try:
            prompt, completion = float(p.get("prompt", "1")), float(p.get("completion", "1"))
        except (TypeError, ValueError):
            prompt, completion = 1.0, 1.0
        arch = m.get("architecture") or {}
        outputs = arch.get("output_modalities") or ["text"]
        out.append({
            "id": mid, "name": m.get("name") or mid, "created": int(m.get("created") or 0),
            "free": (mid.endswith(":free") or (prompt == 0 and completion == 0)) and prompt >= 0 and completion >= 0,
            "context": m.get("context_length"), "tools": "tools" in (m.get("supported_parameters") or []),
            "text": "text" in outputs,
            "description": m.get("description") or "",
            "stealth": is_stealth(mid, m.get("description") or ""),
        })
    return out


def fetch_nvidia(timeout: float = 30.0) -> List[str]:
    d = json.loads(http_get("https://integrate.api.nvidia.com/v1/models", timeout).decode("utf-8"))
    return [m["id"] for m in d.get("data", []) if isinstance(m, dict) and m.get("id")]


# ----------------------------------------------------------------------------- findings

@dataclass
class Finding:
    key: str                      # normalized model name (dedup across sources)
    model: str                    # id / name as the source shows it
    provider: str                 # nvidia | openrouter | gemini | ... | arena
    level: str                    # free | open | paid
    how: str                      # human explanation of how to use it
    key_url: str = ""
    have_key: bool = False
    released: str = ""            # YYYY-MM-DD when known
    ranks: List[Tuple[str, int, int]] = field(default_factory=list)   # (task label, rank, total)
    org: str = ""
    note: str = ""                # warning shown at the end of the message, e.g. for stealth models

    def short_ranks(self, n: int = 2) -> str:
        best = sorted(self.ranks, key=lambda r: r[1] / max(1, r[2]))[:n]
        return ", ".join(f"{label.lower()} #{rank}" for label, rank, _ in best)

    def message(self) -> str:
        where = PROVIDER_NAMES.get(self.provider, self.provider)
        head = f"New free model: {self.model} on {where}" if self.level == "free" else \
            f"New open-weights model: {self.model}" + (f" ({self.org})" if self.org else "")
        if self.released:
            head += f" (released {self.released})"
        ranks = self.short_ranks()
        if ranks:
            head += f" - LMArena {ranks}"
        if self.level == "free":
            if self.have_key:
                text = head + f". You already have your {where} key: try /model {self.model.split('/')[-1]}"
            else:
                text = head + f". Get a free key: {self.key_url}"
        else:
            text = head + f". {self.how}"
        return text + f" - {self.note}" if self.note else text


def clean_name(name: str) -> str:
    """Leaderboard names carry effort variants ("gemini-3.8-flash-high"); show the model's own name."""
    n = re.sub(r"\s*\(.*?\)", "", name).strip()
    return re.sub(r"-(max|high|medium|low|minimal)$", "", n, flags=re.I)


def _ranks_for(ratings: Ratings, model: str) -> List[Tuple[str, int, int]]:
    out = []
    for task in ("coding", "writing", "math", "webdev"):
        ts = ratings.task_score(model, task)
        ph = ts.primary() if not ts.approx else None
        if ph:
            out.append((TASKS[task]["label"], ph.rank, ph.total))
    return out


@dataclass
class ScoutResult:
    first_run: bool
    findings: List[Finding]              # everything new since the last run (all levels)
    notify: List[Finding]                # the ones worth a notification (free/open, not notified before)
    recent_free: List[Dict[str, Any]]    # OpenRouter free models released in the last 30 days
    sources: Dict[str, str]              # source -> status text
    ratings_updated: bool
    nvidia_ids: List[str] = field(default_factory=list)
    openrouter: List[Dict[str, Any]] = field(default_factory=list)


class Scout:
    def __init__(self, cfg: Dict[str, Any]):
        self.cfg = cfg
        self.lock = threading.Lock()

    # ------------------------------------------------------------------ state
    def load_state(self) -> Dict[str, Any]:
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def save_state(self, state: Dict[str, Any]) -> None:
        ensure_dirs()
        try:
            STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
        except OSError:
            pass

    def due(self) -> bool:
        hours = float(self.cfg.get("scout_interval_hours") or 6)
        last = float(self.load_state().get("last_run") or 0)
        return time.time() - last >= hours * 3600

    # ------------------------------------------------------------------ run
    def run(self, timeout: float = 40.0) -> ScoutResult:
        with self.lock:
            return self._run(timeout)

    def _run(self, timeout: float) -> ScoutResult:
        state = self.load_state()
        first_run = not state.get("seen")
        seen: Dict[str, List[str]] = state.get("seen") or {}
        notified = set(state.get("notified") or [])
        sources: Dict[str, str] = {}
        got: Dict[str, Any] = {}

        def job(name: str, fn: Callable[[], Any]) -> None:
            try:
                got[name] = fn()
            except Exception as e:
                sources[name] = f"failed ({type(e).__name__}: {str(e)[:80]})"

        specs = custom_provider_specs(self.cfg)
        jobs: List[Tuple[str, Callable[[], Any]]] = [
            ("arena", lambda: fetch_arena(timeout)),
            ("openrouter", lambda: fetch_openrouter(timeout)),
            ("nvidia", lambda: fetch_nvidia(timeout)),
        ]
        for pname in ("gemini", "groq", "cerebras", "mistral", "zai"):
            spec = specs.get(pname)
            key = get_api_key(spec, self.cfg) if spec else None
            if spec and key and provider_enabled(spec, self.cfg):  # paid providers only when turned on
                jobs.append((pname, (lambda s=spec, k=key: [m["id"] for m in fetch_models(s, k, timeout=20)])))
        threads = [threading.Thread(target=job, args=j, daemon=True) for j in jobs]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout * 3)

        ratings_updated = False
        if "arena" in got:
            arena = got["arena"]
            try:
                ensure_dirs()
                RATINGS_FILE.write_text(json.dumps(arena, separators=(",", ":")), encoding="utf-8")
                ratings_updated = True
            except OSError:
                pass
            sources["arena"] = f"{len(arena['boards'])} leaderboards" + (
                f" ({len(arena.get('errors') or [])} failed)" if arena.get("errors") else "")
        ratings = Ratings.load()

        # current snapshot of every source
        current: Dict[str, List[str]] = {}
        orouter = got.get("openrouter") or []
        if "openrouter" in got:
            current["openrouter"] = [m["id"] for m in orouter]
            sources["openrouter"] = f"{len(orouter)} models ({sum(1 for m in orouter if m['free'])} free)"
        if "nvidia" in got:
            current["nvidia"] = list(got["nvidia"])
            sources["nvidia"] = f"{len(got['nvidia'])} models"
        if "arena" in got:
            current["arena"] = sorted({r[0] for b in got["arena"]["boards"].values() for r in b["rows"]})
        for pname in ("gemini", "groq", "cerebras", "mistral", "zai"):
            if pname in got:
                current[pname] = list(got[pname])
                sources[pname] = f"{len(got[pname])} models"

        # what is new since the last run
        new: Dict[str, List[str]] = {}
        for src, ids in current.items():
            old = set(seen.get(src) or [])
            if old:  # a source seen for the first time is a baseline, not "new"
                new[src] = [i for i in ids if i not in old]

        or_by_id = {m["id"]: m for m in orouter}
        nvidia_keys = {normalize(i): i for i in current.get("nvidia", [])}
        or_free_keys = {normalize(m["id"]): m["id"] for m in orouter if m["free"] and m["text"]}
        arena_rows = {r[0]: r for b in (got.get("arena") or {}).get("boards", {}).values() for r in b["rows"]}

        def have(provider: str) -> bool:
            spec = specs.get(provider)
            return bool(spec and get_api_key(spec, self.cfg))

        findings: Dict[str, Finding] = {}

        def add(f: Finding) -> None:
            prev = findings.get(f.key)
            rank_order = {"free": 0, "open": 1, "paid": 2}
            if prev is None or rank_order[f.level] < rank_order[prev.level]:
                findings[f.key] = f

        for mid in new.get("nvidia", []):
            if EXCLUDE.search(mid.lower()):
                continue
            add(Finding(normalize(mid), mid, "nvidia", "free", "free with an NVIDIA NIM key", KEY_PAGES["nvidia"],
                        have("nvidia"), ranks=_ranks_for(ratings, mid)))
        for mid in new.get("openrouter", []):
            m = or_by_id.get(mid) or {}
            if not m.get("text", True) or EXCLUDE.search(mid.lower()):
                continue
            released = time.strftime("%Y-%m-%d", time.gmtime(m["created"])) if m.get("created") else ""
            note = STEALTH_NOTE if m.get("stealth") else ""
            if m.get("free"):
                add(Finding(normalize(mid), mid, "openrouter", "free", "free on OpenRouter", KEY_PAGES["openrouter"],
                            have("openrouter"), released, _ranks_for(ratings, mid), note=note))
            else:
                add(Finding(normalize(mid), mid, "openrouter", "paid", "paid on OpenRouter", "", False, released,
                            _ranks_for(ratings, mid), note=note))
        for pname in ("gemini", "groq", "cerebras", "mistral", "zai"):
            for mid in new.get(pname, []):
                if EXCLUDE.search(mid.lower()):
                    continue
                add(Finding(normalize(mid), mid, pname, "free", f"on your {PROVIDER_NAMES[pname]} free tier",
                            KEY_PAGES[pname], True, ranks=_ranks_for(ratings, mid)))
        for name in new.get("arena", []):
            row = arena_rows.get(name) or [name, 0, 0, None, "", ""]
            k = normalize(name)
            org, lic = row[4] or "", row[5] or ""
            ranks = _ranks_for(ratings, name)
            if k in nvidia_keys:
                add(Finding(k, nvidia_keys[k], "nvidia", "free", "free with an NVIDIA NIM key", KEY_PAGES["nvidia"],
                            have("nvidia"), ranks=ranks, org=org))
            elif k in or_free_keys:
                add(Finding(k, or_free_keys[k], "openrouter", "free", "free on OpenRouter", KEY_PAGES["openrouter"],
                            have("openrouter"), ranks=ranks, org=org))
            elif re.search(r"gemini[\w.\-]*flash", name, re.I):
                add(Finding(k, clean_name(name), "gemini", "free", "free tier with a Google AI Studio key", KEY_PAGES["gemini"],
                            have("gemini"), ranks=ranks, org=org))
            elif lic and OPEN_LICENSE.search(lic) and "proprietary" not in lic.lower():
                add(Finding(k, clean_name(name), "arena", "open",
                            f"Open weights ({lic}): free to self-host; free API access often follows on NVIDIA "
                            f"NIM or OpenRouter.", "https://huggingface.co/models?search=" + k, False,
                            ranks=ranks, org=org))
            else:
                add(Finding(k, clean_name(name), "arena", "paid", f"paid/proprietary ({org or 'unknown'})", "", False,
                            ranks=ranks, org=org))

        all_findings = sorted(findings.values(), key=lambda f: ({"free": 0, "open": 1, "paid": 2}[f.level], f.model))
        to_notify = []
        if not first_run:
            for f in all_findings:
                if f.level in ("free", "open") and f.key not in notified:
                    if f.level == "open" and not any(r[1] <= 60 for r in f.ranks):
                        continue  # only well-ranked open models are worth a pop-up
                    to_notify.append(f)
                    notified.add(f.key)

        # free models released recently (OpenRouter has dates)
        cutoff = time.time() - 30 * 86400
        recent = sorted((m for m in orouter if m["free"] and m["text"] and m["created"] >= cutoff),
                        key=lambda m: -m["created"])

        # remember what we've seen (keep old entries if a source failed this time)
        for src, ids in current.items():
            seen[src] = ids
        history = state.get("history") or []
        for f in all_findings:
            history.append({"ts": int(time.time()), **asdict(f)})
        state.update({"seen": seen, "notified": sorted(notified)[-2000:], "history": history[-300:],
                      "last_run": time.time()})
        self.save_state(state)
        log(f"scout: first_run={first_run} sources={sources} new={ {k: len(v) for k, v in new.items()} } "
            f"notify={[f.model for f in to_notify]}")
        return ScoutResult(first_run, all_findings, to_notify, recent, sources, ratings_updated,
                           list(current.get("nvidia", [])), orouter)


# ----------------------------------------------------------------------------- Windows pop-up

# Notifications are shown under FreeCode's own name and icon: the app id is registered for the current user at
# HKCU\Software\Classes\AppUserModelId\FreeCode.Agent (DisplayName + IconUri; removed by uninstall.bat).
# If that registration fails, PowerShell's id is used and the pop-up says "Windows PowerShell" instead.
TOAST_APP_ID = "FreeCode.Agent"
POWERSHELL_APP_ID = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe"
TOAST_ICON = Path(__file__).resolve().parent / "data" / "freecode.png"
_app_id_cache: List[str] = []


def register_toast_app_id() -> bool:
    """Register FreeCode as a notification sender for the current user (no admin rights needed)."""
    try:
        import winreg  # Windows only
        key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,
                                 "Software\\Classes\\AppUserModelId\\" + TOAST_APP_ID, 0, winreg.KEY_SET_VALUE)
        with key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, "FreeCode")
            if TOAST_ICON.exists():
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(TOAST_ICON))
        return True
    except Exception as e:
        log(f"toast: could not register app id: {e}")
        return False


def toast_app_id() -> str:
    """The app id notifications are sent with (registered once per run)."""
    if not _app_id_cache:
        _app_id_cache.append(TOAST_APP_ID if register_toast_app_id() else POWERSHELL_APP_ID)
    return _app_id_cache[0]


def toast_script(title: str, body: str, url: str = "", app_id: str = POWERSHELL_APP_ID) -> str:
    """PowerShell script that shows one notification."""

    def esc(s: str) -> str:
        # XML-escape and keep the script pure ASCII: PowerShell also treats curly quotes (’ ” …) as quote marks
        s = (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
             .replace("'", "&apos;"))
        return "".join(ch if ord(ch) < 128 else f"&#{ord(ch)};" for ch in s)

    def ps_str(s: str) -> str:  # PowerShell single-quoted string: no $ or ` expansion, ' is doubled
        return "'" + s.replace("'", "''") + "'"

    launch = f' activationType="protocol" launch="{esc(url)}"' if url else ""
    xml = (f"<toast{launch}><visual><binding template=\"ToastGeneric\"><text>{esc(title)}</text>"
           f"<text>{esc(body[:250])}</text></binding></visual></toast>")
    return (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]"
        " | Out-Null; "
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]"
        " | Out-Null; "
        "$x = New-Object Windows.Data.Xml.Dom.XmlDocument; "
        f"$x.LoadXml({ps_str(xml)}); "
        "$t = [Windows.UI.Notifications.ToastNotification]::new($x); "
        f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier({ps_str(app_id)}).Show($t)"
    )


def _toast_command(title: str, body: str, url: str) -> List[str]:
    import base64
    ps = toast_script(title, body, url, toast_app_id())
    enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
    return ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc]


def windows_toast(title: str, body: str, url: str = "") -> bool:
    """Show a Windows notification (fire-and-forget). Clicking it opens `url` when given."""
    if not IS_WINDOWS:
        return False
    try:
        subprocess.Popen(_toast_command(title, body, url), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=0x08000000)
        return True
    except Exception as e:
        log(f"toast: {e}")
        return False


def toast_selftest() -> str:
    """Send a test notification and wait for PowerShell, so errors can be reported (used by selftest.bat)."""
    if not IS_WINDOWS:
        return "notifications: not on Windows"
    try:
        p = subprocess.run(_toast_command("FreeCode self-test",
                                          "Windows notifications work - click to open the GitHub repo.",
                                          "https://github.com/hazemazizi/freecode-agent"),
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=60, creationflags=0x08000000)
        err = (p.stderr or b"").decode("utf-8", "replace").strip()
        if err.startswith("#< CLIXML"):  # PowerShell's XML error stream: keep only the error lines
            err = " ".join(re.findall(r'<S S="Error">(.*?)</S>', err)).replace("_x000D__x000A_", " ").strip()
        sender = "FreeCode" if toast_app_id() == TOAST_APP_ID else "Windows PowerShell"
        if p.returncode == 0 and not err:
            return f"notification sent (shown as '{sender}', app id {toast_app_id()})"
        return f"notification FAILED (exit {p.returncode}): {err[:800]}"
    except Exception as e:
        return f"notification FAILED: {e}"


# ----------------------------------------------------------------------------- unlock hints

def unlock_hints(cfg: Dict[str, Any], ratings: Ratings, nvidia_ids: List[str],
                 openrouter: List[Dict[str, Any]]) -> List[Tuple[str, str, str, str]]:
    """For providers without a key: (provider, best model there, why it's interesting, key url)."""
    specs = custom_provider_specs(cfg)
    out = []

    def best_of(ids: List[str]) -> Optional[Tuple[str, Any]]:
        scored = []
        for mid in ids:
            ts = ratings.task_score(mid, "general")
            if ts.score is not None and not ts.approx:
                scored.append((ts.score, mid, ts.primary()))
        if not scored:
            return None
        scored.sort(key=lambda t: -t[0])
        return scored[0][1], scored[0][2]

    candidates = {
        "nvidia": [i for i in nvidia_ids if not EXCLUDE.search(i.lower())],
        "openrouter": [m["id"] for m in openrouter if m["free"] and m["text"]],
        "gemini": [r[0] for r in ratings.board_top("overall", 400) if re.search(r"gemini[\w.\-]*flash", r[0], re.I)],
    }
    for pname in ("nvidia", "gemini", "openrouter", "cerebras", "mistral", "zai", "groq"):
        spec = specs.get(pname) or PROVIDERS.get(pname)
        if spec is None or get_api_key(spec, cfg) or not spec.free:  # never recommend a paid provider
            continue
        ids = candidates.get(pname) or list(spec.static_models)
        b = best_of(ids)
        if not b:
            continue
        mid, hit = b
        why = f"#{hit.rank} of {hit.total} overall on LMArena" if hit else ""
        out.append((PROVIDER_NAMES.get(pname, pname), clean_name(mid), why, KEY_PAGES.get(pname, spec.signup_url)))
    return out
