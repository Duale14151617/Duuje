import { useState } from "react";
import { api } from "../api/client";
import { useFetch } from "../api/useFetch";
import { useAuth } from "../auth/AuthContext";
import { Chip, EmptyState, ErrorNotice, Field, Loading, Notice, PageHeader } from "../components/ui";
import { UnitPicker } from "../components/UnitPicker";
import { useI18n, type Key } from "../i18n";
import { formatDay } from "../lib/format";

interface Reason { code: string; level: "high" | "review" | "info"; detail: Record<string, number | string> }
interface Row {
  id: string; vehicle_id: string; plate: string; make: string; model: string; unit: string; category_name: string;
  state: "overdue" | "due_soon" | "unknown" | "in_workshop" | "ok"; reasons: Reason[]; odometer: number | null;
  last_service: { date: string; odometer: number | null } | null; next_due_date: string | null; km_since_service: number | null;
  interval?: { every_km: number; every_months: number; source: "default" | "category" | "custom" };
}
interface Result {
  params: { every_km: number; every_months: number; warn_km: number; warn_days: number; open_days: number }; note: string;
  summary: { vehicles: number; overdue: number; due_soon: number; unknown: number; in_workshop: number; ok: number; long_in_workshop: number };
  vehicles: Row[];
}
interface RuleCat { id: string; code: string; name_en: string; name_so: string; every_km: number; every_months: number }
const STATE_TONE = { overdue: "bad", due_soon: "warn", unknown: "neutral", in_workshop: "info", ok: "ok" } as const;

/** Service reminders by distance and by date, from the maintenance records and the odometer readings already kept. */
function Intervals({ onSaved }: { onSaved: () => void }) {
  const { t, lang } = useI18n();
  const rules = useFetch<{ defaults: { every_km: number; every_months: number }; categories: RuleCat[] }>("/vehicle-insights/service-rules/");
  const [edit, setEdit] = useState<Record<string, { km: string; months: string }>>({});
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState("");
  async function save(c: RuleCat) {
    const e = edit[c.id] ?? { km: String(c.every_km), months: String(c.every_months) };
    setError(null); setSaved("");
    try {
      await api("/vehicle-insights/service-rules/set/", { method: "POST", body: { category: c.id, every_km: Number(e.km || 0), every_months: Number(e.months || 0) } });
      setSaved(c.id); rules.reload(); onSaved();
    } catch (err) { setError(err); }
  }
  return (
    <section className="card" aria-label={t("svc.byCategory")}>
      <h2>{t("svc.byCategory")}</h2>
      <p className="muted">{t("svc.byCategoryHint", { km: rules.data?.defaults.every_km ?? "", months: rules.data?.defaults.every_months ?? "" })}</p>
      <ErrorNotice error={error ?? rules.error} />
      {rules.loading && <Loading variant="table" />}
      {(rules.data?.categories ?? []).map((c) => {
        const e = edit[c.id] ?? { km: String(c.every_km || ""), months: String(c.every_months || "") };
        return (
          <div key={c.id} style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "end", marginBottom: 8 }}>
            <strong style={{ minWidth: 160 }}>{lang === "so" && c.name_so ? c.name_so : c.name_en}</strong>
            <Field label={t("svc.kmShort")}><input type="number" min={0} max={200000} value={e.km} placeholder={t("svc.useDefault")} onChange={(x) => setEdit({ ...edit, [c.id]: { ...e, km: x.target.value } })} /></Field>
            <Field label={t("svc.monthsShort")}><input type="number" min={0} max={60} value={e.months} placeholder={t("svc.useDefault")} onChange={(x) => setEdit({ ...edit, [c.id]: { ...e, months: x.target.value } })} /></Field>
            <button type="button" onClick={() => void save(c)}>{t("svc.saveRule")}</button>
            {saved === c.id && <Chip tone="ok">{t("svc.saved")}</Chip>}
          </div>
        );
      })}
    </section>
  );
}

export function ServiceDue() {
  const { can } = useAuth();
  const [showRules, setShowRules] = useState(false);
  const { t, lang } = useI18n();
  const [unit, setUnit] = useState("");
  const [km, setKm] = useState("");
  const [months, setMonths] = useState("");
  const [all, setAll] = useState(false);
  const res = useFetch<Result>("/vehicle-insights/service-due/", { org_unit: unit || undefined, every_km: km || undefined, every_months: months || undefined });
  const rows = (res.data?.vehicles ?? []).filter((r) => all || r.state !== "ok");
  const s = res.data?.summary;
  const reasonText = (r: Reason) => t(`svc.reason.${r.code}` as Key, Object.fromEntries(Object.entries(r.detail).map(([k, v]) => [k, String(v)])));

  return (
    <>
      <PageHeader title={t("svc.title")} subtitle={t("svc.subtitle")}
        actions={can("vehicles.configure") ? <button type="button" className="secondary" onClick={() => setShowRules(!showRules)}>{t("svc.byCategory")}</button> : undefined} />
      {showRules && can("vehicles.configure") && <Intervals onSaved={res.reload} />}
      <ErrorNotice error={res.error} />
      <Notice kind="info">{res.data?.note ?? t("svc.note")}</Notice>
      <section className="card" aria-label={t("svc.rules")}>
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "end" }}>
          <UnitPicker label={t("svc.unit")} value={unit} onChange={setUnit} />
          <Field label={t("svc.everyKm", { n: res.data?.params.every_km ?? "" })}><input type="number" min={0} max={200000} value={km} placeholder={String(res.data?.params.every_km ?? "")} onChange={(e) => setKm(e.target.value)} /></Field>
          <Field label={t("svc.everyMonths", { n: res.data?.params.every_months ?? "" })}><input type="number" min={0} max={60} value={months} placeholder={String(res.data?.params.every_months ?? "")} onChange={(e) => setMonths(e.target.value)} /></Field>
          <label style={{ display: "flex", gap: 6, alignItems: "center" }}><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />{t("svc.showAll")}</label>
        </div>
        {s && <p className="muted">{t("svc.summary", { overdue: s.overdue, soon: s.due_soon, unknown: s.unknown, shop: s.in_workshop, n: s.vehicles })}</p>}
      </section>
      {res.loading && <Loading variant="table" />}
      {res.data && rows.length === 0 && <EmptyState icon="check" title={t("svc.none")} hint={t("svc.noneHint")} />}
      {rows.length > 0 && (
        <section className="card" style={{ overflowX: "auto" }}>
          <table className="table">
            <caption className="sr-only">{t("svc.title")}</caption>
            <thead><tr><th>{t("svc.col.vehicle")}</th><th>{t("svc.col.state")}</th><th>{t("svc.col.last")}</th><th>{t("svc.col.next")}</th><th>{t("svc.col.km")}</th><th>{t("svc.col.why")}</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td><strong>{r.vehicle_id}</strong><br /><span className="muted">{r.plate}{r.unit ? ` · ${r.unit}` : ""}</span></td>
                  <td><Chip tone={STATE_TONE[r.state]}>{t(`svc.state.${r.state}` as Key)}</Chip></td>
                  <td>{r.last_service ? formatDay(r.last_service.date, lang) : "–"}</td>
                  <td>{r.next_due_date ? formatDay(r.next_due_date, lang) : "–"}</td>
                  <td>{r.km_since_service === null ? "–" : r.km_since_service.toLocaleString()}{r.interval && <><br /><span className="muted">{t("svc.interval", { km: r.interval.every_km, months: r.interval.every_months })} · {t(`svc.src.${r.interval.source}` as Key)}</span></>}</td>
                  <td>{r.reasons.filter((x) => x.level !== "info").map((x) => <div key={x.code}>{reasonText(x)}</div>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      <p className="muted"><a href="/due-soon">{t("svc.dueSoonLink")}</a></p>
    </>
  );
}
