// Protocol test: the client against a fake `freecode serve --stdio` (test/fake-server.js). Run: npm test
import * as assert from "node:assert/strict";
import * as path from "node:path";
import { test } from "node:test";
import { FreeCodeClient, LineSplitter, parseEvent, quoteWindowsArg, ServerEvent, spawnPlan } from "../protocol";

const FAKE = path.join(__dirname, "..", "..", "test", "fake-server.js");

function fake(): { client: FreeCodeClient; events: ServerEvent[]; bad: string[]; stderr: string[] } {
  const client = new FreeCodeClient({ command: process.execPath, args: [FAKE], serveArgs: false, cwd: __dirname });
  const events: ServerEvent[] = [];
  const bad: string[] = [];
  const stderr: string[] = [];
  client.on("event", (ev: ServerEvent) => events.push(ev));
  client.on("badLine", (l: string) => bad.push(l));
  client.on("stderr", (l: string) => stderr.push(l));
  return { client, events, bad, stderr };
}

test("line splitter joins chunks and drops blank lines", () => {
  const s = new LineSplitter();
  assert.deepEqual(s.push('{"type":"re'), []);
  assert.deepEqual(s.push('ady"}\r\n\n{"type":"x"}\n{"ty'), ['{"type":"ready"}', '{"type":"x"}']);
  assert.deepEqual(s.flush(), ['{"ty']);
});

test("parseEvent accepts only objects with a type", () => {
  assert.equal(parseEvent('{"type":"ready"}')?.type, "ready");
  assert.equal(parseEvent("[1]"), undefined);
  assert.equal(parseEvent('{"text":"x"}'), undefined);
  assert.equal(parseEvent("not json"), undefined);
});

test("spawn plan: serve --stdio args, cmd.exe for .cmd launchers on Windows", () => {
  assert.deepEqual(spawnPlan({ command: "freecode", cwd: "." }, "linux"),
                   { command: "freecode", args: ["serve", "--stdio"], shell: false });
  assert.deepEqual(spawnPlan({ command: "freecode", extraArgs: ["--mode", "plan"], cwd: "." }, "darwin").args,
                   ["serve", "--stdio", "--mode", "plan"]);
  const win = spawnPlan({ command: "C:\\Program Files\\fc\\freecode.cmd", extraArgs: ["--model", "a b"], cwd: "." },
                        "win32");
  assert.equal(win.shell, true);
  assert.equal(win.command, '"C:\\Program Files\\fc\\freecode.cmd" serve --stdio --model "a b"');
  assert.equal(spawnPlan({ command: "C:\\py\\freecode.exe", cwd: "." }, "win32").shell, false);
  assert.equal(quoteWindowsArg('say "hi"'), '"say ""hi"""');
  assert.equal(quoteWindowsArg(""), '""');
});

test("ready, streaming, permission round trip with a diff, turn_end", async () => {
  const { client, events, bad, stderr } = fake();
  client.start();
  const ready = await client.waitFor((e) => e.type === "ready");
  assert.equal(ready.model, "mock:fake");
  assert.equal(client.ready?.type, "ready");
  const id = client.prompt("edit");
  assert.ok(id);
  const req = await client.waitFor((e) => e.type === "permission_request");
  assert.equal(req.preview.kind, "diff");
  const text = events.filter((e) => e.type === "text_delta").map((e) => e.text).join("");
  assert.equal(text, "Editing hello.py");
  assert.ok(events.some((e) => e.type === "task" && e.label === "Coding"));
  assert.ok(client.permission(req.id, "yes"));
  const end = await client.waitFor((e) => e.type === "turn_end");
  assert.equal(end.id, id);
  assert.deepEqual(end.summary.files_changed, ["hello.py"]);
  const toolEnd = events.find((e) => e.type === "tool_end");
  assert.equal(toolEnd?.display.kind, "diff");
  assert.deepEqual(bad, ["not json"]);
  await client.stop();
  assert.equal(client.running, false);
  assert.ok(stderr.includes("fake server started"));
});

test("denied permission carries the feedback", async () => {
  const { client } = fake();
  client.start();
  await client.waitFor((e) => e.type === "ready");
  client.prompt("edit");
  const req = await client.waitFor((e) => e.type === "permission_request");
  client.permission(req.id, "no", "use a list instead");
  const toolEnd = await client.waitFor((e) => e.type === "tool_end");
  assert.equal(toolEnd.error, true);
  assert.match(toolEnd.summary, /use a list instead/);
  await client.waitFor((e) => e.type === "turn_end");
  await client.stop();
});

test("cancel ends a running turn; commands echo their id", async () => {
  const { client } = fake();
  client.start();
  await client.waitFor((e) => e.type === "ready");
  const id = client.prompt("slow");
  await client.waitFor((e) => e.type === "text_delta");
  client.cancel();
  const end = await client.waitFor((e) => e.type === "turn_end");
  assert.equal(end.id, id);
  const cid = client.command("/model kimi");
  const done = await client.waitFor((e) => e.type === "command_end");
  assert.equal(done.id, cid);
  assert.equal(done.command, "/model");
  await client.stop();
});

test("/exit stops the server; sending afterwards fails cleanly", async () => {
  const { client } = fake();
  const exited = new Promise<number | null>((resolve) => client.once("exit", (code: number | null) => resolve(code)));
  client.start();
  await client.waitFor((e) => e.type === "ready");
  client.command("/exit");
  assert.equal(await exited, 0);
  assert.equal(client.running, false);
  assert.equal(client.prompt("hello"), undefined);
});

test("a missing command reports a spawn error (Windows: cmd.exe exits non-zero)", async () => {
  const client = new FreeCodeClient({ command: path.join(__dirname, "no-such-freecode"), cwd: __dirname });
  const failed = new Promise<string>((resolve) => {
    client.once("spawnError", (e: Error) => resolve(e.message));
    client.once("exit", (code: number | null) => resolve(`exit ${code}`));
  });
  client.start();
  const why = await failed;
  if (process.platform === "win32") {
    assert.match(why, /^exit [1-9]/);
  } else {
    assert.match(why, /ENOENT/);
  }
  assert.equal(client.running, false);
  assert.equal(client.ready, undefined);
});
