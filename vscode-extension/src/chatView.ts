// The sidebar chat: owns the `freecode serve --stdio` process and bridges it to the webview (media/chat.js).
import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";
import { Edit, textBeforeTurn, textsAround } from "./diffs";
import { FreeCodeClient, PermissionAnswer, ServerEvent } from "./protocol";

const BEFORE_SCHEME = "freecode-before";

interface TurnEdit extends Edit {
  turn: string;
}

/** Text shown on the left side of a diff (the file before an edit), served from memory. */
export class BeforeProvider implements vscode.TextDocumentContentProvider {
  private texts = new Map<string, string>();
  private seq = 0;

  uri(file: string, text: string): vscode.Uri {
    this.seq += 1;
    const key = String(this.seq);
    this.texts.set(key, text);
    if (this.texts.size > 200) {
      this.texts.delete(this.texts.keys().next().value as string);
    }
    return vscode.Uri.from({ scheme: BEFORE_SCHEME, path: "/" + file.replace(/\\/g, "/").replace(/^\/+/, ""),
                             query: key });
  }

  provideTextDocumentContent(uri: vscode.Uri): string {
    return this.texts.get(uri.query) ?? "";
  }
}

export class ChatViewProvider implements vscode.WebviewViewProvider {
  static readonly viewId = "freecode.chat";

  private view: vscode.WebviewView | undefined;
  private client: FreeCodeClient | undefined;
  private cwd = "";
  private stderrTail: string[] = [];
  private edits: TurnEdit[] = [];
  private turn = ""; // id of the running (or last) prompt
  private lastEditTurn = "";
  private busy = false;
  private pendingUndo: string | undefined; // id of a running /undo command
  private queue: unknown[] = []; // messages for a webview that is not ready yet
  private webviewReady = false;

  constructor(private readonly ctx: vscode.ExtensionContext, private readonly log: vscode.OutputChannel,
              private readonly before: BeforeProvider) {}

  static register(ctx: vscode.ExtensionContext, log: vscode.OutputChannel): ChatViewProvider {
    const before = new BeforeProvider();
    const provider = new ChatViewProvider(ctx, log, before);
    ctx.subscriptions.push(
      vscode.workspace.registerTextDocumentContentProvider(BEFORE_SCHEME, before),
      vscode.window.registerWebviewViewProvider(ChatViewProvider.viewId, provider,
                                                { webviewOptions: { retainContextWhenHidden: true } }),
      vscode.workspace.onDidChangeConfiguration((e) => {
        if (e.affectsConfiguration("freecode") && provider.client) {
          void provider.restart();
        }
      }),
      { dispose: () => void provider.client?.stop(2000) },
    );
    return provider;
  }

  // ------------------------------------------------------------------ webview
  resolveWebviewView(view: vscode.WebviewView): void {
    this.view = view;
    this.webviewReady = false;
    const media = vscode.Uri.joinPath(this.ctx.extensionUri, "media");
    view.webview.options = { enableScripts: true, localResourceRoots: [media] };
    view.webview.html = this.html(view.webview, media);
    view.webview.onDidReceiveMessage((m) => this.onWebviewMessage(m));
    view.onDidDispose(() => {
      this.view = undefined;
      this.webviewReady = false;
    });
    this.ensureServer();
  }

  private post(msg: unknown): void {
    if (this.view && this.webviewReady) {
      void this.view.webview.postMessage(msg);
    } else {
      this.queue.push(msg);
    }
  }

  private html(webview: vscode.Webview, media: vscode.Uri): string {
    const nonce = [...Array(24)].map(() => Math.floor(Math.random() * 36).toString(36)).join("");
    const css = webview.asWebviewUri(vscode.Uri.joinPath(media, "chat.css"));
    const js = webview.asWebviewUri(vscode.Uri.joinPath(media, "chat.js"));
    const csp = `default-src 'none'; style-src ${webview.cspSource}; script-src 'nonce-${nonce}'; ` +
                `img-src ${webview.cspSource} data:;`;
    return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="${csp}">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="stylesheet" href="${css}">
<title>FreeCode</title>
</head>
<body>
<header id="bar">
  <span id="status" class="badge">starting</span>
  <span id="model" class="badge model" title="Model"></span>
  <span id="task" class="badge task" title="Task type (routing)"></span>
  <span id="mode" class="badge mode" title="Permission mode"></span>
</header>
<main id="log" aria-live="polite"></main>
<footer id="composer">
  <textarea id="input" rows="3" placeholder="Ask FreeCode… (Enter to send, Shift+Enter for a new line, /help for commands)"></textarea>
  <div class="row">
    <button id="undo" class="secondary" title="Revert the file changes of the last turn (/undo)">Undo</button>
    <button id="diff" class="secondary" title="Open the last turn's changes in the diff view">View diff</button>
    <span class="grow"></span>
    <button id="stop" class="danger" hidden title="Stop the running turn">Stop</button>
    <button id="send" title="Send (Enter)">Send</button>
  </div>
</footer>
<script nonce="${nonce}" src="${js}"></script>
</body>
</html>`;
  }

  private onWebviewMessage(m: any): void {
    switch (m?.type) {
      case "webviewReady": {
        this.webviewReady = true;
        const queued = this.queue;
        this.queue = [];
        queued.forEach((q) => void this.view?.webview.postMessage(q));
        this.ensureServer();
        break;
      }
      case "prompt":
        this.submit(String(m.text ?? ""));
        break;
      case "permission":
        this.client?.permission(String(m.id), m.answer as PermissionAnswer, m.feedback ? String(m.feedback) : undefined);
        break;
      case "cancel":
        this.stopTurn();
        break;
      case "undo":
        this.undo();
        break;
      case "viewTurn":
        void this.viewTurnDiff();
        break;
      case "viewEdit":
        void this.viewEdit(Number(m.index));
        break;
      case "openFile":
        void this.openFile(String(m.path));
        break;
      case "restart":
        void this.restart();
        break;
      case "settings":
        void vscode.commands.executeCommand("workbench.action.openSettings", "freecode");
        break;
    }
  }

  // ------------------------------------------------------------------ server
  ensureServer(): void {
    if (this.client?.running) {
      return;
    }
    const folder = vscode.workspace.workspaceFolders?.[0];
    if (!folder) {
      this.post({ type: "status", state: "stopped", text: "Open a folder to start FreeCode in it." });
      return;
    }
    const cfg = vscode.workspace.getConfiguration("freecode");
    const command = (cfg.get<string>("path") || "freecode").trim();
    const extraArgs = [...(cfg.get<string[]>("args") ?? [])];
    const mode = cfg.get<string>("mode");
    if (mode) {
      extraArgs.push("--mode", mode);
    }
    this.cwd = folder.uri.fsPath;
    this.stderrTail = [];
    const client = new FreeCodeClient({ command, extraArgs, cwd: this.cwd });
    this.client = client;
    this.log.appendLine(`[start] ${command} serve --stdio ${extraArgs.join(" ")}  (in ${this.cwd})`);
    client.on("event", (ev: ServerEvent) => {
      if (this.client === client) {
        this.onServerEvent(ev);
      }
    });
    client.on("stderr", (line: string) => {
      this.log.appendLine(line);
      this.stderrTail.push(line);
      if (this.stderrTail.length > 20) {
        this.stderrTail.shift();
      }
    });
    client.on("badLine", (line: string) => this.log.appendLine(`[not JSON] ${line}`));
    client.on("spawnError", (e: Error) => {
      if (this.client === client) {
        this.serverGone(`Could not start \`${command}\`: ${e.message}`, true);
      }
    });
    client.on("exit", (code: number | null, signal: string | null) => {
      this.log.appendLine(`[exit] code ${code}${signal ? `, signal ${signal}` : ""}`);
      if (this.client !== client) {
        return;
      }
      const why = client.ready ? "FreeCode stopped." : `\`${command} serve --stdio\` exited before it was ready ` +
        `(code ${code}).` + (this.stderrTail.length ? "\n\n```\n" + this.stderrTail.slice(-8).join("\n") + "\n```" : "");
      this.serverGone(why, !client.ready);
    });
    this.post({ type: "status", state: "starting", text: "" });
    client.start();
  }

  private serverGone(text: string, setupHint: boolean): void {
    this.client = undefined;
    this.busy = false;
    this.post({ type: "status", state: "stopped", text, setupHint });
  }

  async restart(): Promise<void> {
    const old = this.client;
    this.client = undefined;
    this.busy = false;
    if (old) {
      await old.stop(3000);
    }
    this.ensureServer();
  }

  async newChat(): Promise<void> {
    this.edits = [];
    this.post({ type: "clear" });
    if (this.client?.running && !this.busy) {
      this.client.command("/clear");
    } else {
      await this.restart();
    }
  }

  private onServerEvent(ev: ServerEvent): void {
    const msg: Record<string, unknown> = { type: "event", ev };
    switch (ev.type) {
      case "tool_end": {
        const d = ev.display;
        if (d && (d.kind === "diff" || d.kind === "new") && d.path) {
          this.edits.push({ turn: this.turn, path: String(d.path), display: d });
          this.lastEditTurn = this.turn;
          msg.editIndex = this.edits.length - 1;
        }
        break;
      }
      case "turn_end":
        this.busy = false;
        break;
      case "command_end":
        if (this.pendingUndo !== undefined && ev.id === this.pendingUndo) {
          this.pendingUndo = undefined;
          this.forgetTurn(this.lastEditTurn);
        }
        break;
    }
    this.post(msg);
  }

  // ------------------------------------------------------------------ actions
  submit(text: string): void {
    text = text.trim();
    if (!text) {
      return;
    }
    this.ensureServer();
    const client = this.client;
    if (!client) {
      return;
    }
    if (this.busy) {
      this.post({ type: "error", text: "A turn is running: wait or press Stop." });
      return;
    }
    if (text.startsWith("/")) {
      if (/^\/undo\b/.test(text)) {
        this.undo();
        return;
      }
      if (/^\/(clear|new)\b/.test(text)) {
        void this.newChat();
        return;
      }
      this.post({ type: "user", text });
      client.command(text);
      return;
    }
    this.turn = client.nextId("t");
    this.busy = true;
    this.post({ type: "user", text, id: this.turn });
    if (!client.prompt(text, this.turn)) {
      this.busy = false;
      this.post({ type: "error", text: "FreeCode is not running (Restart from the view's toolbar)." });
    }
  }

  stopTurn(): void {
    this.client?.cancel();
  }

  undo(): void {
    if (!this.client?.running) {
      return;
    }
    if (this.busy) {
      this.post({ type: "error", text: "Stop the running turn before /undo." });
      return;
    }
    this.post({ type: "user", text: "/undo" });
    this.pendingUndo = this.client.command("/undo");
  }

  private forgetTurn(turn: string): void {
    const gone = new Set<number>();
    this.edits.forEach((e, i) => {
      if (e.turn === turn) {
        gone.add(i);
        e.turn = "undone:" + e.turn;
      }
    });
    // indexes stay stable for the buttons already shown; /undo again reverts the turn before
    this.lastEditTurn = this.live().pop()?.turn ?? "";
    this.post({ type: "undone", indexes: [...gone] });
  }

  private live(): TurnEdit[] {
    return this.edits.filter((e) => !e.turn.startsWith("undone:"));
  }

  private abs(file: string): string {
    return path.isAbsolute(file) ? file : path.join(this.cwd, file);
  }

  private read(file: string): string | undefined {
    try {
      return fs.readFileSync(this.abs(file), "utf8");
    } catch {
      return undefined;
    }
  }

  private async viewEdit(index: number): Promise<void> {
    const e = this.edits[index];
    if (!e) {
      return;
    }
    if (e.turn.startsWith("undone:")) {
      void vscode.window.showInformationMessage("FreeCode: that change was undone.");
      return;
    }
    const live = this.live();
    const i = live.indexOf(e);
    const r = textsAround(live, i, this.read(e.path));
    if (!r) {
      return this.showRawDiff(e);
    }
    const isLast = live.slice(i + 1).every((x) => x.path !== e.path);
    const left = this.before.uri(e.path, r.before ?? "");
    const right = isLast && fs.existsSync(this.abs(e.path)) ? vscode.Uri.file(this.abs(e.path))
                                                            : this.before.uri(e.path, r.after);
    const label = r.before === undefined ? "new file" : "FreeCode edit";
    await vscode.commands.executeCommand("vscode.diff", left, right, `${path.basename(e.path)} (${label})`);
  }

  private async showRawDiff(e: Edit): Promise<void> {
    const content = e.display.kind === "diff" ? e.display.diff ?? "" : e.display.content ?? "";
    const doc = await vscode.workspace.openTextDocument({ content, language: e.display.kind === "diff" ? "diff" : undefined });
    await vscode.window.showTextDocument(doc, { preview: true });
  }

  async viewTurnDiff(): Promise<void> {
    const live = this.live();
    const turn = this.lastEditTurn;
    const files = [...new Set(live.filter((e) => e.turn === turn).map((e) => e.path))];
    if (!files.length) {
      void vscode.window.showInformationMessage("FreeCode: no file changes in the last turn.");
      return;
    }
    let file = files[0];
    if (files.length > 1) {
      const pick = await vscode.window.showQuickPick(files, { placeHolder: "Which file's changes?" });
      if (!pick) {
        return;
      }
      file = pick;
    }
    // the turn's changes: the file before the turn's first edit vs now
    const turnEdits = live.filter((x) => x.path === file && x.turn === turn);
    const fromTurn = live.indexOf(turnEdits[0]);
    const before = textBeforeTurn(live.slice(fromTurn), file, this.read(file));
    if (before === "failed") {
      return this.showRawDiff(turnEdits[turnEdits.length - 1]);
    }
    const left = this.before.uri(file, before ?? "");
    const right = fs.existsSync(this.abs(file)) ? vscode.Uri.file(this.abs(file)) : this.before.uri(file, "");
    await vscode.commands.executeCommand("vscode.diff", left, right, `${path.basename(file)} (last FreeCode turn)`);
  }

  private async openFile(file: string): Promise<void> {
    const p = this.abs(file);
    if (fs.existsSync(p)) {
      await vscode.window.showTextDocument(vscode.Uri.file(p), { preview: true });
    }
  }
}
