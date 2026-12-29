// FreeCode chat webview. Talks to chatView.ts with postMessage; renders the server's protocol events.
(function () {
  "use strict";
  const vscode = acquireVsCodeApi();
  const $ = (id) => document.getElementById(id);
  const log = $("log");
  const input = $("input");
  const sendBtn = $("send");
  const stopBtn = $("stop");

  let busy = false;
  let answer = null; // {el, text} of the assistant message being streamed
  let reasoning = null; // {el, body, text}
  let tool = null; // {el, sum} of the running tool step
  let renderQueued = false;
  const editButtons = new Map(); // edit index -> button

  // ------------------------------------------------------------------ helpers
  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function add(node) {
    const stick = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
    log.appendChild(node);
    if (stick) log.scrollTop = log.scrollHeight;
    return node;
  }

  function scrollDown() {
    if (log.scrollHeight - log.scrollTop - log.clientHeight < 160) log.scrollTop = log.scrollHeight;
  }

  function button(label, cls, onClick, title) {
    const b = el("button", cls, label);
    if (title) b.title = title;
    b.addEventListener("click", onClick);
    return b;
  }

  function setBusy(on) {
    busy = on;
    stopBtn.hidden = !on;
    sendBtn.disabled = on;
    document.body.classList.toggle("busy", on);
  }

  function badge(id, text, title) {
    const b = $(id);
    b.textContent = text || "";
    b.hidden = !text;
    if (title) b.title = title;
  }

  function endStreams() {
    answer = null;
    reasoning = null;
  }

  // ------------------------------------------------------------------ markdown (small, safe: text nodes only)
  function inline(parent, text) {
    const re = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\s][^*\n]*\*)|(\[[^\]\n]+\]\((https?:\/\/[^)\s]+)\))/g;
    let last = 0;
    let m;
    while ((m = re.exec(text))) {
      if (m.index > last) parent.appendChild(document.createTextNode(text.slice(last, m.index)));
      const s = m[0];
      if (m[1]) parent.appendChild(el("code", "", s.slice(1, -1)));
      else if (m[2]) parent.appendChild(el("strong", "", s.slice(2, -2)));
      else if (m[3]) parent.appendChild(el("em", "", s.slice(1, -1)));
      else {
        const a = el("a", "", s.slice(1, s.indexOf("](")));
        a.href = m[5];
        parent.appendChild(a);
      }
      last = m.index + s.length;
    }
    if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)));
  }

  function markdown(text) {
    const root = el("div", "md");
    const lines = text.split("\n");
    let list = null;
    let para = null;
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      const fence = /^\s*(```+|~~~+)\s*([\w+-]*)/.exec(line);
      if (fence) {
        list = para = null;
        const body = [];
        i++;
        while (i < lines.length && !lines[i].trim().startsWith(fence[1])) body.push(lines[i++]);
        const pre = el("pre");
        const code = el("code", fence[2] ? "lang-" + fence[2] : "", body.join("\n"));
        pre.appendChild(code);
        root.appendChild(pre);
        continue;
      }
      const h = /^(#{1,6})\s+(.*)$/.exec(line);
      const li = /^\s*([-*+]|\d+[.)])\s+(.*)$/.exec(line);
      if (h) {
        list = para = null;
        const e = el("h" + Math.min(6, h[1].length + 2));
        inline(e, h[2]);
        root.appendChild(e);
      } else if (li) {
        para = null;
        const ordered = /\d/.test(li[1]);
        if (!list || list.ordered !== ordered) {
          list = { node: el(ordered ? "ol" : "ul"), ordered };
          root.appendChild(list.node);
        }
        const item = el("li");
        inline(item, li[2]);
        list.node.appendChild(item);
      } else if (/^\s*>/.test(line)) {
        list = para = null;
        const q = el("blockquote");
        inline(q, line.replace(/^\s*>\s?/, ""));
        root.appendChild(q);
      } else if (!line.trim()) {
        list = para = null;
      } else {
        list = null;
        if (!para) {
          para = el("p");
          root.appendChild(para);
        } else {
          para.appendChild(document.createElement("br"));
        }
        inline(para, line);
      }
    }
    return root;
  }

  function renderAnswer() {
    renderQueued = false;
    if (!answer) return;
    answer.el.replaceChildren(markdown(answer.text));
    scrollDown();
  }

  // ------------------------------------------------------------------ displays (diffs, new files, todos)
  function diffBlock(diff) {
    const pre = el("pre", "diff");
    for (const line of diff.split("\n")) {
      let cls = "";
      if (line.startsWith("+++") || line.startsWith("---")) cls = "meta";
      else if (line.startsWith("@@")) cls = "hunk";
      else if (line.startsWith("+")) cls = "add";
      else if (line.startsWith("-")) cls = "del";
      pre.appendChild(el("span", cls, line + "\n"));
    }
    return pre;
  }

  function displayBlock(d) {
    if (!d) return null;
    if (d.kind === "diff") return diffBlock(d.diff || "");
    if (d.kind === "new") return el("pre", "newfile", d.content || "");
    if (d.kind === "todos") {
      const ul = el("ul", "todos");
      for (const t of d.todos || []) {
        const mark = t.status === "completed" ? "✓" : t.status === "in_progress" ? "▸" : "○";
        ul.appendChild(el("li", t.status || "", mark + " " + (t.content || "")));
      }
      return ul;
    }
    if (d.kind === "command") {
      const pre = el("pre", "command", "$ " + (d.command || ""));
      if (d.description) {
        const box = el("div");
        box.appendChild(el("div", "dim", d.description));
        box.appendChild(pre);
        return box;
      }
      return pre;
    }
    return el("pre", "", d.text || "");
  }

  // ------------------------------------------------------------------ server events
  function onEvent(ev, editIndex) {
    switch (ev.type) {
      case "ready":
        badge("status", "ready");
        $("status").className = "badge ok";
        badge("model", ev.model);
        badge("mode", ev.mode && ev.mode !== "default" ? ev.mode : "");
        break;
      case "model":
        badge("model", ev.label);
        break;
      case "task":
        badge("task", ev.label, "Task type: " + ev.label + (ev.confidence < 0.6 ? " (best guess)" : ""));
        break;
      case "text_delta":
        if (reasoning) reasoning = null;
        if (!answer) {
          answer = { el: add(el("div", "msg assistant")), text: "" };
        }
        answer.text += ev.text;
        if (!renderQueued) {
          renderQueued = true;
          requestAnimationFrame(renderAnswer);
        }
        break;
      case "reasoning_delta":
        if (!reasoning) {
          const d = add(el("details", "reasoning"));
          d.appendChild(el("summary", "", "Thinking…"));
          reasoning = { el: d, body: d.appendChild(el("div", "body")), text: "" };
        }
        reasoning.text += ev.text;
        reasoning.body.textContent = reasoning.text;
        break;
      case "tool_start": {
        renderAnswer();
        endStreams();
        const d = add(el("details", "tool running"));
        const sum = d.appendChild(el("summary"));
        sum.appendChild(el("span", "spin", ""));
        sum.appendChild(el("span", "title", ev.title || ev.tool));
        tool = { el: d, sum };
        break;
      }
      case "tool_end": {
        if (!tool) {
          const d = add(el("details", "tool"));
          tool = { el: d, sum: d.appendChild(el("summary")) };
          tool.sum.appendChild(el("span", "title", ev.tool));
        }
        const t = tool;
        tool = null;
        t.el.classList.remove("running");
        t.el.classList.toggle("error", !!ev.error);
        const spin = t.sum.querySelector(".spin");
        if (spin) spin.remove();
        t.sum.insertBefore(el("span", ev.error ? "mark err" : "mark ok", ev.error ? "✗" : "✓"), t.sum.firstChild);
        if (ev.summary) t.sum.appendChild(el("span", "result", " — " + ev.summary));
        const block = displayBlock(ev.display);
        if (block) t.el.appendChild(block);
        if (editIndex !== undefined) {
          const b = button("View diff", "link", (e) => {
            e.preventDefault();
            vscode.postMessage({ type: "viewEdit", index: editIndex });
          }, "Open this edit in VS Code's diff view");
          t.sum.appendChild(b);
          editButtons.set(editIndex, b);
        }
        scrollDown();
        break;
      }
      case "permission_request":
        renderAnswer();
        endStreams();
        permissionCard(ev);
        break;
      case "notice": {
        renderAnswer();
        endStreams();
        const n = add(el("div", "notice " + (ev.level || "info")));
        if (ev.markdown) n.appendChild(markdown(ev.text || ""));
        else n.textContent = ev.text || "";
        break;
      }
      case "error":
        endStreams();
        add(el("div", "notice error", ev.text || "error"));
        break;
      case "turn_end":
        renderAnswer();
        endStreams();
        setBusy(false);
        turnFooter(ev.summary || {});
        break;
      case "command_end":
        endStreams();
        setBusy(false);
        break;
    }
  }

  function permissionCard(ev) {
    const card = add(el("div", "permission" + (ev.dangerous ? " dangerous" : "")));
    card.appendChild(el("div", "ptitle", (ev.dangerous ? "⚠ " : "") + (ev.title || "Allow?")));
    if (ev.outside) card.appendChild(el("div", "dim", "Outside the project folder."));
    const block = displayBlock(ev.preview);
    if (block) card.appendChild(block);
    const row = card.appendChild(el("div", "row"));
    const feedback = el("input", "feedback");
    feedback.placeholder = "Optional: tell FreeCode what to do instead";
    const reply = (ans) => {
      vscode.postMessage({ type: "permission", id: ev.id, answer: ans,
                           feedback: ans === "no" ? feedback.value.trim() : "" });
      row.replaceChildren(el("span", "answered " + ans,
        ans === "yes" ? "Allowed" : ans === "always" ? "Allowed: " + (ev.always_label || "always") : "Denied"));
      feedback.remove();
    };
    row.appendChild(button("Yes", "", () => reply("yes")));
    if (!ev.dangerous) {
      row.appendChild(button(ev.always_label ? "Always: " + ev.always_label : "Always", "secondary",
                             () => reply("always")));
    }
    row.appendChild(button("No", "danger", () => reply("no")));
    card.appendChild(feedback);
    feedback.addEventListener("keydown", (e) => {
      if (e.key === "Enter") reply("no");
    });
    scrollDown();
  }

  function turnFooter(s) {
    const f = add(el("div", "turn-end"));
    const parts = [];
    if (s.seconds !== undefined) parts.push(s.seconds + "s");
    if (s.model) parts.push(s.model);
    if (s.requests) parts.push(s.requests + (s.requests === 1 ? " request" : " requests"));
    const files = s.files_changed || [];
    if (files.length) parts.push(files.length + (files.length === 1 ? " file changed" : " files changed"));
    f.appendChild(el("span", "dim", parts.join(" · ")));
    if (files.length) {
      f.appendChild(button("View diff", "link", () => vscode.postMessage({ type: "viewTurn" })));
      f.appendChild(button("Undo", "link", () => vscode.postMessage({ type: "undo" })));
      const ul = f.appendChild(el("ul", "files"));
      for (const p of files) {
        const li = ul.appendChild(el("li"));
        li.appendChild(button(p, "link", () => vscode.postMessage({ type: "openFile", path: p })));
      }
    }
  }

  // ------------------------------------------------------------------ extension messages
  window.addEventListener("message", (e) => {
    const m = e.data || {};
    switch (m.type) {
      case "event":
        onEvent(m.ev, m.editIndex);
        break;
      case "user":
        renderAnswer();
        endStreams();
        add(el("div", "msg user", m.text));
        setBusy(true); // until turn_end / command_end
        break;
      case "error":
        add(el("div", "notice error", m.text));
        break;
      case "status": {
        const st = $("status");
        st.textContent = m.state;
        st.className = "badge " + (m.state === "stopped" ? "bad" : "");
        if (m.state !== "ready") setBusy(false);
        if (m.text) {
          const n = add(el("div", "notice " + (m.state === "stopped" ? "error" : "info")));
          n.appendChild(markdown(m.text));
          const row = n.appendChild(el("div", "row"));
          row.appendChild(button("Restart", "secondary", () => vscode.postMessage({ type: "restart" })));
          if (m.setupHint) {
            row.appendChild(button("Settings", "secondary", () => vscode.postMessage({ type: "settings" }),
                                   "Set freecode.path to the full path of the freecode command"));
          }
        }
        break;
      }
      case "clear":
        log.replaceChildren();
        editButtons.clear();
        endStreams();
        badge("task", "");
        break;
      case "undone":
        for (const i of m.indexes || []) {
          const b = editButtons.get(i);
          if (b) {
            b.textContent = "undone";
            b.disabled = true;
          }
        }
        break;
    }
  });

  // ------------------------------------------------------------------ composer
  function send() {
    const text = input.value.trim();
    if (!text || busy) return;
    input.value = "";
    vscode.postMessage({ type: "prompt", text });
  }

  sendBtn.addEventListener("click", send);
  stopBtn.addEventListener("click", () => vscode.postMessage({ type: "cancel" }));
  $("undo").addEventListener("click", () => vscode.postMessage({ type: "undo" }));
  $("diff").addEventListener("click", () => vscode.postMessage({ type: "viewTurn" }));
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      send();
    } else if (e.key === "Escape" && busy) {
      vscode.postMessage({ type: "cancel" });
    }
  });
  ["model", "task", "mode"].forEach((id) => badge(id, ""));
  setBusy(false);
  vscode.postMessage({ type: "webviewReady" });
})();
