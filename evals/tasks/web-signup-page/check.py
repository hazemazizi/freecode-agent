import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

from html.parser import HTMLParser


class P(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.text, self.stack = [], {}, []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.stack:
            self.stack.remove(tag)

    def handle_data(self, data):
        if self.stack:
            self.text[self.stack[-1]] = self.text.get(self.stack[-1], "") + data


p = P()
p.feed(read("index.html"))
tags = p.tags
need("sign up" in p.text.get("h1", "").lower(), "the <h1> should say 'Sign up'")
need(any(t == "form" for t, _ in tags), "no <form>")
inputs = {a.get("id"): a for t, a in tags if t == "input"}
email, pw = inputs.get("email"), inputs.get("password")
need(email and email.get("type") == "email" and "required" in email, "email input needs type=email and required")
need(pw and pw.get("type") == "password" and "required" in pw, "password input needs type=password and required")
need(pw.get("minlength") == "8", "password input needs minlength=8")
labels = {a.get("for") for t, a in tags if t == "label"}
need({"email", "password"} <= labels, "each input needs a <label for=...>")
need(any(t == "button" and a.get("type", "submit") == "submit" for t, a in tags)
     or any(t == "input" and a.get("type") == "submit" for t, a in tags), "no submit button")
need(any(t == "link" and "style.css" in (a.get("href") or "") for t, a in tags), "style.css is not linked")
need(read("style.css").strip(), "style.css is empty")
ok()
