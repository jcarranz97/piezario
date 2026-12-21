import fs from "node:fs";
import path from "node:path";

import { afterEach, describe, expect, it } from "vitest";

import { getModels } from "@/lib/catalog";

/**
 * The desktop walker against the shared invariant corpus in
 * `fixtures/invariant`. The hosted importer and the thumbnail script run the
 * same corpus, so the three implementations of the folder-is-a-model rule
 * cannot drift apart.
 */
const CORPUS = path.resolve(__dirname, "../../fixtures/invariant");
const original = process.env.CATALOG_CONFIG;

afterEach(() => {
  process.env.CATALOG_CONFIG = original;
});

describe("invariant corpus", () => {
  it("produces exactly the expected projects and files", async () => {
    process.env.CATALOG_CONFIG = path.join(CORPUS, "catalog.yaml");
    const expected = JSON.parse(
      fs.readFileSync(path.join(CORPUS, "expected.json"), "utf8"),
    ).projects;

    const actual = (await getModels())
      .map((model) => ({
        path: model.slug,
        files: model.files.map((file) => file.name).sort(),
      }))
      .sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));

    expect(actual).toEqual(expected);
  });
});
