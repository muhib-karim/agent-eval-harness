import test from "node:test";
import assert from "node:assert/strict";
import { parseQuery } from "../src/query.ts";

test("empty query and bare question mark give an empty object", () => {
  assert.deepEqual({ ...parseQuery("") }, {});
  assert.deepEqual({ ...parseQuery("?") }, {});
});

test("parses simple pairs", () => {
  assert.deepEqual({ ...parseQuery("a=1&b=two") }, { a: "1", b: "two" });
});

test("ignores one leading question mark", () => {
  assert.deepEqual({ ...parseQuery("?x=1") }, { x: "1" });
});

test("decodes plus and percent-encoded spaces", () => {
  assert.deepEqual({ ...parseQuery("q=hello+world&r=a%20b") }, {
    q: "hello world",
    r: "a b",
  });
});

test("decodes UTF-8 percent escapes", () => {
  assert.deepEqual({ ...parseQuery("name=J%C3%B6rg") }, { name: "Jörg" });
});

test("keeps malformed percent escapes literally", () => {
  assert.deepEqual({ ...parseQuery("a=%zz&b=%2&c=100%") }, {
    a: "%zz",
    b: "%2",
    c: "100%",
  });
});

test("repeated keys become arrays in input order", () => {
  assert.deepEqual({ ...parseQuery("?a=1&b=hello+world&a=2&a=3") }, {
    a: ["1", "2", "3"],
    b: "hello world",
  });
});

test("a pair without equals has an empty string value", () => {
  assert.deepEqual({ ...parseQuery("flag&a=1") }, { flag: "", a: "1" });
});

test("empty segments are ignored", () => {
  assert.deepEqual({ ...parseQuery("&&a=1&&b=2&") }, { a: "1", b: "2" });
});

test("keys are decoded too", () => {
  assert.deepEqual({ ...parseQuery("a%20b=1&c+d=2") }, { "a b": "1", "c d": "2" });
});

test("splits on the first equals only", () => {
  assert.deepEqual({ ...parseQuery("expr=a=b=c") }, { expr: "a=b=c" });
});

test("result has no prototype and __proto__ is an ordinary key", () => {
  const result = parseQuery("__proto__=x&constructor=y");
  assert.equal(Object.getPrototypeOf(result), null);
  assert.equal(result["__proto__"], "x");
  assert.equal(result["constructor"], "y");
});
