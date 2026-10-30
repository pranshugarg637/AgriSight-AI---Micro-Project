import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import request from "supertest";
import { createApp } from "../src/app.js";
import { config } from "../src/config/index.js";
import { makeDb, makeUser, login } from "./helpers.js";

let db, app, tmp, original;
const JPEG = Buffer.from([0xff, 0xd8, 0xff, 0xe0, 0, 16, 0x4a, 0x46, 0x49, 0x46, 0, 1, 1, 0, 0, 1, 0, 1, 0, 0, 0xff, 0xd9]);

before(async () => {
  tmp = await fs.mkdtemp(path.join(os.tmpdir(), "field-"));
  original = config.research.fieldTestDir;
  config.research.fieldTestDir = tmp;
  db = await makeDb();
  app = createApp({ db });
});
after(async () => {
  config.research.fieldTestDir = original;
  await fs.rm(tmp, { recursive: true, force: true });
  await db.destroy();
});

test("field photos: researcher only, validated, saved with a manifest row, duplicates refused", async () => {
  await makeUser(db, { email: "fp-user@example.com" });
  await makeUser(db, { email: "fp-res@example.com", role: "researcher" });
  const user = await login(app, "fp-user@example.com");
  const res = await login(app, "fp-res@example.com");
  const send = (token, fields) => {
    let r = request(app).post("/api/research/field-photos").set("Authorization", `Bearer ${token}`);
    for (const [k, v] of Object.entries(fields)) r = r.field(k, v);
    return r.attach("file", JPEG, { filename: "leaf.jpg", contentType: "image/jpeg" });
  };
  const good = { class_key: "Tomato___Late_blight", district: "Barabanki", source: "Farm visit", verified_by: "KVK expert" };

  assert.equal((await send(user.token, good)).status, 403);
  assert.equal((await send(res.token, { ...good, class_key: "Tomato" })).status, 400);
  const ok = await send(res.token, good);
  assert.equal(ok.status, 201, JSON.stringify(ok.body));
  assert.equal((await send(res.token, good)).status, 409);

  const manifest = await fs.readFile(path.join(tmp, "manifest.csv"), "utf-8");
  assert.equal(manifest.trim().split("\n").length, 2);
  assert.match(manifest, /Barabanki/);
  const summary = await request(app).get("/api/research/field-photos/summary").set("Authorization", `Bearer ${res.token}`);
  assert.equal(summary.body.total, 1);
  assert.equal(summary.body.by_class.Tomato___Late_blight, 1);
});
