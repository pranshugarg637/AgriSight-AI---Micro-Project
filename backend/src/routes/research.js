import express from "express";
import { z } from "zod";
import { requireAuth, requireRole } from "../middleware/auth.js";
import { mlFetch } from "../services/mlClient.js";
import fs from "fs/promises";
import path from "path";
import crypto from "crypto";
import { uploadImage, requireImageMagicBytes } from "../middleware/upload.js";
import { stripImageMetadata } from "../services/exif.js";
import { config } from "../config/index.js";

/**
 * Research dashboard (read-only): saved model-performance reports from the ML
 * service -- class-wise precision / recall / F1 / support, confusion matrix,
 * top confusions, and the images behind a confusion-matrix cell.
 * Admins, experts and researchers only.
 */
export const RESEARCH_ROLES = ["admin", "expert", "researcher"];

const reportId = z.string().regex(/^[a-z0-9][a-z0-9_.-]{0,80}$/);
const classKey = z.string().min(1).max(160).regex(/^[A-Za-z0-9_(),. -]+$/);

export default function researchRoutes() {
  const router = express.Router();
  router.use(requireAuth, requireRole(...RESEARCH_ROLES));

  async function relay(res, next, path) {
    try {
      const response = await mlFetch(path, { timeoutMs: 20000 });
      const data = await response.json();
      res.set("Cache-Control", "no-store");
      return res.status(response.status).json(data);
    } catch (err) {
      next(err);
    }
  }

  router.get("/model-performance", (req, res, next) => relay(res, next, "/api/research/reports"));
  router.get("/reliability", (req, res, next) => relay(res, next, "/api/research/reliability"));

  router.get("/model-performance/:reportId", (req, res, next) => {
    const id = reportId.safeParse(req.params.reportId);
    if (!id.success) return res.status(400).json({ error: "validation_error", detail: "Invalid report id." });
    return relay(res, next, `/api/research/reports/${id.data}`);
  });

  router.get("/model-performance/:reportId/samples", (req, res, next) => {
    const id = reportId.safeParse(req.params.reportId);
    const t = classKey.safeParse(req.query.true);
    const p = classKey.safeParse(req.query.pred);
    if (!id.success || !t.success || !p.success) {
      return res.status(400).json({ error: "validation_error", detail: "report id, true and pred class keys are required." });
    }
    const qs = new URLSearchParams({ true: t.data, pred: p.data, limit: String(Math.min(200, parseInt(req.query.limit || "50", 10) || 50)) });
    return relay(res, next, `/api/research/reports/${id.data}/samples?${qs}`);
  });

  // ---- Field test set: real farm photos with a verified label -------------
  // Saved as data/field_test/<class_key>/<uuid>.jpg (EXIF/GPS removed) plus a
  // manifest row; evaluated with run_evaluation --full-dataset (docs/HUMAN_TODO.md).
  const fieldDir = () => config.research.fieldTestDir;
  const fieldSchema = z.object({
    class_key: classKey.refine((v) => v.includes("___"), "use a model class key, e.g. Tomato___Late_blight"),
    district: z.string().trim().min(2).max(80),
    source: z.string().trim().min(2).max(120),
    verified_by: z.string().trim().min(2).max(80),
    notes: z.string().trim().max(300).optional().default(""),
  });

  router.post("/field-photos", uploadImage.single("file"), requireImageMagicBytes, async (req, res, next) => {
    try {
      if (!req.file) return res.status(400).json({ error: "no_file", detail: "Attach the photo under 'file'." });
      const parsed = fieldSchema.safeParse(req.body || {});
      if (!parsed.success) return res.status(400).json({ error: "validation_error", detail: parsed.error.issues.map((i) => i.message).join("; ") });
      const ext = { "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp" }[req.file.mimetype] || "jpg";
      const clean = stripImageMetadata(req.file.buffer);
      const sha256 = crypto.createHash("sha256").update(clean).digest("hex");
      const manifest = path.join(fieldDir(), "manifest.csv");
      let existing = "";
      try {
        existing = await fs.readFile(manifest, "utf-8");
      } catch {
        /* first photo */
      }
      if (existing.includes(sha256)) return res.status(409).json({ error: "duplicate", detail: "This exact photo is already in the field test set." });
      const dir = path.join(fieldDir(), parsed.data.class_key);
      await fs.mkdir(dir, { recursive: true });
      const name = `${crypto.randomUUID()}.${ext}`;
      await fs.writeFile(path.join(dir, name), clean);
      const csvCell = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
      if (!existing) await fs.writeFile(manifest, "file,class_key,district,source,verified_by,uploaded_by,uploaded_at,sha256,notes\n");
      const row = [`${parsed.data.class_key}/${name}`, parsed.data.class_key, parsed.data.district, parsed.data.source, parsed.data.verified_by,
        req.user.id, new Date().toISOString(), sha256, parsed.data.notes].map(csvCell).join(",");
      await fs.appendFile(manifest, row + "\n");
      res.status(201).json({ ok: true, file: `${parsed.data.class_key}/${name}` });
    } catch (err) {
      next(err);
    }
  });

  router.get("/field-photos/summary", async (req, res, next) => {
    try {
      const counts = {};
      let total = 0;
      try {
        for (const d of await fs.readdir(fieldDir(), { withFileTypes: true })) {
          if (!d.isDirectory()) continue;
          const n = (await fs.readdir(path.join(fieldDir(), d.name))).length;
          counts[d.name] = n;
          total += n;
        }
      } catch {
        /* no field photos yet */
      }
      res.json({ total, by_class: counts, evaluate_with: "cd ml-service && python -m app.training.run_evaluation --dataset-path ../data/field_test --full-dataset --report-id field-test --domain field --save-predictions" });
    } catch (err) {
      next(err);
    }
  });

  return router;
}
