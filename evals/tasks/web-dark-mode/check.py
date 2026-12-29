import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

import re
html = read("index.html")
need(re.search(r"<button[^>]*id=[\"']theme-toggle[\"']", html), "no <button id=\"theme-toggle\">")
need(re.search(r"body\.dark\s*\{[^}]*background", html), "no body.dark CSS rule with a background")
need("<script" in html, "no script")
need(re.search(r"classList\.toggle\(\s*[\"']dark[\"']", html) or
     (re.search(r"classList\.add\(\s*[\"']dark", html) and re.search(r"classList\.remove\(\s*[\"']dark", html)),
     "the button should toggle the 'dark' class")
need(re.search(r"localStorage\.setItem\(\s*[\"']theme[\"']", html), "the choice is not saved in localStorage 'theme'")
need(re.search(r"localStorage\.getItem\(\s*[\"']theme[\"']", html), "the choice is not restored from localStorage")
need("My notes" in html, "the existing content was lost")
ok()
