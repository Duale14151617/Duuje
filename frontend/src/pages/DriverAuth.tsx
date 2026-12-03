import { useState } from "react";
import { api } from "../api/client";
import { useFetch } from "../api/useFetch";
import { useAuth } from "../auth/AuthContext";
import { Chip, EmptyState, ErrorNotice, Field, Loading, Notice, PageHeader } from "../components/ui";
import { UnitPicker } from "../components/UnitPicker";
import { useI18n, type Key } from "../i18n";
import { formatDay } from "../lib/format";

type State = "expired" | "revoked" | "missing" | "expiring" | "ok";
interface Row { id: string; vehicle_id: string; plate: string; unit: string; category_name: string; driver: string; driver_name: string; state: State; expires_on: string | null; licence_ref: string }
interface Report {
  note: string;
  summary: { flagged: number; expiring: number; no_driver: number; with_driver: number };
  vehicles: Row[];
}
interface Auth {
  id: string; personnel: { id: string; full_name: string; service_number: string }; category: { id: string; name_en: string; name_so: string };
  licence_ref: string; issued_on: string | null; expires_on: string | null; state: State; revoked_at: string | null;
}
interface Person { id: string; full_name: string; service_number?: string }
const TONE = { expired: "bad", revoked: "bad", missing: "warn", expiring: "warn", ok: "ok" } as const;

/** Which drivers may drive which vehicle categories, and the vehicles currently assigned to someone without a valid authorisation. */
export function DriverAuth() {
  const { t, lang } = useI18n();
  const { can } = useAuth();
  const [unit, setUnit] = useState("");
  const [all, setAll] = useState(false);
  const rep = useFetch<Report>("/driver-authorisations/report/", { org_unit: unit || undefined });
  const list = useFetch<{ results: Auth[] }>("/driver-authorisations/");
  const rows = (rep.data?.vehicles ?? []).filter((r) => all || r.state !== "ok");
  const s = rep.data?.summary;
  const reload = () => { rep.reload(); list.reload(); };

  return (
    <>
      <PageHeader title={t("dauth.title")} subtitle={t("dauth.subtitle")} />
      <ErrorNotice error={rep.error} />
      <Notice kind="info">{rep.data?.note ?? t("dauth.note")}</Notice>
      <section className="card">
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "end" }}>
          <UnitPicker label={t("dauth.unit")} value={unit} onChange={setUnit} />
          <label style={{ display: "flex", gap: 6, alignItems: "center" }}><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />{t("dauth.showAll")}</label>
        </div>
        {s && <p className="muted">{t("dauth.summary", { flagged: s.flagged, soon: s.expiring, none: s.no_driver, n: s.with_driver })}</p>}
      </section>
      {rep.loading && <Loading variant="table" />}
      {rep.data && rows.length === 0 && <EmptyState icon="check" title={t("dauth.none")} hint={t("dauth.noneHint")} />}
      {rows.length > 0 && (
        <section className="card" style={{ overflowX: "auto" }}>
          <table className="table">
            <caption className="sr-only">{t("dauth.title")}</caption>
            <thead><tr><th>{t("dauth.col.vehicle")}</th><th>{t("dauth.col.driver")}</th><th>{t("dauth.col.category")}</th><th>{t("dauth.col.state")}</th><th>{t("dauth.col.expires")}</th><th>{t("dauth.col.ref")}</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td><strong>{r.vehicle_id}</strong><br /><span className="muted">{r.plate}{r.unit ? ` · ${r.unit}` : ""}</span></td>
                  <td>{r.driver_name}</td><td>{r.category_name}</td>
                  <td><Chip tone={TONE[r.state]}>{t(`dauth.state.${r.state}` as Key)}</Chip></td>
                  <td>{r.expires_on ? formatDay(r.expires_on, lang) : "–"}</td><td>{r.licence_ref || "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {can("vehicles.edit") && <Record onDone={reload} />}
      <section className="card" style={{ overflowX: "auto" }}>
        <h2 style={{ marginTop: 0 }}>{t("dauth.all")}</h2>
        {list.loading && <Loading variant="table" />}
        <table className="table">
          <thead><tr><th>{t("dauth.col.driver")}</th><th>{t("dauth.col.category")}</th><th>{t("dauth.col.state")}</th><th>{t("dauth.col.expires")}</th><th>{t("dauth.col.ref")}</th><th /></tr></thead>
          <tbody>
            {(list.data?.results ?? []).map((a) => (
              <tr key={a.id}>
                <td>{a.personnel.full_name}<br /><span className="muted">{a.personnel.service_number}</span></td>
                <td>{lang === "so" && a.category.name_so ? a.category.name_so : a.category.name_en}</td>
                <td><Chip tone={TONE[a.state]}>{t(`dauth.state.${a.state}` as Key)}</Chip></td>
                <td>{a.expires_on ? formatDay(a.expires_on, lang) : "–"}</td><td>{a.licence_ref || "–"}</td>
                <td>{can("vehicles.edit") && !a.revoked_at && <button type="button" className="secondary" onClick={async () => {
                  const reason = window.prompt(t("dauth.revokeWhy"));
                  if (!reason) return;
                  try { await api(`/driver-authorisations/${a.id}/revoke/`, { method: "POST", body: { reason } }); reload(); } catch { /* shown on next load */ }
                }}>{t("dauth.revoke")}</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}

function Record({ onDone }: { onDone: () => void }) {
  const { t, lang } = useI18n();
  const cats = useFetch<{ categories: { id: string; name_en: string; name_so: string }[] }>("/vehicle-insights/service-rules/");
  const [q, setQ] = useState("");
  const [person, setPerson] = useState<Person | null>(null);
  const [f, setF] = useState({ category: "", licence_ref: "", issued_on: "", expires_on: "" });
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const found = useFetch<{ results: Person[] }>(q.length >= 2 && !person ? "/vehicles/people/" : null, { q });

  async function submit(e: React.FormEvent) {
    e.preventDefault(); setError(null); setSaved(false);
    try {
      await api("/driver-authorisations/save/", { method: "POST", body: { personnel: person?.id, category: f.category, licence_ref: f.licence_ref, issued_on: f.issued_on || null, expires_on: f.expires_on || null } });
      setSaved(true); setPerson(null); setQ(""); setF({ category: "", licence_ref: "", issued_on: "", expires_on: "" }); onDone();
    } catch (err) { setError(err); }
  }
  return (
    <form className="card" onSubmit={(e) => void submit(e)}>
      <h2 style={{ marginTop: 0 }}>{t("dauth.record")}</h2>
      <ErrorNotice error={error} />
      <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "end" }}>
        <Field label={t("dauth.person")}>
          {person ? <span><strong>{person.full_name}</strong> <button type="button" className="secondary" onClick={() => setPerson(null)}>×</button></span>
            : <input value={q} onChange={(e) => setQ(e.target.value)} />}
        </Field>
        <Field label={t("dauth.category")}>
          <select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} required>
            <option value="">{t("dauth.pick")}</option>
            {(cats.data?.categories ?? []).map((c) => <option key={c.id} value={c.id}>{lang === "so" && c.name_so ? c.name_so : c.name_en}</option>)}
          </select>
        </Field>
        <Field label={t("dauth.licenceRef")}><input value={f.licence_ref} maxLength={60} onChange={(e) => setF({ ...f, licence_ref: e.target.value })} /></Field>
        <Field label={t("dauth.issued")}><input type="date" value={f.issued_on} onChange={(e) => setF({ ...f, issued_on: e.target.value })} /></Field>
        <Field label={t("dauth.expiresOn")}><input type="date" value={f.expires_on} onChange={(e) => setF({ ...f, expires_on: e.target.value })} /></Field>
        <button type="submit" disabled={!person || !f.category}>{t("dauth.save")}</button>
        {saved && <Chip tone="ok">{t("dauth.saved")}</Chip>}
      </div>
      {!person && (found.data?.results ?? []).length > 0 && (
        <ul className="plain">{found.data!.results.map((p) => <li key={p.id}><button type="button" className="secondary" onClick={() => setPerson(p)}>{p.full_name}{p.service_number ? ` · ${p.service_number}` : ""}</button></li>)}</ul>
      )}
    </form>
  );
}
