#!/usr/bin/env node
/**
 * Export expert-reviewed labels as a dataset (for evaluation / retraining).
 *
 *   cd backend
 *   npm run export-reviewed                 # -> ../data/exports/reviewed_labels_<date>.csv
 *   npm run export-series                   # -> ../data/progression/series.csv (repeated scans per plot)
 *
 * reviewed_labels: scan id, model's class, expert's class, whether the expert
 * agreed, reviewer id, review time, model version, stored image ref (images
 * themselves stay in the image store; copy them with care -- they belong to
 * farmers who consented to storage). No e-mail addresses are exported.
 */
import fs from "fs";
import path from "path";
import { getDb } from "../db/knex.js";
import { PROJECT_ROOT } from "../config/index.js";

const cell = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;

async function reviewed(db) {
  const rows = await db("reviewed_labels as r")
    .join("scans as s", "s.id", "r.scan_id")
    .select("r.scan_id", "r.model_class_key", "r.class_key as expert_class_key", "r.expert_id", "r.created_at as reviewed_at", "s.model_version", "s.image_ref", "s.confidence", "s.confidence_level", "s.created_at as scanned_at");
  const header = ["scan_id", "model_class_key", "expert_class_key", "agreed", "expert_id", "reviewed_at", "model_version", "image_ref", "confidence", "confidence_level", "scanned_at"];
  const lines = [header.join(","), ...rows.map((r) => [r.scan_id, r.model_class_key, r.expert_class_key, r.model_class_key === r.expert_class_key, r.expert_id, r.reviewed_at, r.model_version, r.image_ref, r.confidence, r.confidence_level, r.scanned_at].map(cell).join(","))];
  const out = path.join(PROJECT_ROOT, "data", "exports", `reviewed_labels_${new Date().toISOString().slice(0, 10)}.csv`);
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.writeFileSync(out, lines.join("\n") + "\n");
  return { out, n: rows.length };
}

async function series(db) {
  const rows = await db("scans").whereNotNull("plot_id").orderBy(["plot_id", "created_at"]).select("plot_id", "created_at", "class_key", "confidence_level", "severity_percent", "followup_of");
  const header = ["plot_id", "date", "class_key", "confidence_level", "severity_percent", "followup_of"];
  const lines = [header.join(","), ...rows.map((r) => [r.plot_id, r.created_at, r.class_key, r.confidence_level, r.severity_percent, r.followup_of].map(cell).join(","))];
  const out = path.join(PROJECT_ROOT, "data", "progression", "series.csv");
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.writeFileSync(out, lines.join("\n") + "\n");
  return { out, n: rows.length };
}

const db = getDb();
try {
  const what = process.argv[2] || "reviewed";
  const r = what === "series" ? await series(db) : await reviewed(db);
  console.log(`Wrote ${r.n} row(s) to ${r.out}`);
} finally {
  await db.destroy();
}
