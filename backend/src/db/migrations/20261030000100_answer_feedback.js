/**
 * Trust-first answers: farmer feedback on the written answer.
 * kind: helped | not_helped | wrong_disease. Account Mode rows link to the
 * scan (wrong_disease also marks the scan disputed so it reaches the expert
 * queue); Farmer Mode rows are anonymous (no scan, no image, no location).
 */
export async function up(knex) {
  await knex.schema.createTable("answer_feedback", (t) => {
    t.increments("id").primary();
    t.integer("scan_id").nullable().references("id").inTable("scans").onDelete("CASCADE");
    t.string("mode", 16).notNullable(); // farmer | account
    t.string("kind", 16).notNullable();
    t.string("class_key", 160).nullable();
    t.string("trust_level", 32).nullable();
    t.string("created_at", 32).notNullable();
  });
}

export async function down(knex) {
  await knex.schema.dropTableIfExists("answer_feedback");
}
