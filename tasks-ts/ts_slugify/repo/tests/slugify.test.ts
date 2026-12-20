import test from "node:test";
import assert from "node:assert/strict";
import { slugify } from "../src/slugify.ts";

test("lowercases words and joins them with hyphens", () => {
  assert.equal(slugify("Hello World"), "hello-world");
});
