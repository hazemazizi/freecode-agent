"""Secret guard (plan 15): API keys, passwords and private keys never reach a cloud model by accident.

Everything sent to a cloud provider (user messages, attachments, tool results such as file reads and command
output) goes through `SecretGuard.redact_messages`: each secret becomes a placeholder like
`[SECRET:github_token:1]`. A per-session map placeholder -> value lets the edit tools put the real value back
on disk when the model writes text that contains a placeholder (`restore`). Values are never logged and never
saved in session files (`Session.scrub`). Local providers (Ollama, custom servers on localhost) see the real text.

Setting `secret_guard`: "redact" (default) | "ask" (confirm before a new secret is sent; "no" = redact) | "off".
"""
from __future__ import annotations

import copy
import math
import re
import threading
from pathlib import PurePath
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

MODES = ("redact", "ask", "off")

# (kind, regex). The whole match is the secret unless the regex has a group named "v".
DETECTORS: List[Tuple[str, "re.Pattern[str]"]] = [
    ("private_key", re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----[\s\S]+?"
                               r"-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})\b")),
    ("stripe_key", re.compile(r"\b[sr]k_live_[A-Za-z0-9]{20,}\b")),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}")),
    ("openai_key", re.compile(r"\bsk-(?:proj-|or-v1-|or-|svcacct-)?[A-Za-z0-9_\-]{20,}")),
    ("nvidia_key", re.compile(r"\bnvapi-[A-Za-z0-9_\-]{20,}")),
    ("google_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("groq_key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b")),
    ("huggingface_token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b")),
    ("slack_token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
]

# NAME=value / name: "value" lines whose name says secret; the value must look random (entropy check)
ASSIGNMENT = re.compile(
    r"""(?im)(?P<name>[A-Za-z0-9_.\-]*(?:passw(?:or)?d|passwd|pwd|secret|token|api[_\-]?key|apikey|access[_\-]?key|"""
    r"""private[_\-]?key|auth[_\-]?key|client[_\-]?secret|credentials?)[A-Za-z0-9_\-]*)["']?\s*(?::=|=|:)\s*"""
    r"""(?P<q>["']?)(?P<v>[^\s"'`,;)}\]]{6,})(?P=q)""")
ENV_LINE = re.compile(r"(?m)^\s*(?:export\s+)?(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?P<q>[\"']?)(?P<v>[^\r\n\"']+)(?P=q)\s*$")
PLACEHOLDER = re.compile(r"\[SECRET:[a-z_]+:\d+\]")
NOT_SECRET = re.compile(r"^(?:true|false|none|null|nil|yes|no|changeme|change_me|password|secret|token|example|"
                        r"x+|\*+|\.+|your[_\-].*|<.*>|\$.*|%.*%|\{.*\}|.*\(.*|process\.env.*|os\.environ.*|"
                        r"os\.getenv.*|env\..*|settings\..*|config\..*|self\..*|this\..*|args\..*|req\..*)$", re.I)


def entropy(s: str) -> float:
    """Shannon entropy in bits per character."""
    if not s:
        return 0.0
    counts: Dict[str, int] = {}
    for ch in s:
        counts[ch] = counts.get(ch, 0) + 1
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


def looks_random(value: str, password: bool = False) -> bool:
    """A value that looks like a real secret, not code (an identifier, a number, a placeholder)."""
    v = value.strip()
    if NOT_SECRET.match(v) or PLACEHOLDER.search(v):
        return False
    if re.fullmatch(r"[\d.]+", v) or re.fullmatch(r"[A-Za-z_][A-Za-z_]*", v) and not password:
        return False  # a number, or a plain identifier like `api_key = token`
    if password:
        return len(v) >= 6 and entropy(v) >= 2.2
    return len(v) >= 8 and entropy(v) >= 3.0 and bool(re.search(r"\d", v)) and bool(re.search(r"[A-Za-z]", v))


def find_secrets(text: str, source: str = "") -> List[Tuple[str, str]]:
    """(kind, value) for every secret in text. `source` is a file name: every value in a .env* file is a secret."""
    found: List[Tuple[str, str]] = []
    seen = set()

    def add(kind: str, value: str) -> None:
        if value and value not in seen and not PLACEHOLDER.fullmatch(value):
            seen.add(value)
            found.append((kind, value))

    for kind, rx in DETECTORS:
        for m in rx.finditer(text):
            v = m.group(0)
            if kind == "openai_key" and not re.search(r"\d", v):
                continue  # "sk-learn-something-long" is a name, not a key
            add(kind, v)
    plain = PLACEHOLDER.sub(" ", text)  # "[SECRET:github_token:1]" itself reads like `SECRET: value`
    for m in ASSIGNMENT.finditer(plain):
        v = m.group("v")
        if any(v in s or s in v for s in seen):
            continue
        if looks_random(v, password=bool(re.search(r"pass|pwd", m.group("name"), re.I))):
            add("password" if re.search(r"pass|pwd", m.group("name"), re.I) else "secret_value", v)
    if source and PurePath(source.replace("\\", "/")).name.lower().startswith(".env") and \
            not source.lower().endswith((".example", ".sample", ".template")):
        for m in ENV_LINE.finditer(plain):
            v = m.group("v").strip()
            if len(v) >= 4 and not PLACEHOLDER.search(v) and not any(v in s for s in seen):
                add("env_value", v)
    return found


def is_local(spec: Any) -> bool:
    """Ollama and custom servers on this machine never get filtered."""
    if spec is None:
        return False
    if getattr(spec, "name", "") == "ollama":
        return True
    host = (urlparse(getattr(spec, "base_url", "") or "").hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or host.endswith(".localhost")


class SecretGuard:
    def __init__(self, cfg: Dict[str, Any], notice: Optional[Callable[[str], None]] = None,
                 ask: Optional[Callable[[str], bool]] = None):
        self.cfg = cfg
        self.notice = notice or (lambda s: None)
        self.ask = ask
        self.by_value: Dict[str, str] = {}       # value -> placeholder
        self.by_placeholder: Dict[str, str] = {}  # placeholder -> value
        self.allowed: set = set()                 # values the user chose to send ("ask" mode)
        self.counts: Dict[str, int] = {}
        self.found: List[Dict[str, str]] = []     # kind, placeholder, source (never the value)
        self._lock = threading.Lock()

    @property
    def mode(self) -> str:
        m = str(self.cfg.get("secret_guard", "redact") or "redact").lower()
        return m if m in MODES else "redact"

    def applies_to(self, spec: Any) -> bool:
        return self.mode != "off" and not is_local(spec)

    def _placeholder(self, kind: str, value: str, source: str) -> Optional[str]:
        with self._lock:
            if value in self.allowed:
                return None
            ph = self.by_value.get(value)
            if ph:
                return ph
            n = self.counts.get(kind, 0) + 1
            self.counts[kind] = n
            ph = f"[SECRET:{kind}:{n}]"
            self.by_value[value] = ph
            self.by_placeholder[ph] = value
            self.found.append({"kind": kind, "placeholder": ph, "source": source or "conversation"})
        return ph

    def scan(self, text: str, source: str = "") -> int:
        """Register the secrets in text (a tool result, the user's message) and tell the user about new ones.
        In "ask" mode the user decides whether new secrets may be sent. Returns how many new secrets were found."""
        if self.mode == "off" or not text:
            return 0
        new = [(k, v) for k, v in find_secrets(text, source) if v not in self.by_value and v not in self.allowed]
        if not new:
            return 0
        kinds = ", ".join(sorted({k.replace("_", " ") for k, _ in new}))
        where = f" in {source}" if source else ""
        if self.mode == "ask" and self.ask is not None:
            if self.ask(f"{len(new)} secret(s){where} ({kinds}). Send them to cloud models as they are?"):
                with self._lock:
                    self.allowed.update(v for _, v in new)
                return len(new)
        names = [self._placeholder(k, v, source) for k, v in new]
        self.notice(f"secret guard: hid {len(new)} secret(s){where} from cloud models ({kinds}) -> "
                    + ", ".join(n for n in names if n) + "  (/secrets)")
        return len(new)

    def redact(self, text: str, source: str = "") -> str:
        if self.mode == "off" or not isinstance(text, str) or not text:
            return text
        for kind, value in find_secrets(text, source):
            self._placeholder(kind, value, source)
        if not self.by_value:
            return text
        # longest first, so a value inside another value doesn't break the longer one
        for value in sorted(self.by_value, key=len, reverse=True):
            if value in text:
                text = text.replace(value, self.by_value[value])
        return text

    def _walk(self, obj: Any, fn: Callable[[str], str]) -> Any:
        if isinstance(obj, str):
            return fn(obj)
        if isinstance(obj, list):
            return [self._walk(x, fn) for x in obj]
        if isinstance(obj, dict):
            return {k: (v if k in ("role", "tool_call_id", "id", "type", "image_url") else self._walk(v, fn))
                    for k, v in obj.items()}
        return obj

    def redact_messages(self, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """A redacted copy of a request's messages (system prompt included: FREECODE.md can hold secrets too)."""
        if self.mode == "off":
            return messages
        return self._walk(copy.deepcopy(messages), self.redact)

    def scrub(self, obj: Any) -> Any:
        """A copy safe to write to disk: known secrets and any newly found ones replaced (session files)."""
        if self.mode == "off":
            return obj
        return self._walk(copy.deepcopy(obj), self.redact)

    def restore(self, obj: Any) -> Any:
        """Put the real values back where the model wrote placeholders (edit/write tool arguments)."""
        if not self.by_placeholder:
            return obj

        def put_back(s: str) -> str:
            return PLACEHOLDER.sub(lambda m: self.by_placeholder.get(m.group(0), m.group(0)), s)
        return self._walk(obj, put_back)

    def report(self) -> List[Dict[str, str]]:
        return list(self.found)
