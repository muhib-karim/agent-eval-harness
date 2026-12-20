import test from "node:test";
import assert from "node:assert/strict";
import { LRUCache } from "../src/lru.ts";

test("stores and returns a value", () => {
  const cache = new LRUCache<string, number>(2);
  cache.set("a", 1);
  assert.equal(cache.get("a"), 1);
  assert.equal(cache.size, 1);
});
