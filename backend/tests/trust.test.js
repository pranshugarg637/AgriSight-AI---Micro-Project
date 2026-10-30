import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import request from "supertest";
import { createApp } from "../src/app.js";
import { makeDb, makeUser, login, startMockMl, HIGH_RESULT } from "./helpers.js";

let db, ml, app;
before(async () => {
  db = await makeDb();
  ml = await startMockMl({
    "POST /api/predict": () => [200, { ...HIGH_RESULT }],
    "POST /api/followup": (req, body) => [200, { question: JSON.parse(body.toString()).question, explanation: "## Do this now\n- x", trust: { level: "partly_verified" }, sources: [], retrieval_status: "success" }],
    "GET /api/research/reports": () => [200, { reports: [{ report_id: "plantvillage-test" }], default_report_id: "plantvillage-test" }],
    "GET /api/research/reports/plantvillage-test": () => [200, { accuracy: 0.98 }],
  });
  process.env.ML_SERVICE_URL = `http://127.0.0.1:${ml.port}`;
  app = createApp({ db });
});
after(async () => {
  ml.server.close();
  await db.destroy();
});

test("farmer feedback is anonymous and validated", async () => {
  assert.equal((await request(app).post("/api/farmer/feedback").send({ kind: "loved_it" })).status, 400);
  const ok = await request(app).post("/api/farmer/feedback").send({ kind: "not_helped", class_key: "Tomato___Late_blight", trust_level: "partly_verified" });
  assert.equal(ok.status, 204);
  const rows = await db("answer_feedback").select();
  assert.equal(rows.length, 1);
  assert.equal(rows[0].scan_id, null);
  assert.equal(rows[0].mode, "farmer");
});

test("account feedback: wrong_disease disputes the scan (reaches the expert queue); only the owner can send it", async () => {
  await makeUser(db, { email: "fb-owner@example.com" });
  await makeUser(db, { email: "fb-other@example.com" });
  await makeUser(db, { email: "fb-admin@example.com", role: "admin" });
  const owner = await login(app, "fb-owner@example.com");
  const other = await login(app, "fb-other@example.com");
  const plot = await request(app).post("/api/v2/plots").set("Authorization", `Bearer ${owner.token}`).send({ name: "P1", crop: "Tomato" });
  const scan = await request(app)
    .post("/api/predict")
    .set("Authorization", `Bearer ${owner.token}`)
    .field("plot_id", String(plot.body.plot?.id ?? plot.body.id))
    .attach("file", Buffer.from([0xff, 0xd8, 0xff, 0xe0, 0, 0, 0, 0]), { filename: "a.jpg", contentType: "image/jpeg" });
  const id = scan.body.scan_id;
  assert.ok(id, `scan id missing: ${JSON.stringify(scan.body).slice(0, 200)}`);
  assert.equal((await request(app).post(`/api/v2/scans/${id}/feedback`).set("Authorization", `Bearer ${other.token}`).send({ kind: "helped" })).status, 404);
  const res = await request(app).post(`/api/v2/scans/${id}/feedback`).set("Authorization", `Bearer ${owner.token}`).send({ kind: "wrong_disease" });
  assert.equal(res.status, 200);
  assert.equal(res.body.disputed, true);
  assert.equal(Boolean((await db("scans").where({ id }).first()).disputed), true);
  const admin = await login(app, "fb-admin@example.com");
  const m = await request(app).get("/api/v2/admin/metrics").set("Authorization", `Bearer ${admin.token}`);
  assert.equal(m.body.answer_feedback.wrong_disease, 1);
});

test("follow-up questions are validated and forwarded to the ML service", async () => {
  assert.equal((await request(app).post("/api/farmer/followup").send({ question: "x", candidates: [] })).status, 400);
  const res = await request(app)
    .post("/api/farmer/followup")
    .send({ question: "How does it spread?", candidates: [{ class_key: "Tomato___Late_blight", probability: 0.9 }] });
  assert.equal(res.status, 200);
  assert.equal(res.body.question, "How does it spread?");
  assert.ok(ml.calls.some((c) => c.url === "/api/followup"));
});

test("research dashboard routes: admin/expert/researcher only", async () => {
  await makeUser(db, { email: "rs-user@example.com" });
  await makeUser(db, { email: "rs-res@example.com", role: "researcher" });
  const user = await login(app, "rs-user@example.com");
  const res = await login(app, "rs-res@example.com");
  assert.equal((await request(app).get("/api/research/model-performance")).status, 401);
  assert.equal((await request(app).get("/api/research/model-performance").set("Authorization", `Bearer ${user.token}`)).status, 403);
  const list = await request(app).get("/api/research/model-performance").set("Authorization", `Bearer ${res.token}`);
  assert.equal(list.status, 200);
  assert.equal(list.body.default_report_id, "plantvillage-test");
  const one = await request(app).get("/api/research/model-performance/plantvillage-test").set("Authorization", `Bearer ${res.token}`);
  assert.equal(one.body.accuracy, 0.98);
  assert.equal((await request(app).get("/api/research/model-performance/BAD!").set("Authorization", `Bearer ${res.token}`)).status, 400);
  assert.equal(
    (await request(app).get("/api/research/model-performance/plantvillage-test/samples?true=a").set("Authorization", `Bearer ${res.token}`)).status,
    400
  );
});
