import express from "express";
import { z } from "zod";
import { requireAuth, requireRole } from "../middleware/auth.js";
import { mlFetch } from "../services/mlClient.js";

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

  return router;
}
