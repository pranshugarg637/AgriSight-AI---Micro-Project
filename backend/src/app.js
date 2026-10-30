import express from "express";
import cors from "cors";
import cookieParser from "cookie-parser";
import helmet from "helmet";

import { config } from "./config/index.js";
import { getDb } from "./db/knex.js";
import predictRoutes from "./routes/predict.js";
import statusRoutes from "./routes/status.js";
import authRoutes from "./routes/auth.js";
import farmerRoutes from "./routes/farmer.js";
import accountRoutes from "./routes/account.js";
import expertRoutes from "./routes/expert.js";
import adminRoutes from "./routes/admin.js";
import researchRoutes from "./routes/research.js";
import { errorHandler, notFoundHandler } from "./middleware/errorHandler.js";
import { requestLogger } from "./middleware/requestLogger.js";

const PRIVATE_HOST = /^(localhost|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|\[::1\])$/;

/** Exact allow-list, plus private-LAN origins in development (phone testing). */
export function isAllowedOrigin(origin, { list = config.corsOrigins, allowLan = config.corsAllowLan } = {}) {
  if (!origin) return true; // same-origin / curl / server-to-server
  if (list.includes(origin)) return true;
  if (!allowLan) return false;
  try {
    const { hostname, protocol } = new URL(origin);
    return (protocol === "http:" || protocol === "https:") && PRIVATE_HOST.test(hostname);
  } catch {
    return false;
  }
}

function corsOrigin(origin, callback) {
  callback(null, isAllowedOrigin(origin));
}

/**
 * @param {object} [options]
 * @param {import("knex").Knex} [options.db]  database (defaults to the configured one)
 */
export function createApp(options = {}) {
  const db = options.db || getDb();
  const app = express();

  app.set("trust proxy", config.trustProxy);
  app.disable("x-powered-by");
  app.use(helmet({ crossOriginResourcePolicy: { policy: "same-site" } }));
  app.use(options.requestLogger || requestLogger());
  app.use(
    cors({
      origin: corsOrigin,
      methods: ["GET", "POST", "PATCH", "DELETE"],
      credentials: true,
    })
  );
  app.use(express.json({ limit: "100kb" }));
  app.use(cookieParser());

  app.use("/api/auth", authRoutes(db));
  app.use("/api/farmer", farmerRoutes(db, options.farmer));
  app.use("/api/v2/expert", expertRoutes(db));
  const admin = adminRoutes(db, options.admin);
  app.use("/api/v2/admin", admin);
  // Same handler under the documented path (admin only).
  app.get("/api/health/providers", (req, res, next) => {
    req.url = "/providers";
    admin(req, res, next);
  });
  app.use("/api/research", researchRoutes());
  app.use("/api/v2", accountRoutes(db, options.account));
  app.use("/api", predictRoutes(db));
  app.use("/api", statusRoutes);

  app.get("/", (req, res) => {
    res.json({ service: "plant-disease-backend", status: "running" });
  });

  app.use(notFoundHandler);
  app.use(errorHandler);

  return app;
}

export default createApp;
