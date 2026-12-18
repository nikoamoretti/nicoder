import assert from "node:assert/strict";
import { test } from "node:test";

import { createCache } from "../cache.mjs";

test("stores and reads values", () => {
  const cache = createCache();
  cache.set("a", 1);
  assert.equal(cache.get("a"), 1);
  assert.equal(cache.has("a"), true);
  assert.equal(cache.has("b"), false);
  assert.equal(cache.size, 1);
});
