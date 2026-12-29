import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checklib import *  # noqa: E402,F401,F403

js = """
const t = require('./todos.js');
let a = t.addTodo([], 'x'); a = t.addTodo(a, 'y'); a = t.addTodo(a, 'z');
const ids = a.map((x) => x.id);
const b = t.removeTodo(a, ids[1]);
const c = t.removeTodo(b, 999);
console.log(JSON.stringify([a.length, b.map((x) => x.text), c.length, typeof t.toggleTodo]));
"""
r = node("-e", js)
need(r.returncode == 0, "removeTodo is missing or broken: " + r.stderr[-300:])
need(r.stdout.strip() == '[3,["x","z"],2,"function"]', "wrong result: " + r.stdout)
ok()
