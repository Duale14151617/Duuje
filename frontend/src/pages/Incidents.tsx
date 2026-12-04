import { useState } from "react";
import { api } from "../api/client";
import { useFetch } from "../api/useFetch";
import { useAuth } from "../auth/AuthContext";
import { Chip, EmptyState, ErrorNotice, Field, Loading, Notice, PageHeader } from "../components/ui";
import { useI18n, type Key } from "../i18n";
import { formatDay, formatDateTime } from "../lib/format";
import { sendOrQueue } from "../offline/outbox";

type Status = "reported" | "assessed" | "closed";
interface Incident {
  id: string; vehicle: { id: string; vehicle_id: string; plate: string; unit: string }; driver: { id: string; full_name: string; service_number: string } | null;
  occurred_at: string; kind: string; severity: string; description: string; location: string; injuries: boolean; status: Status; maintenance: string | null;
  reported_by: string; assessed_by: string; assessed_note: string; closed_by: string; closed_note: string;
}
interface Overview {
  note: string;
  counts: { open: number; reported: number; assessed: number; closed: number; serious_open: number };
  repeats: { days: number; minimum: number; vehicles: { id: string; count: number; vehicle_id?: string; plate?: string }[]; drivers: { id: string; count: number; full_name?: string }[] };
}
interface Veh { id: string; vehicle_id: string; plate: string }
interface Person { id: string; full_name: string; service_number?: string }
interface Maint { id: string; kind: string; performed_on: string; reported_issue: string }
const SEV = { minor: "neutral", moderate: "warn", serious: "bad" } as const;
const STAT = { reported: "warn", assessed: "info", closed: "ok" } as const;
const KINDS = ["accident", "breakdown", "damage", "other"] as const;
const SEVS = ["minor", "moderate", "serious"] as const;
const nowLocal = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };

/** Accident, breakdown and damage reports against vehicles: reported, assessed, closed. Works through a dropped connection. */
export function Incidents() {
  const { t, lang } = useI18n();
  const { can } = useAuth();
  const [status, setStatus] = useState("");
  const ov = useFetch<Overview>("/vehicle-incidents/overview/");
  const list = useFetch<{ results: Incident[] }>("/vehicle-incidents/", { status: status || undefined });
  const reload = () => { ov.reload(); list.reload(); };
  const c = ov.data?.counts;
  const rep = ov.data?.repeats;
  return (
    <>
      <PageHeader title={t("inc.title")} subtitle={t("inc.subtitle")} />
      <ErrorNotice error={ov.error ?? list.error} />
      <Notice kind="info">{ov.data?.note ?? t("inc.note")}</Notice>
      {c && <section className="card"><p style={{ margin: 0 }}>{t("inc.summary", { open: c.open, serious: c.serious_open, closed: c.closed })}</p></section>}
      {rep && (rep.vehicles.length > 0 || rep.drivers.length > 0) && (
        <section className="card">
          <h2 style={{ marginTop: 0 }}>{t("inc.repeats", { days: rep.days, n: rep.minimum })}</h2>
          <ul className="plain">
            {rep.vehicles.map((v) => <li key={v.id}>{t("inc.repeatVehicle", { v: v.vehicle_id ?? "", plate: v.plate ?? "", n: v.count })}</li>)}
            {rep.drivers.map((d) => <li key={d.id}>{t("inc.repeatDriver", { name: d.full_name ?? "", n: d.count })}</li>)}
          </ul>
        </section>
      )}
      {can("vehicles.edit") && <Report onDone={reload} />}
      <section className="card">
        <Field label={t("inc.filter")}>
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">{t("inc.all")}</option>
            {(["reported", "assessed", "closed"] as const).map((s) => <option key={s} value={s}>{t(`inc.status.${s}` as Key)}</option>)}
          </select>
        </Field>
      </section>
      {list.loading && <Loading variant="table" />}
      {list.data && list.data.results.length === 0 && <EmptyState icon="check" title={t("inc.none")} hint={t("inc.noneHint")} />}
      {(list.data?.results ?? []).map((i) => (
        <section className="card" key={i.id}>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <strong>{i.vehicle.vehicle_id}</strong><span className="muted">{i.vehicle.plate} · {i.vehicle.unit}</span>
            <Chip tone="neutral">{t(`inc.kind.${i.kind}` as Key)}</Chip>
            <Chip tone={SEV[i.severity as keyof typeof SEV] ?? "neutral"}>{t(`inc.sev.${i.severity}` as Key)}</Chip>
            <Chip tone={STAT[i.status]}>{t(`inc.status.${i.status}` as Key)}</Chip>
            {i.injuries && <Chip tone="bad">{t("inc.injuries")}</Chip>}
          </div>
          <p style={{ margin: "8px 0 4px" }}>{i.description}</p>
          <p className="muted" style={{ margin: 0 }}>
            {formatDateTime(i.occurred_at, lang)}{i.location ? ` · ${i.location}` : ""}{i.driver ? ` · ${t("inc.driver")}: ${i.driver.full_name}` : ""} · {t("inc.reportedBy")} {i.reported_by}
          </p>
          {i.assessed_note && <p className="muted">{t("inc.assessment")} ({i.assessed_by}): {i.assessed_note}{i.maintenance ? ` · ${t("inc.linked")}` : ""}</p>}
          {i.closed_note && <p className="muted">{t("inc.closure")} ({i.closed_by}): {i.closed_note}</p>}
          {can("vehicles.edit") && i.status !== "closed" && <Steps incident={i} onDone={reload} />}
        </section>
      ))}
    </>
  );
}

function Steps({ incident, onDone }: { incident: Incident; onDone: () => void }) {
  const { t, lang } = useI18n();
  const [mode, setMode] = useState<"" | "assess" | "close">("");
  const [note, setNote] = useState("");
  const [maint, setMaint] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const ms = useFetch<{ results: Maint[] }>(mode === "assess" ? `/vehicles/${incident.vehicle.id}/maintenance/` : null);
  async function go() {
    setBusy(true); setError(null);
    try {
      await api(`/vehicle-incidents/${incident.id}/${mode}/`, { method: "POST", body: mode === "assess" ? { note, maintenance: maint || undefined } : { note } });
      setMode(""); setNote(""); setMaint(""); onDone();
    } catch (e) { setError(e); } finally { setBusy(false); }
  }
  if (!mode) {
    return (
      <div style={{ display: "flex", gap: 8 }}>
        {incident.status === "reported" && <button type="button" className="secondary" onClick={() => setMode("assess")}>{t("inc.assess")}</button>}
        <button type="button" className="secondary" onClick={() => setMode("close")}>{t("inc.close")}</button>
      </div>
    );
  }
  return (
    <div>
      <ErrorNotice error={error} />
      <Field label={t(mode === "assess" ? "inc.assessment" : "inc.closure")}><textarea value={note} maxLength={1000} rows={3} onChange={(e) => setNote(e.target.value)} /></Field>
      {mode === "assess" && (
        <Field label={t("inc.linkMaint")}>
          <select value={maint} onChange={(e) => setMaint(e.target.value)}>
            <option value="">{t("inc.noMaint")}</option>
            {(ms.data?.results ?? []).map((m) => <option key={m.id} value={m.id}>{formatDay(m.performed_on, lang)} · {m.kind}{m.reported_issue ? ` · ${m.reported_issue.slice(0, 50)}` : ""}</option>)}
          </select>
        </Field>
      )}
      <div style={{ display: "flex", gap: 8 }}>
        <button type="button" disabled={busy || !note.trim()} onClick={() => void go()}>{t(mode === "assess" ? "inc.assess" : "inc.close")}</button>
        <button type="button" className="secondary" onClick={() => setMode("")}>{t("common.cancel")}</button>
      </div>
    </div>
  );
}

function Report({ onDone }: { onDone: () => void }) {
  const { t } = useI18n();
  const { me } = useAuth();
  const [q, setQ] = useState("");
  const [veh, setVeh] = useState<Veh | null>(null);
  const [dq, setDq] = useState("");
  const [driver, setDriver] = useState<Person | null>(null);
  const blank = { kind: "accident", severity: "minor", description: "", location: "", injuries: false, occurred_at: nowLocal() };
  const [f, setF] = useState(blank);
  const [error, setError] = useState<unknown>(null);
  const [state, setState] = useState<"" | "saved" | "queued">("");
  const [busy, setBusy] = useState(false);
  const vs = useFetch<{ results: Veh[] }>(q.length >= 2 && !veh ? "/vehicles/" : null, { q });
  const ps = useFetch<{ results: Person[] }>(dq.length >= 2 && !driver ? "/vehicles/people/" : null, { q: dq });

  async function submit(e: React.FormEvent) {
    e.preventDefault(); setError(null); setState(""); setBusy(true);
    try {
      // the identifier is made here, once, so a report that is sent twice is stored once
      const client_id = crypto.randomUUID();
      const r = await sendOrQueue(me?.username ?? "", { kind: "incident", label: t("off.label.incident", { v: veh?.vehicle_id ?? "" }), path: "/vehicle-incidents/report/",
        body: { client_id, vehicle: veh?.id, driver: driver?.id, ...f, occurred_at: new Date(f.occurred_at).toISOString() } });
      setState(r.queued ? "queued" : "saved");
      setVeh(null); setQ(""); setDriver(null); setDq(""); setF({ ...blank, occurred_at: nowLocal() });
      if (!r.queued) onDone();
    } catch (err) { setError(err); } finally { setBusy(false); }
  }
  return (
    <form className="card" onSubmit={(e) => void submit(e)}>
      <h2 style={{ marginTop: 0 }}>{t("inc.report")}</h2>
      <ErrorNotice error={error} />
      {state === "queued" && <Notice kind="warn">{t("off.queuedIncident")}</Notice>}
      {state === "saved" && <Chip tone="ok">{t("inc.saved")}</Chip>}
      <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "end" }}>
        <Field label={t("inc.vehicle")}>
          {veh ? <span><strong>{veh.vehicle_id}</strong> {veh.plate} <button type="button" className="secondary" onClick={() => setVeh(null)}>×</button></span>
            : <input value={q} onChange={(e) => setQ(e.target.value)} />}
        </Field>
        <Field label={t("inc.driverOpt")}>
          {driver ? <span><strong>{driver.full_name}</strong> <button type="button" className="secondary" onClick={() => setDriver(null)}>×</button></span>
            : <input value={dq} onChange={(e) => setDq(e.target.value)} />}
        </Field>
        <Field label={t("inc.when")}><input type="datetime-local" value={f.occurred_at} max={nowLocal()} onChange={(e) => setF({ ...f, occurred_at: e.target.value })} required /></Field>
        <Field label={t("inc.kindLabel")}>
          <select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{KINDS.map((k) => <option key={k} value={k}>{t(`inc.kind.${k}` as Key)}</option>)}</select>
        </Field>
        <Field label={t("inc.sevLabel")}>
          <select value={f.severity} onChange={(e) => setF({ ...f, severity: e.target.value })}>{SEVS.map((k) => <option key={k} value={k}>{t(`inc.sev.${k}` as Key)}</option>)}</select>
        </Field>
        <Field label={t("inc.location")}><input value={f.location} maxLength={200} onChange={(e) => setF({ ...f, location: e.target.value })} /></Field>
        <label style={{ display: "flex", gap: 6, alignItems: "center" }}><input type="checkbox" checked={f.injuries} onChange={(e) => setF({ ...f, injuries: e.target.checked })} />{t("inc.injuries")}</label>
      </div>
      <Field label={t("inc.what")}><textarea value={f.description} maxLength={1000} rows={3} required onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
      {!veh && (vs.data?.results ?? []).length > 0 && <ul className="plain">{vs.data!.results.slice(0, 8).map((v) => <li key={v.id}><button type="button" className="secondary" onClick={() => setVeh(v)}>{v.vehicle_id} · {v.plate}</button></li>)}</ul>}
      {!driver && (ps.data?.results ?? []).length > 0 && <ul className="plain">{ps.data!.results.map((p) => <li key={p.id}><button type="button" className="secondary" onClick={() => setDriver(p)}>{p.full_name}{p.service_number ? ` · ${p.service_number}` : ""}</button></li>)}</ul>}
      <button type="submit" disabled={busy || !veh || !f.description.trim()}>{t("inc.send")}</button>
    </form>
  );
}
