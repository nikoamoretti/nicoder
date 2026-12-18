import assert from "node:assert/strict";
import { test } from "node:test";

import { slugify } from "../slugify.mjs";

test("plain words", () => {
  assert.equal(slugify("Hello World"), "hello-world");
});

test("accents become plain letters", () => {
  assert.equal(slugify("Crème brûlée à Orléans"), "creme-brulee-a-orleans");
});

test("punctuation separates words", () => {
  assert.equal(slugify("Rock&Roll: a history"), "rock-roll-a-history");
});

test("no repeated dashes", () => {
  assert.equal(slugify("one - two  --  three"), "one-two-three");
});

test("no dash at either end", () => {
  assert.equal(slugify("  ¿Qué pasa?  "), "que-pasa");
});

test("numbers stay", () => {
  assert.equal(slugify("Top 10 of 2026"), "top-10-of-2026");
});
