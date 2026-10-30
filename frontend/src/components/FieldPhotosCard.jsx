import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { authFetch, parseResponse, authJson } from "../api/http";

/**
 * Research: build the FIELD test set (real farm photos with a verified label).
 * The model is later evaluated on it with run_evaluation --full-dataset, and
 * the result appears as its own report on this page.
 */
export default function FieldPhotosCard({ classNames = [] }) {
  const { t } = useTranslation();
  const [summary, setSummary] = useState(null);
  const [form, setForm] = useState({ class_key: "", district: "", source: "", verified_by: "", notes: "" });
  const [file, setFile] = useState(null);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);

  const refresh = () =>
    authJson("/api/research/field-photos/summary")
      .then(setSummary)
      .catch(() => setSummary(null));
  useEffect(() => {
    refresh();
  }, []);

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    const fd = new FormData();
    fd.append("file", file);
    Object.entries(form).forEach(([k, v]) => fd.append(k, v));
    try {
      await parseResponse(await authFetch("/api/research/field-photos", { method: "POST", body: fd }));
      setMsg(t("field.saved"));
      setFile(null);
      refresh();
    } catch (err) {
      setMsg(err?.status === 409 ? t("field.duplicate") : err?.message || t("account.loadFailed"));
    } finally {
      setBusy(false);
    }
  }

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  return (
    <section className="acct-card" aria-label={t("field.title")}>
      <h2>{t("field.title")}</h2>
      <p className="muted">{t("field.help")}</p>
      {summary && <p>{t("field.count", { count: summary.total })}</p>}
      <form className="acct-form" onSubmit={submit}>
        <label>
          {t("field.photo")}
          <input type="file" accept="image/jpeg,image/png,image/webp" onChange={(e) => setFile(e.target.files?.[0] || null)} />
        </label>
        <label>
          {t("field.label")}
          <select value={form.class_key} onChange={set("class_key")}>
            <option value="">—</option>
            {classNames.map((c) => (
              <option key={c} value={c}>
                {c.replace("___", ": ").replace(/_/g, " ")}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("field.district")}
          <input value={form.district} onChange={set("district")} />
        </label>
        <label>
          {t("field.source")}
          <input value={form.source} onChange={set("source")} placeholder={t("field.sourceHint")} />
        </label>
        <label>
          {t("field.verifiedBy")}
          <input value={form.verified_by} onChange={set("verified_by")} />
        </label>
        <button type="submit" className="btn" disabled={busy || !file || !form.class_key || form.district.length < 2 || form.source.length < 2 || form.verified_by.length < 2}>
          {t("field.upload")}
        </button>
      </form>
      {msg && <p role="status">{msg}</p>}
      {summary?.total > 0 && (
        <p className="muted">
          {t("field.evaluate")} <code className="mono">{summary.evaluate_with}</code>
        </p>
      )}
    </section>
  );
}
