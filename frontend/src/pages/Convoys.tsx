import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { Page } from "../api/types";
import { useFetch } from "../api/useFetch";
import { useAuth } from "../auth/AuthContext";
import { Chip, EmptyState, ErrorNotice, Field, Loading, Notice, PageHeader } from "../components/ui";
import { UnitPicker } from "../components/UnitPicker";
import { useI18n, type Key } from "../i18n";
import { formatDateTime } from "../lib/format";

interface VehicleB { id: string; vehicle_id: string; plate: string; make?: string; model?: string }
interface Alert { id: string; kind: string; vehicle: VehicleB; opened_at: string; closed_at?: string | null; detail?: Record<string, unknown> }
interface Member {
  vehicle: VehicleB; order: number; is_lead: boolean; never_reported: boolean; silent_minutes: number | null;
  straggler_km: number | null; stopped_minutes: number | null; last: { age_minutes: number; at: string } | null;
}
interface Convoy {
  id: string; name: string; state: "planned" | "active" | "ended"; org_unit: { code: string; name_en: string }; members: number;
  max_gap_km: string; max_stop_minutes: number; max_silence_minutes: number; open_alerts: Alert[]; started_at: string | null; version: number;
  member_status?: Member[]; recent_alerts?: Alert[];
}
const KIND: Record<string, Key> = { silent: "convoy.kind.silent", straggler: "convoy.kind.straggler", stopped: "convoy.kind.stopped" };

/** Groups of vehicles that travel together. Alerts when one falls behind, stops too long or goes quiet. */
export function Convoys() {
  const { t, lang } = useI18n();
  const { can } = useAuth();
  const canEdit = can("vehicles.edit");
  const list = useFetch<Page<Convoy>>("/convoys/");
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const detail = useFetch<Convoy>(open ? `/convoys/${open}/` : null);
  const [creating, setCreating] = useState(false);

  async function act(id: string, action: "start" | "end") {
    setError(null);
    try { await api(`/convoys/${id}/${action}/`, { method: "POST", body: {} }); list.reload(); detail.reload(); } catch (e) { setError(e); }
  }
  async function drop(id: string, vehicle: string) {
    setError(null);
    try { await api(`/convoys/${id}/vehicles/remove/`, { method: "POST", body: { vehicle } }); list.reload(); detail.reload(); } catch (e) { setError(e); }
  }

  return (
    <>
      <PageHeader title={t("convoy.title")} subtitle={t("convoy.subtitle")}
        actions={canEdit ? <button type="button" onClick={() => setCreating(!creating)}>{t("convoy.new")}</button> : undefined} />
      <ErrorNotice error={error ?? list.error} />
      {creating && canEdit && <NewConvoy onDone={() => { setCreating(false); list.reload(); }} />}
      {list.loading && <Loading variant="table" />}
      {list.data && list.data.results.length === 0 && <EmptyState icon="inbox" title={t("convoy.none")} hint={t("convoy.noneHint")} />}
      {list.data?.results.map((c) => (
        <section className="card" key={c.id} aria-label={c.name}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <h2 style={{ margin: 0 }}>{c.name}</h2>
            <span><Chip tone={c.state === "active" ? "ok" : "neutral"}>{t(`convoy.state.${c.state}` as Key)}</Chip>{" "}
              {c.open_alerts.length > 0 && <Chip tone="bad">{t("convoy.alerts", { n: c.open_alerts.length })}</Chip>}</span>
          </div>
          <p className="muted">{c.org_unit.code} · {t("convoy.vehicles", { n: c.members })} · {t("convoy.rules", { gap: c.max_gap_km, stop: c.max_stop_minutes, silent: c.max_silence_minutes })}</p>
          {c.open_alerts.map((a) => (
            <Notice key={a.id} kind="warn">{t(KIND[a.kind] ?? "convoy.kind.silent", { vehicle: a.vehicle.vehicle_id })} · {formatDateTime(a.opened_at, lang)}</Notice>
          ))}
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button type="button" className="secondary" onClick={() => setOpen(open === c.id ? null : c.id)}>{open === c.id ? t("convoy.hide") : t("convoy.show")}</button>
            {canEdit && c.state === "planned" && <button type="button" onClick={() => void act(c.id, "start")}>{t("convoy.start")}</button>}
            {canEdit && c.state === "active" && <button type="button" className="secondary" onClick={() => void act(c.id, "end")}>{t("convoy.end")}</button>}
          </div>
          {open === c.id && detail.data && detail.data.id === c.id && (
            <div style={{ overflowX: "auto", marginTop: 12 }}>
              <table className="table">
                <thead><tr><th>{t("convoy.col.vehicle")}</th><th>{t("convoy.col.seen")}</th><th>{t("convoy.col.gap")}</th><th>{t("convoy.col.stopped")}</th><th /></tr></thead>
                <tbody>
                  {(detail.data.member_status ?? []).map((m) => (
                    <tr key={m.vehicle.id}>
                      <td>{m.vehicle.vehicle_id} · {m.vehicle.plate}{m.is_lead && <> <Chip tone="info">{t("convoy.lead")}</Chip></>}</td>
                      <td>{m.never_reported ? t("convoy.never") : m.last ? t("convoy.minAgo", { n: m.last.age_minutes }) : "–"}</td>
                      <td>{m.straggler_km === null || m.straggler_km === undefined ? "–" : `${m.straggler_km} km`}</td>
                      <td>{m.stopped_minutes ? t("convoy.minutes", { n: m.stopped_minutes }) : "–"}</td>
                      <td>{canEdit && c.state !== "ended" && <button type="button" className="secondary" onClick={() => void drop(c.id, m.vehicle.id)}>{t("convoy.remove")}</button>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ))}
    </>
  );
}

function NewConvoy({ onDone }: { onDone: () => void }) {
  const { t } = useI18n();
  const [name, setName] = useState("");
  const [unit, setUnit] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [error, setError] = useState<unknown>(null);
  const vehicles = useFetch<Page<VehicleB>>(unit ? "/vehicles/" : null, { org_unit: unit, page_size: 100 });
  async function submit(e: FormEvent) {
    e.preventDefault(); setError(null);
    try { await api("/convoys/", { method: "POST", body: { name, org_unit: unit, vehicles: picked, lead_vehicle: picked[0] } }); onDone(); } catch (err) { setError(err); }
  }
  const toggle = (id: string) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));
  return (
    <form className="card" onSubmit={(e) => void submit(e)}>
      <ErrorNotice error={error} />
      <Field label={t("convoy.name")}><input value={name} maxLength={100} required onChange={(e) => setName(e.target.value)} /></Field>
      <UnitPicker label={t("convoy.unit")} value={unit} onChange={(id) => { setUnit(id); setPicked([]); }} required />
      {unit && <fieldset><legend>{t("convoy.pick")}</legend>
        {(vehicles.data?.results ?? []).map((v) => (
          <label key={v.id} style={{ display: "block" }}><input type="checkbox" checked={picked.includes(v.id)} onChange={() => toggle(v.id)} /> {v.vehicle_id} · {v.plate}</label>
        ))}
        <p className="muted">{t("convoy.leadHint")}</p>
      </fieldset>}
      <button type="submit" disabled={!name || !unit || picked.length < 2}>{t("convoy.create")}</button>
    </form>
  );
}
