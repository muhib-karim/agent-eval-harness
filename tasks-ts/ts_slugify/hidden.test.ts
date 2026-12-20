import test from "node:test";
import assert from "node:assert/strict";
import { slugify } from "../src/slugify.ts";

test("lowercases and joins words", () => {
  assert.equal(slugify("Hello World"), "hello-world");
});

test("trims and collapses runs of separators", () => {
  assert.equal(slugify("  Hello,   World!!  "), "hello-world");
});

test("keeps digits separated by hyphens", () => {
  assert.equal(slugify("Version 2.0"), "version-2-0");
});

test("treats underscores and slashes as separators", () => {
  assert.equal(slugify("foo_bar/baz"), "foo-bar-baz");
});

test("empty and separator-only inputs give an empty string", () => {
  assert.equal(slugify(""), "");
  assert.equal(slugify("   ---  "), "");
});

test("strips leading and trailing punctuation", () => {
  assert.equal(slugify("---Hello---"), "hello");
});

test("non-ASCII letters are separators", () => {
  assert.equal(slugify("café au lait"), "caf-au-lait");
});

test("lowercases camel case", () => {
  assert.equal(slugify("CamelCase"), "camelcase");
});

test("tabs and newlines are separators", () => {
  assert.equal(slugify("a\tb\nc"), "a-b-c");
});

test("long mixed runs collapse to one hyphen", () => {
  assert.equal(slugify("a___---...b"), "a-b");
});
