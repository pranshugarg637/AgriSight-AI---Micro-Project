/** Lesion severity (%) and trust level per scan -- needed for progression research and monitoring. */
export async function up(knex) {
  await knex.schema.alterTable("scans", (t) => {
    t.float("severity_percent").nullable();
    t.string("trust_level", 32).nullable();
  });
}

export async function down(knex) {
  await knex.schema.alterTable("scans", (t) => {
    t.dropColumn("severity_percent");
    t.dropColumn("trust_level");
  });
}
