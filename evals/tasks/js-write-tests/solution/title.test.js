const test = require("node:test");
const assert = require("node:assert");
const { titleCase } = require("./title.js");

test("capitalises each word", () => {
  assert.strictEqual(titleCase("hello world"), "Hello World");
});

test("lower-cases the rest", () => {
  assert.strictEqual(titleCase("hELLO wORLD"), "Hello World");
});

test("extra spaces", () => {
  assert.strictEqual(titleCase("  a   b  "), "A B");
});

test("empty string", () => {
  assert.strictEqual(titleCase(""), "");
});
