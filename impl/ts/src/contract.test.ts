// Contract unit tests for the TS implementation. Run: node --test (with strip-types).

import assert from "node:assert/strict";
import { test } from "node:test";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { resolveInJail } from "./sandbox/jail.js";
import { snapshotWorkdir, restoreInto } from "./sandbox/snapshot.js";
import { parseAction } from "./agent/tools.js";
import { scriptedActions } from "./agent/engine.js";
import { PathEscape } from "./types.js";

test("jail: allows a simple relative path", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "jail-"));
  const p = resolveInJail(root, "src/a.txt");
  assert.ok(p.startsWith(root));
});

test("jail: rejects parent escape", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "jail-"));
  assert.throws(() => resolveInJail(root, "../../etc/passwd"), PathEscape);
});

test("jail: rejects absolute and drive paths", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "jail-"));
  assert.throws(() => resolveInJail(root, "C:/Windows/win.ini"), PathEscape);
  assert.throws(() => resolveInJail(root, "/etc/hosts"), PathEscape);
});

test("snapshot: zip round-trip restores files", async () => {
  const src = fs.mkdtempSync(path.join(os.tmpdir(), "snap-src-"));
  fs.mkdirSync(path.join(src, "deep", "nested"), { recursive: true });
  fs.writeFileSync(path.join(src, "a.txt"), "alpha");
  fs.writeFileSync(path.join(src, "deep", "nested", "b.txt"), "beta");

  const zip = path.join(os.tmpdir(), `snap-${Date.now()}.zip`);
  await snapshotWorkdir(src, zip);
  assert.ok(fs.existsSync(zip));

  const dst = fs.mkdtempSync(path.join(os.tmpdir(), "snap-dst-"));
  await restoreInto(dst, zip);
  assert.equal(fs.readFileSync(path.join(dst, "a.txt"), "utf-8"), "alpha");
  assert.equal(fs.readFileSync(path.join(dst, "deep", "nested", "b.txt"), "utf-8"), "beta");
});

test("parseAction: fenced json block", () => {
  const call = parseAction('Here:\n```json\n{"thought":"x","tool":"list_files","args":{"path":"src"}}\n```');
  assert.ok(call);
  assert.equal(call!.tool, "list_files");
  assert.equal(call!.args.path, "src");
});

test("parseAction: bare json with nested args", () => {
  const call = parseAction('{"thought":"x","tool":"list_files","args":{"path":"src"}}');
  assert.ok(call);
  assert.equal(call!.tool, "list_files");
  assert.equal(call!.args.path, "src");
});

test("parseAction: returns null when no action", () => {
  assert.equal(parseAction("no json here"), null);
});

test("scriptedActions: starts with scaffold, contains render, ends with finish", () => {
  const actions = scriptedActions("make a video");
  assert.equal(actions[0].tool, "run_command");
  assert.ok(actions.some((a) => a.tool === "run_command" && String(a.args.command).includes("remotion render")));
  assert.equal(actions.at(-1)!.tool, "finish");
});
