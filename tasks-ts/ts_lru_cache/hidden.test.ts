import test from "node:test";
import assert from "node:assert/strict";
import { LRUCache } from "../src/lru.ts";

test("set and get return stored values", () => {
  const cache = new LRUCache<string, number>(2);
  cache.set("a", 1);
  cache.set("b", 2);
  assert.equal(cache.get("a"), 1);
  assert.equal(cache.get("b"), 2);
  assert.equal(cache.get("missing"), undefined);
  assert.equal(cache.size, 2);
});

test("get marks a key as most recently used", () => {
  const cache = new LRUCache<string, number>(2);
  cache.set("a", 1);
  cache.set("b", 2);
  assert.equal(cache.get("a"), 1);
  cache.set("c", 3);
  assert.equal(cache.has("a"), true);
  assert.equal(cache.has("b"), false);
  assert.deepEqual(cache.keys(), ["a", "c"]);
});

test("set evicts the least recently used key on overflow", () => {
  const cache = new LRUCache<string, number>(2);
  cache.set("a", 1);
  cache.set("b", 2);
  cache.set("c", 3);
  assert.deepEqual(cache.keys(), ["b", "c"]);
  assert.equal(cache.get("a"), undefined);
});

test("updating an existing key does not evict", () => {
  const cache = new LRUCache<string, number>(2);
  cache.set("a", 1);
  cache.set("b", 2);
  cache.set("a", 10);
  assert.equal(cache.size, 2);
  assert.equal(cache.get("a"), 10);
  assert.deepEqual(cache.keys(), ["b", "a"]);
  cache.set("c", 3);
  assert.deepEqual(cache.keys(), ["a", "c"]);
});

test("keys are ordered from least to most recently used", () => {
  const cache = new LRUCache<string, number>(3);
  cache.set("a", 1);
  cache.set("b", 2);
  cache.set("c", 3);
  cache.get("b");
  assert.deepEqual(cache.keys(), ["a", "c", "b"]);
});

test("has does not change recency", () => {
  const cache = new LRUCache<string, number>(2);
  cache.set("a", 1);
  cache.set("b", 2);
  assert.equal(cache.has("a"), true);
  cache.set("c", 3);
  assert.equal(cache.has("a"), false);
  assert.equal(cache.has("b"), true);
});

test("missing get does not change recency", () => {
  const cache = new LRUCache<string, number>(2);
  cache.set("a", 1);
  cache.set("b", 2);
  assert.equal(cache.get("zzz"), undefined);
  cache.set("c", 3);
  assert.deepEqual(cache.keys(), ["b", "c"]);
});

test("delete removes a key and reports whether it existed", () => {
  const cache = new LRUCache<string, number>(2);
  cache.set("a", 1);
  cache.set("b", 2);
  assert.equal(cache.delete("a"), true);
  assert.equal(cache.delete("a"), false);
  assert.equal(cache.size, 1);
  cache.set("c", 3);
  assert.deepEqual(cache.keys(), ["b", "c"]);
});

test("clear empties the cache", () => {
  const cache = new LRUCache<string, number>(2);
  cache.set("a", 1);
  cache.clear();
  assert.equal(cache.size, 0);
  assert.deepEqual(cache.keys(), []);
});

test("capacity one keeps only the newest key", () => {
  const cache = new LRUCache<string, number>(1);
  cache.set("a", 1);
  cache.set("b", 2);
  assert.deepEqual(cache.keys(), ["b"]);
  cache.set("b", 20);
  assert.equal(cache.get("b"), 20);
});

test("stores undefined values distinguished by has", () => {
  const cache = new LRUCache<string, undefined>(2);
  cache.set("u", undefined);
  assert.equal(cache.has("u"), true);
  assert.equal(cache.get("u"), undefined);
  assert.equal(cache.size, 1);
});

test("rejects non-positive and non-integer capacities", () => {
  assert.throws(() => new LRUCache<string, number>(0), RangeError);
  assert.throws(() => new LRUCache<string, number>(-1), RangeError);
  assert.throws(() => new LRUCache<string, number>(1.5), RangeError);
  assert.throws(() => new LRUCache<string, number>(Number.NaN), RangeError);
});

test("uses key identity for object keys", () => {
  const cache = new LRUCache<object, string>(2);
  const first = { id: 1 };
  const second = { id: 1 };
  cache.set(first, "first");
  cache.set(second, "second");
  assert.equal(cache.get(first), "first");
  assert.equal(cache.size, 2);
});
