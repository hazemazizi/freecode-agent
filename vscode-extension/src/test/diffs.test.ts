// "View diff" support: rebuilding a file's text before FreeCode's edits from the reported unified diffs.
import * as assert from "node:assert/strict";
import { test } from "node:test";
import { Edit, reverseDiff, textBeforeTurn, textsAround } from "../diffs";

// the same format as src/freecode/tools/files.py make_diff (difflib, lineterm="", 3 lines of context)
const ORIGINAL = ["def add(a, b):", "    return a + b", "", "", "def sub(a, b):", "    return a - b", "",
                  "print(add(1, 2))", ""].join("\n");
const AFTER1 = ORIGINAL.replace("return a + b", "return a + b  # sum");
const DIFF1 = ["--- a/m.py", "+++ b/m.py", "@@ -1,5 +1,5 @@", " def add(a, b):", "-    return a + b",
               "+    return a + b  # sum", " ", " ", " def sub(a, b):"].join("\n");
const AFTER2 = AFTER1.replace("print(add(1, 2))", "print(add(1, 2))\nprint(sub(3, 1))");
const DIFF2 = ["--- a/m.py", "+++ b/m.py", "@@ -6,4 +6,5 @@", "     return a - b", " ", " print(add(1, 2))",
               "+print(sub(3, 1))", " "].join("\n");

test("reverseDiff undoes one edit and refuses text that does not match", () => {
  assert.equal(reverseDiff(AFTER1, DIFF1), ORIGINAL);
  assert.equal(reverseDiff(AFTER2, DIFF2), AFTER1);
  assert.equal(reverseDiff("something else", DIFF1), undefined);
  // as difflib writes them: a line added at the top, a file emptied, a pure insertion with n=0 context
  assert.equal(reverseDiff("new\nold", "--- \n+++ \n@@ -1 +1,2 @@\n+new\n old"), "old");
  assert.equal(reverseDiff("", "--- \n+++ \n@@ -1,2 +1 @@\n-x\n-y\n+"), "x\ny");
  assert.equal(reverseDiff("a\nb\nc", "@@ -1,0 +2 @@\n+b"), "a\nc");
});

test("textsAround walks back through later edits of the same file", () => {
  const edits: Edit[] = [
    { path: "m.py", display: { kind: "diff", path: "m.py", diff: DIFF1 } },
    { path: "other.py", display: { kind: "new", path: "other.py", content: "x = 1\n" } },
    { path: "m.py", display: { kind: "diff", path: "m.py", diff: DIFF2 } },
  ];
  assert.deepEqual(textsAround(edits, 0, AFTER2), { before: ORIGINAL, after: AFTER1 });
  assert.deepEqual(textsAround(edits, 2, AFTER2), { before: AFTER1, after: AFTER2 });
  assert.deepEqual(textsAround(edits, 1, "x = 1\n"), { before: undefined, after: "x = 1\n" });
  assert.equal(textsAround(edits, 0, "changed by hand"), undefined);
  assert.equal(textBeforeTurn(edits, "m.py", AFTER2), ORIGINAL);
  assert.equal(textBeforeTurn(edits, "other.py", "x = 1\n"), undefined);
  assert.equal(textBeforeTurn(edits, "m.py", "changed by hand"), "failed");
  assert.equal(textBeforeTurn(edits, "untouched.py", "same"), "same");
});
