#!/usr/bin/env node
/**
 * Change the role of an existing account (e.g. to see the Research page).
 *
 *   cd backend
 *   npm run set-role -- you@example.com admin
 *
 * Roles: user | expert | researcher | admin. Works while the backend is running.
 * The user must log out and log in again to get the new menu.
 */
import { getDb, migrateLatest, closeDb } from "../db/knex.js";
import { ROLES } from "../repositories/users.js";

const [email, role] = process.argv.slice(2);
if (!email || !ROLES.includes(role)) {
  console.error(`Usage: npm run set-role -- <email> <${ROLES.join("|")}>`);
  process.exit(1);
}
const db = getDb();
try {
  await migrateLatest(db);
  const n = await db("users").whereRaw("lower(email) = ?", [email.trim().toLowerCase()]).update({ role });
  if (!n) {
    const users = await db("users").select("email");
    console.error(`No account with e-mail ${email}. Existing accounts: ${users.map((u) => u.email).join(", ") || "none"}`);
    process.exitCode = 1;
  } else {
    console.log(`${email} is now "${role}". Log out and log in again to see the change.`);
  }
} finally {
  await closeDb();
}
