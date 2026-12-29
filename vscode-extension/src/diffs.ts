// Rebuilds a file's "before" text from its current text and the unified diffs FreeCode reported
// (`tool_end.display`), so "View diff" can open VS Code's diff editor. No `vscode` import (tested under Node).
import { Display } from "./protocol";

interface Hunk {
  newStart: number; // 0-based index of the hunk's first line in the new text
  lines: string[]; // with their " ", "-", "+" prefix
}

function parseHunks(diff: string): Hunk[] | undefined {
  const hunks: Hunk[] = [];
  let cur: Hunk | undefined;
  for (const line of diff.split("\n")) {
    const m = /^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@/.exec(line);
    if (m) {
      const start = Number(m[1]);
      const count = m[2] === undefined ? 1 : Number(m[2]);
      cur = { newStart: count === 0 ? start : start - 1, lines: [] };
      hunks.push(cur);
    } else if (cur && (line.startsWith(" ") || line.startsWith("-") || line.startsWith("+"))) {
      cur.lines.push(line);
    } else if (cur && line === "") {
      cur.lines.push(" "); // an empty context line whose space was trimmed
    } else if (!cur && (line.startsWith("---") || line.startsWith("+++"))) {
      continue;
    } else if (line.startsWith("\\")) {
      continue; // "\ No newline at end of file"
    } else if (cur) {
      return undefined;
    }
  }
  return hunks;
}

/** Undoes one unified diff on `after`; undefined when the text does not match the diff any more. */
export function reverseDiff(after: string, diff: string): string | undefined {
  const hunks = parseHunks(diff);
  if (!hunks) {
    return undefined;
  }
  const lines = after.split("\n");
  const out: string[] = [];
  let i = 0;
  for (const h of hunks) {
    if (h.newStart < i || h.newStart > lines.length) {
      return undefined;
    }
    out.push(...lines.slice(i, h.newStart));
    i = h.newStart;
    for (const l of h.lines) {
      const tag = l[0];
      const text = l.slice(1);
      if (tag === "-") {
        out.push(text);
        continue;
      }
      if (i >= lines.length || lines[i] !== text) {
        return undefined; // context or added line not where the diff says
      }
      if (tag === " ") {
        out.push(text);
      }
      i += 1;
    }
  }
  out.push(...lines.slice(i));
  return out.join("\n");
}

/** One reported edit of a file during a turn. */
export interface Edit {
  path: string; // as reported (relative to the workspace, or absolute)
  display: Display;
}

/**
 * The text of `edits[index].path` before and after edit `index`, rebuilt backwards from `current`
 * (the file now; undefined if it is gone). `before` is undefined for a new file.
 */
export function textsAround(edits: Edit[], index: number, current: string | undefined):
    { before: string | undefined; after: string } | undefined {
  const target = edits[index];
  let text = current ?? "";
  for (let k = edits.length - 1; k >= index; k--) {
    const e = edits[k];
    if (e.path !== target.path) {
      continue;
    }
    if (k === index) {
      const after = text;
      if (e.display.kind === "new") {
        return { before: undefined, after };
      }
      const before = reverseDiff(after, e.display.diff ?? "");
      return before === undefined ? undefined : { before, after };
    }
    if (e.display.kind === "new") {
      text = e.display.content ?? "";
      continue; // written whole later on: its reported content is what it was right after that edit
    }
    const prev = reverseDiff(text, e.display.diff ?? "");
    if (prev === undefined) {
      return undefined;
    }
    text = prev;
  }
  return undefined;
}

/** The file's text before its first edit in the turn (undefined: it did not exist), or "failed". */
export function textBeforeTurn(edits: Edit[], path: string, current: string | undefined): string | undefined | "failed" {
  const first = edits.findIndex((e) => e.path === path);
  if (first < 0) {
    return current;
  }
  const r = textsAround(edits, first, current);
  if (!r) {
    return "failed";
  }
  return r.before;
}
