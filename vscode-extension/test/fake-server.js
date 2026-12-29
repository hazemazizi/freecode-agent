// A fake `freecode serve --stdio` for the protocol tests: scripted answers, same JSON-lines protocol.
"use strict";
const readline = require("readline");

let pending = null; // the prompt waiting for a permission answer
let slow = null; // a turn that runs until cancelled
const out = (obj) => process.stdout.write(JSON.stringify(obj) + "\n");

// one line split across two writes (the client must join them) and one stray non-JSON line
const ready = JSON.stringify({ type: "ready", version: "test", cwd: process.cwd(), model: "mock:fake", mode: "default" });
process.stdout.write(ready.slice(0, 20));
setTimeout(() => {
  process.stdout.write(ready.slice(20) + "\n");
  process.stdout.write("not json\n");
  process.stderr.write("fake server started\n");
}, 20);

function turnEnd(id, files) {
  out({ type: "turn_end", id, summary: { seconds: 0.1, files_changed: files, model: "mock:fake", requests: 1,
                                        prompt_tokens: 10, completion_tokens: 5 } });
}

readline.createInterface({ input: process.stdin }).on("line", (line) => {
  let msg;
  try {
    msg = JSON.parse(line);
  } catch {
    out({ type: "error", text: "invalid JSON line" });
    return;
  }
  if (msg.type === "prompt") {
    out({ type: "task", task: "coding", label: "Coding", confidence: 0.9 });
    if (msg.text === "edit") {
      out({ type: "text_delta", text: "Editing " });
      out({ type: "text_delta", text: "hello.py" });
      out({ type: "tool_start", tool: "edit_file", title: "edit_file(hello.py)" });
      out({ type: "permission_request", id: "p1", kind: "edit", title: "Edit hello.py?", dangerous: false,
            outside: false, always_label: "all edits",
            preview: { kind: "diff", path: "hello.py", diff: "@@ -1 +1 @@\n-a\n+b" } });
      pending = msg;
    } else if (msg.text === "slow") {
      slow = msg;
      out({ type: "text_delta", text: "thinking for a long time" });
    } else {
      out({ type: "text_delta", text: "echo: " + msg.text });
      turnEnd(msg.id, []);
    }
  } else if (msg.type === "permission") {
    if (!pending || msg.id !== "p1") {
      out({ type: "error", text: "no pending permission request" });
      return;
    }
    const p = pending;
    pending = null;
    if (msg.answer === "no") {
      out({ type: "tool_end", tool: "edit_file", summary: "denied: " + (msg.feedback || ""), error: true });
      turnEnd(p.id, []);
    } else {
      out({ type: "tool_end", tool: "edit_file", summary: "+1 -1", error: false,
            display: { kind: "diff", path: "hello.py", diff: "--- a/hello.py\n+++ b/hello.py\n@@ -1 +1 @@\n-a\n+b" } });
      turnEnd(p.id, ["hello.py"]);
    }
  } else if (msg.type === "cancel") {
    if (slow) {
      out({ type: "notice", level: "warning", text: "cancelled" });
      turnEnd(slow.id, []);
      slow = null;
    }
  } else if (msg.type === "command") {
    out({ type: "notice", level: "info", text: "ran " + msg.text });
    out({ type: "command_end", id: msg.id, command: msg.text.split(" ")[0], exit: msg.text === "/exit" });
    if (msg.text === "/exit") process.exit(0);
  } else {
    out({ type: "error", text: "unknown message type " + JSON.stringify(msg.type) });
  }
}).on("close", () => process.exit(0));
