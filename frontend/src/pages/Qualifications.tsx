import { useState } from "react";
import { api } from "../api/client";
import { useFetch } from "../api/useFetch";
import type { Page, PersonBrief } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Chip, EmptyState, ErrorNotice, Field, Loading, Notice, PageHeader } from "../components/ui";
import { UnitPicker } from "../components/UnitPicker";
import { useI18n, type Key } from "../i18n";
import { formatDay } from "../lib/format";

type State = "expired" | "revoked" | "missing" | "expiring" | "ok";
interface Cat { id: string; code: string; name_en: string; name_so: string; valid_months: number; required: boolean; active: boolean }
interface Report {
  summary: { flagged: number; expiring: number };
  by_qualification: { qualification: string; code: string; name: string; required: boolean; ok: number; expiring: number; expired: number; revoked: number; missing: number }[];
  flagged: { personnel: string; full_name: string; service_number: string; unit: string; qualification: string; qualification_name: string; state: State; expires_on: string | null }[];
  truncated: boolean; note: string;
}
const TONE = { expired: "bad", revoked: "bad", missing: "warn", expiring: "warn", ok: "ok" } as const;

/** Qualifications that lapse: who is out of date, who is missing a required one, and the forms to record, renew or add to the catalogue. */
export function Qualifications() {
  const { t, lang } = useI18n();
  const { can } = useAuth();
  const [unit, setUnit] = useState("");
  const [qid, setQid] = useState("");
  const cat = useFetch<{ results: Cat[] }>("/training/qualifications/");
  const rep = useFetch<Report>("/training/qualifications/report/", { org_unit: unit || undefined, qualification: qid || undefined });
  const reload = () => { cat.reload(); rep.reload(); };
  const qname = (c: Cat) => (lang === "so" && c.name_so ? c.name_so : c.name_en);
  const s = rep.data?.summary;

  return (
    <>
      <PageHeader title={t("qual.title")} subtitle={t("qual.subtitle")} />
      <ErrorNotice error={rep.error ?? cat.error} />
      <Notice kind="info">{rep.data?.note ?? t("qual.note")}</Notice>
      <section className="card">
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "end" }}>
          <UnitPicker label={t("qual.unit")} value={unit} onChange={setUnit} />
          <Field label={t("qual.qualification")}>
            <select value={qid} onChange={(e) => setQid(e.target.value)}>
              <option value="">–</option>
              {(cat.data?.results ?? []).filter((c) => c.active).map((c) => <option key={c.id} value={c.id}>{qname(c)}</option>)}
            </select>
          </Field>
        </div>
        {s && <p className="muted">{t("qual.summary", { flagged: s.flagged, soon: s.expiring })}</p>}
      </section>
      {rep.loading && <Loading variant="table" />}
      {rep.data && rep.data.by_qualification.length > 0 && (
        <section className="card" style={{ overflowX: "auto" }}>
          <h2 style={{ marginTop: 0 }}>{t("qual.byQual")}</h2>
          <table className="table">
            <thead><tr><th>{t("qual.col.qual")}</th>{(["ok", "expiring", "expired", "revoked", "missing"] as const).map((k) => <th key={k}>{t(`qual.state.${k}` as Key)}</th>)}</tr></thead>
            <tbody>
              {rep.data.by_qualification.map((b) => (
                <tr key={b.qualification}>
                  <td><strong>{b.name}</strong> <span className="muted">{b.required ? t("qual.required") : t("qual.optional")}</span></td>
                  <td>{b.ok}</td><td>{b.expiring}</td><td>{b.expired}</td><td>{b.revoked}</td><td>{b.required ? b.missing : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {rep.data && rep.data.flagged.length === 0 && <EmptyState icon="check" title={t("qual.none")} hint={t("qual.noneHint")} />}
      {(rep.data?.flagged ?? []).length > 0 && (
        <section className="card" style={{ overflowX: "auto" }}>
          <table className="table">
            <caption className="sr-only">{t("qual.title")}</caption>
            <thead><tr><th>{t("qual.col.person")}</th><th>{t("qual.col.qual")}</th><th>{t("qual.col.state")}</th><th>{t("qual.col.expires")}</th></tr></thead>
            <tbody>
              {rep.data!.flagged.map((r) => (
                <tr key={`${r.personnel}-${r.qualification}`}>
                  <td><strong>{r.full_name}</strong><br /><span className="muted">{r.service_number} · {r.unit}</span></td>
                  <td>{r.qualification_name}</td>
                  <td><Chip tone={TONE[r.state]}>{t(`qual.state.${r.state}` as Key)}</Chip></td>
                  <td>{r.expires_on ? formatDay(r.expires_on, lang) : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {rep.data!.truncated && <p className="muted">{t("qual.more")}</p>}
        </section>
      )}
      {can("training.manage") && <Award cats={(cat.data?.results ?? []).filter((c) => c.active)} onDone={reload} />}
      {can("training.configure") && <Catalogue onDone={reload} />}
    </>
  );
}

function Award({ cats, onDone }: { cats: Cat[]; onDone: () => void }) {
  const { t, lang } = useI18n();
  const [q, setQ] = useState("");
  const [person, setPerson] = useState<{ id: string; full_name: string } | null>(null);
  const [f, setF] = useState({ qualification: "", awarded_on: "", expires_on: "", ref: "" });
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const found = useFetch<Page<PersonBrief>>(q.trim().length >= 2 && !person ? "/training/people/" : null, { q });

  async function submit(e: React.FormEvent) {
    e.preventDefault(); setError(null); setSaved(false);
    try {
      await api("/training/qualifications/award/", { method: "POST", body: { personnel: person?.id, qualification: f.qualification, awarded_on: f.awarded_on, expires_on: f.expires_on || null, ref: f.ref } });
      setSaved(true); setPerson(null); setQ(""); setF({ qualification: "", awarded_on: "", expires_on: "", ref: "" }); onDone();
    } catch (err) { setError(err); }
  }
  return (
    <form className="card" onSubmit={(e) => void submit(e)}>
      <h2 style={{ marginTop: 0 }}>{t("qual.award")}</h2>
      <ErrorNotice error={error} />
      <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "end" }}>
        <Field label={t("qual.person")}>
          {person ? <span><strong>{person.full_name}</strong> <button type="button" className="secondary" onClick={() => setPerson(null)}>×</button></span>
            : <input value={q} onChange={(e) => setQ(e.target.value)} />}
        </Field>
        <Field label={t("qual.qualification")}>
          <select value={f.qualification} onChange={(e) => setF({ ...f, qualification: e.target.value })} required>
            <option value="">{t("qual.pick")}</option>
            {cats.map((c) => <option key={c.id} value={c.id}>{lang === "so" && c.name_so ? c.name_so : c.name_en}</option>)}
          </select>
        </Field>
        <Field label={t("qual.awarded")}><input type="date" value={f.awarded_on} onChange={(e) => setF({ ...f, awarded_on: e.target.value })} required /></Field>
        <Field label={t("qual.expiresOn")}><input type="date" value={f.expires_on} onChange={(e) => setF({ ...f, expires_on: e.target.value })} /></Field>
        <Field label={t("qual.ref")}><input value={f.ref} maxLength={80} onChange={(e) => setF({ ...f, ref: e.target.value })} /></Field>
        <button type="submit" disabled={!person || !f.qualification || !f.awarded_on}>{t("qual.save")}</button>
        {saved && <Chip tone="ok">{t("qual.saved")}</Chip>}
      </div>
      {!person && (found.data?.results ?? []).length > 0 && (
        <ul className="plain">{found.data!.results.map((p) => <li key={p.id}><button type="button" className="secondary" onClick={() => setPerson(p)}>{p.full_name}</button></li>)}</ul>
      )}
    </form>
  );
}

function Catalogue({ onDone }: { onDone: () => void }) {
  const { t } = useI18n();
  const [f, setF] = useState({ code: "", name_en: "", name_so: "", valid_months: "0", required: false });
  const [error, setError] = useState<unknown>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setError(null);
    try {
      await api("/training/qualifications/catalogue/save/", { method: "POST", body: { ...f, valid_months: Number(f.valid_months || 0) } });
      setF({ code: "", name_en: "", name_so: "", valid_months: "0", required: false }); onDone();
    } catch (err) { setError(err); }
  }
  return (
    <form className="card" onSubmit={(e) => void submit(e)}>
      <h2 style={{ marginTop: 0 }}>{t("qual.catalogue")}</h2>
      <ErrorNotice error={error} />
      <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "end" }}>
        <Field label={t("qual.code")}><input value={f.code} maxLength={30} onChange={(e) => setF({ ...f, code: e.target.value })} required /></Field>
        <Field label={t("qual.nameEn")}><input value={f.name_en} maxLength={120} onChange={(e) => setF({ ...f, name_en: e.target.value })} required /></Field>
        <Field label={t("qual.nameSo")}><input value={f.name_so} maxLength={120} onChange={(e) => setF({ ...f, name_so: e.target.value })} /></Field>
        <Field label={t("qual.validMonths")}><input type="number" min={0} max={120} value={f.valid_months} onChange={(e) => setF({ ...f, valid_months: e.target.value })} /></Field>
        <label style={{ display: "flex", gap: 6, alignItems: "center" }}><input type="checkbox" checked={f.required} onChange={(e) => setF({ ...f, required: e.target.checked })} />{t("qual.requiredFlag")}</label>
        <button type="submit">{t("qual.add")}</button>
      </div>
    </form>
  );
}
