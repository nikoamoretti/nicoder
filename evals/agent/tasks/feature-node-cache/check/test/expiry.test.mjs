import assert from "node:assert/strict";
import { test } from "node:test";

import { createCache } from "../cache.mjs";

function clock() {
  let time = 1000;
  const now = () => time;
  now.advance = (ms) => {
    time += ms;
  };
  return now;
}

test("an entry is gone after ttlMs", () => {
  const now = clock();
  const cache = createCache({ ttlMs: 100, now });
  cache.set("a", 1);
  now.advance(99);
  assert.equal(cache.get("a"), 1);
  assert.equal(cache.has("a"), true);
  assert.equal(cache.size, 1);
  now.advance(2);
  assert.equal(cache.get("a"), undefined);
  assert.equal(cache.has("a"), false);
  assert.equal(cache.size, 0);
});

test("size leaves out expired entries that were never read", () => {
  const now = clock();
  const cache = createCache({ ttlMs: 100, now });
  cache.set("old", 1);
  now.advance(60);
  cache.set("new", 2);
  now.advance(60);
  assert.equal(cache.size, 1);
  assert.equal(cache.get("new"), 2);
});

test("one entry can have its own lifetime", () => {
  const now = clock();
  const cache = createCache({ ttlMs: 100, now });
  cache.set("short", 1, { ttlMs: 10 });
  cache.set("long", 2, { ttlMs: 500 });
  cache.set("normal", 3);
  now.advance(50);
  assert.equal(cache.get("short"), undefined);
  now.advance(100);
  assert.equal(cache.get("normal"), undefined);
  assert.equal(cache.get("long"), 2);
});

test("an entry lifetime works without a cache lifetime", () => {
  const now = clock();
  const cache = createCache({ now });
  cache.set("a", 1, { ttlMs: 10 });
  cache.set("b", 2);
  now.advance(1000);
  assert.equal(cache.has("a"), false);
  assert.equal(cache.get("b"), 2);
});

test("setting again starts the lifetime again", () => {
  const now = clock();
  const cache = createCache({ ttlMs: 100, now });
  cache.set("a", 1);
  now.advance(80);
  cache.set("a", 2);
  now.advance(80);
  assert.equal(cache.get("a"), 2);
});

test("without ttlMs nothing expires", () => {
  const cache = createCache();
  cache.set("a", 1);
  assert.equal(cache.get("a"), 1);
  assert.equal(createCache({}).size, 0);
});
