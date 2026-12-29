// The `freecode serve --stdio` client: JSON lines over the child's stdin/stdout (protocol: src/freecode/server.py).
// No `vscode` import here, so the protocol tests can run under plain Node.
import { ChildProcess, spawn } from "child_process";
import { EventEmitter } from "events";

export type PermissionAnswer = "yes" | "no" | "always";

export interface Display {
  kind: "diff" | "new" | "todos" | string;
  path?: string;
  diff?: string;
  content?: string;
  todos?: { content?: string; status?: string }[];
}

export interface TurnSummary {
  seconds: number;
  files_changed: string[];
  model: string | null;
  requests: number;
  prompt_tokens: number;
  completion_tokens: number;
}

/** One event from the server; `type` says which of the optional fields are set. */
export interface ServerEvent {
  type: string;
  [field: string]: any;
}

export interface ClientOptions {
  command: string; // `freecode`, a full path to it, or (tests) `node`
  args?: string[]; // before `serve --stdio` (tests: the fake server script)
  extraArgs?: string[]; // after `serve --stdio`
  cwd: string;
  env?: NodeJS.ProcessEnv;
  serveArgs?: boolean; // add `serve --stdio` (default true)
}

/** Splits a byte stream into lines; keeps the unfinished tail for the next chunk. */
export class LineSplitter {
  private tail = "";

  push(chunk: string): string[] {
    const parts = (this.tail + chunk).split("\n");
    this.tail = parts.pop() ?? "";
    return parts.map((l) => l.replace(/\r$/, "")).filter((l) => l.trim() !== "");
  }

  flush(): string[] {
    const rest = this.tail.trim();
    this.tail = "";
    return rest ? [rest] : [];
  }
}

export function parseEvent(line: string): ServerEvent | undefined {
  try {
    const ev = JSON.parse(line);
    if (ev && typeof ev === "object" && !Array.isArray(ev) && typeof ev.type === "string") {
      return ev as ServerEvent;
    }
  } catch {
    // not JSON: reported as a bad line
  }
  return undefined;
}

/** Quotes one argument for cmd.exe (Windows needs a shell to run `freecode.cmd`). */
export function quoteWindowsArg(arg: string): string {
  if (arg !== "" && !/[\s"&|<>^()%!]/.test(arg)) {
    return arg;
  }
  return '"' + arg.replace(/"/g, '""') + '"';
}

/** How to spawn the server: Windows `.cmd`/`.bat` launchers (and bare names) go through cmd.exe. */
export function spawnPlan(opts: ClientOptions, platform: string = process.platform):
    { command: string; args: string[]; shell: boolean } {
  const args = [...(opts.args ?? []), ...(opts.serveArgs === false ? [] : ["serve", "--stdio"]),
                ...(opts.extraArgs ?? [])];
  const useShell = platform === "win32" && !/\.exe$/i.test(opts.command);
  if (!useShell) {
    return { command: opts.command, args, shell: false };
  }
  return { command: [opts.command, ...args].map(quoteWindowsArg).join(" "), args: [], shell: true };
}

/**
 * Events: "event" (ServerEvent), "badLine" (string), "stderr" (string), "exit" (code, signal),
 * "spawnError" (Error).
 */
export class FreeCodeClient extends EventEmitter {
  private proc: ChildProcess | undefined;
  private seq = 0;
  ready: ServerEvent | undefined;

  constructor(private readonly opts: ClientOptions) {
    super();
  }

  get running(): boolean {
    return this.proc !== undefined && this.proc.exitCode === null && this.proc.signalCode === null;
  }

  start(): void {
    if (this.running) {
      return;
    }
    this.ready = undefined;
    const plan = spawnPlan(this.opts);
    const env = { ...process.env, ...(this.opts.env ?? {}), PYTHONUTF8: "1", PYTHONUNBUFFERED: "1" };
    const proc = spawn(plan.command, plan.args, { cwd: this.opts.cwd, env, shell: plan.shell, windowsHide: true });
    this.proc = proc;
    const out = new LineSplitter();
    proc.stdout?.setEncoding("utf8");
    proc.stdout?.on("data", (chunk: string) => out.push(chunk).forEach((l) => this.onLine(l)));
    proc.stdout?.on("end", () => out.flush().forEach((l) => this.onLine(l)));
    const err = new LineSplitter();
    proc.stderr?.setEncoding("utf8");
    proc.stderr?.on("data", (chunk: string) => err.push(chunk).forEach((l) => this.emit("stderr", l)));
    proc.stdin?.on("error", () => undefined); // the server exited; "exit" reports it
    proc.on("error", (e) => {
      if (this.proc === proc) {
        this.proc = undefined;
      }
      this.emit("spawnError", e);
    });
    proc.on("exit", (code, signal) => {
      if (this.proc === proc) {
        this.proc = undefined;
      }
      this.emit("exit", code, signal);
    });
  }

  private onLine(line: string): void {
    const ev = parseEvent(line);
    if (!ev) {
      this.emit("badLine", line);
      return;
    }
    if (ev.type === "ready") {
      this.ready = ev;
    }
    this.emit("event", ev);
  }

  send(msg: Record<string, unknown>): boolean {
    const stdin = this.proc?.stdin;
    if (!this.running || !stdin || stdin.destroyed) {
      return false;
    }
    stdin.write(JSON.stringify(msg) + "\n");
    return true;
  }

  nextId(prefix: string): string {
    this.seq += 1;
    return `${prefix}${this.seq}`;
  }

  prompt(text: string, id: string = this.nextId("t")): string | undefined {
    return this.send({ type: "prompt", text, id }) ? id : undefined;
  }

  command(text: string, id: string = this.nextId("c")): string | undefined {
    return this.send({ type: "command", text, id }) ? id : undefined;
  }

  permission(id: string, answer: PermissionAnswer, feedback?: string): boolean {
    return this.send(feedback ? { type: "permission", id, answer, feedback } : { type: "permission", id, answer });
  }

  cancel(): boolean {
    return this.send({ type: "cancel" });
  }

  /** Closes stdin (the server saves the conversation and exits); kills it if it is still there after `graceMs`. */
  stop(graceMs = 5000): Promise<void> {
    const proc = this.proc;
    if (!proc || !this.running) {
      return Promise.resolve();
    }
    return new Promise((resolve) => {
      const timer = setTimeout(() => {
        proc.kill();
        resolve();
      }, graceMs);
      proc.once("exit", () => {
        clearTimeout(timer);
        resolve();
      });
      proc.stdin?.end();
    });
  }

  /** Resolves with the first event matching `pred` (tests and one-shot waits). */
  waitFor(pred: (ev: ServerEvent) => boolean, timeoutMs = 10000): Promise<ServerEvent> {
    return new Promise((resolve, reject) => {
      const onEvent = (ev: ServerEvent) => {
        if (pred(ev)) {
          done();
          resolve(ev);
        }
      };
      const onExit = (code: number | null) => {
        done();
        reject(new Error(`server exited (code ${code}) before the event arrived`));
      };
      const timer = setTimeout(() => {
        done();
        reject(new Error("timed out waiting for an event"));
      }, timeoutMs);
      const done = () => {
        clearTimeout(timer);
        this.off("event", onEvent);
        this.off("exit", onExit);
      };
      this.on("event", onEvent);
      this.on("exit", onExit);
    });
  }
}
