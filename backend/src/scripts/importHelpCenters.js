#!/usr/bin/env node
/**
 * Import verified KVK / agriculture-office entries from a simple CSV into
 * data/help_centers/<state_slug>.json (the format the app already reads).
 *
 *   cd backend
 *   npm run import-help-centers -- ../data/help_centers/kvk_template.csv
 *   npm run import-help-centers -- my_list.csv --dry-run
 *
 * CSV columns (header row required, comma-separated, quotes allowed):
 *   name,name_local,type,district,state,address,phone,lat,lng,source_url,verified_on
 *
 * Every row needs: name, type (kvk | agriculture_office | helpline | other),
 * district (unless helpline), state, source_url (the OFFICIAL page you copied
 * it from, e.g. https://kvk.icar.gov.in/...) and verified_on (YYYY-MM-DD).
 * Rows that fail are listed and NOT imported. Never type in made-up entries:
 * the farmer will call these numbers.
 *
 * Existing entries in a state file are kept; a row with the same name and
 * district replaces the old entry (so you can re-verify and update).
 */
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import { validateCenter } from "../services/helpCenters.js";
import { config } from "../config/index.js";

export const COLUMNS = ["name", "name_local", "type", "district", "state", "address", "phone", "lat", "lng", "source_url", "verified_on"];

/** Minimal RFC-4180 CSV parser (quotes, escaped quotes, commas/newlines in quotes). */
export function parseCsv(text) {
  const rows = [];
  let row = [];
  let field = "";
  let inQuotes = false;
  const s = String(text).replace(/^﻿/, "");
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (inQuotes) {
      if (c === '"' && s[i + 1] === '"') {
        field += '"';
        i++;
      } else if (c === '"') inQuotes = false;
      else field += c;
    } else if (c === '"') inQuotes = true;
    else if (c === ",") {
      row.push(field);
      field = "";
    } else if (c === "\n" || c === "\r") {
      if (c === "\r" && s[i + 1] === "\n") i++;
      row.push(field);
      rows.push(row);
      row = [];
      field = "";
    } else field += c;
  }
  if (field !== "" || row.length) {
    row.push(field);
    rows.push(row);
  }
  return rows.filter((r) => r.some((v) => String(v).trim() !== ""));
}

export const stateSlug = (state) =>
  String(state || "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_|_$/g, "");

/** CSV text -> { byState: {slug: {state, centers[]}}, errors: [{line, errors}] } */
export function rowsToCenters(text) {
  const rows = parseCsv(text);
  if (!rows.length) return { byState: {}, errors: [{ line: 1, errors: ["empty file"] }] };
  const header = rows[0].map((h) => h.trim().toLowerCase());
  const missing = ["name", "type", "state", "source_url", "verified_on"].filter((c) => !header.includes(c));
  if (missing.length) return { byState: {}, errors: [{ line: 1, errors: [`missing columns: ${missing.join(", ")}`] }] };
  const byState = {};
  const errors = [];
  rows.slice(1).forEach((r, idx) => {
    const line = idx + 2;
    const rec = Object.fromEntries(header.map((h, i) => [h, String(r[i] ?? "").trim()]));
    const center = {
      name: rec.name,
      ...(rec.name_local ? { name_local: rec.name_local } : {}),
      type: rec.type,
      ...(rec.district ? { district: rec.district } : {}),
      ...(rec.address ? { address: rec.address } : {}),
      ...(rec.phone ? { phone: rec.phone } : {}),
      ...(rec.lat !== "" && rec.lat != null ? { lat: Number(rec.lat) } : {}),
      ...(rec.lng !== "" && rec.lng != null ? { lng: Number(rec.lng) } : {}),
      source_url: rec.source_url,
      verified_on: rec.verified_on,
    };
    const errs = validateCenter(center);
    if (!rec.state) errs.push("state missing");
    if (/example|not real|placeholder/i.test(`${rec.name} ${rec.source_url}`)) errs.push("looks like template/example data");
    if (errs.length) return errors.push({ line, name: rec.name || null, errors: errs });
    const slug = stateSlug(rec.state);
    byState[slug] = byState[slug] || { state: rec.state, centers: [] };
    byState[slug].centers.push(center);
  });
  return { byState, errors };
}

export function mergeIntoDir(byState, dir) {
  const written = [];
  for (const [slug, { state, centers }] of Object.entries(byState)) {
    const file = path.join(dir, `${slug}.json`);
    let doc = { state, centers: [] };
    if (fs.existsSync(file)) doc = JSON.parse(fs.readFileSync(file, "utf-8"));
    const key = (c) => `${c.name.toLowerCase()}|${String(c.district || "").toLowerCase()}`;
    const map = new Map((doc.centers || []).map((c) => [key(c), c]));
    for (const c of centers) map.set(key(c), c);
    doc = { state: doc.state || state, centers: [...map.values()] };
    fs.writeFileSync(file, JSON.stringify(doc, null, 2) + "\n");
    written.push({ file, count: centers.length, total: doc.centers.length });
  }
  return written;
}

function main() {
  const args = process.argv.slice(2);
  const csvPath = args.find((a) => !a.startsWith("--"));
  const dryRun = args.includes("--dry-run");
  if (!csvPath) {
    console.error("Usage: npm run import-help-centers -- <file.csv> [--dry-run]");
    process.exit(2);
  }
  const { byState, errors } = rowsToCenters(fs.readFileSync(csvPath, "utf-8"));
  for (const e of errors) console.error(`  line ${e.line}${e.name ? ` (${e.name})` : ""}: ${e.errors.join("; ")}`);
  const total = Object.values(byState).reduce((n, s) => n + s.centers.length, 0);
  console.log(`${total} valid row(s), ${errors.length} rejected.`);
  if (dryRun || !total) return;
  for (const w of mergeIntoDir(byState, config.help.helpCentersDir)) console.log(`  wrote ${w.count} -> ${w.file} (now ${w.total} entries)`);
  console.log("Restart the backend to load the new entries.");
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main();
