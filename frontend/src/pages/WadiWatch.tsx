import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import { useFetch } from "../api/useFetch";
import { useAuth } from "../auth/AuthContext";
import { Chip, EmptyState, ErrorNotice, Field, Loading, Notice, PageHeader } from "../components/ui";
import { useI18n } from "../i18n";
import { formatDateTime } from "../lib/format";

interface Season { mode: "auto" | "on" | "off"; active: boolean; rainy_months: number[]; note: string; this_month: number }
interface VehicleB { id: string; vehicle_id: string; plate: string }
interface Near { vehicle: VehicleB; watercourse: { name: string; kind: string }; distance_m: number | null; as_of: string }
interface Status { season: Season; lines: number; near: Near[] }
interface AlertRow { id: string; vehicle: VehicleB; watercourse: { name: string; kind: string }; occurred_at: string; distance_m: number }
interface Hit { id: string; name: string; kind: string; min_distance_m?: number; distance_m?: number }

const MONTHS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12];

/** Seasonal watercourses: the rainy-season switch, vehicles near a wadi right now, the alert history and a planned-route check. */
export function WadiWatch() {
  const { t, lang } = useI18n();
  const { can } = useAuth();
  const canSet = can("vehicles.configure");
  const status = useFetch<Status>("/wadis/status/");
  const alerts = useFetch<{ results: AlertRow[] }>("/wadis/alerts/");
  const [error, setError] = useState<unknown>(null);
  const [months, setMonths] = useState<number[] | null>(null);

  const season = status.data?.season;
  const shown = months ?? season?.rainy_months ?? [];

  async function setSeason(mode: "auto" | "on" | "off") {
    setError(null);
    try { await api("/wadis/season/set/", { method: "POST", body: { mode, rainy_months: shown } }); setMonths(null); status.reload(); } catch (e) { setError(e); }
  }

  return (
    <>
      <PageHeader title={t("wadi.title")} subtitle={t("wadi.subtitle")} />
      <ErrorNotice error={error ?? status.error} />
      {status.loading && <Loading variant="cards" />}
      {season && (
        <section className="card" aria-label={t("wadi.season")}>
          <h2>{t("wadi.season")} <Chip tone={season.active ? "warn" : "neutral"}>{season.active ? t("wadi.on") : t("wadi.off")}</Chip></h2>
          <p className="muted">{t("wadi.mode." + season.mode as "wadi.mode.auto")} · {t("wadi.lines", { n: status.data?.lines ?? 0 })}</p>
          {(status.data?.lines ?? 0) === 0 && <Notice kind="warn">{t("wadi.noLines")}</Notice>}
          <fieldset disabled={!canSet}>
            <legend>{t("wadi.months")}</legend>
            {MONTHS.map((m) => (
              <label key={m} style={{ marginInlineEnd: 10 }}>
                <input type="checkbox" checked={shown.includes(m)} onChange={() => setMonths(shown.includes(m) ? shown.filter((x) => x !== m) : [...shown, m].sort((a, b) => a - b))} />
                {" "}{new Date(2000, m - 1, 1).toLocaleDateString(lang === "so" ? "so" : "en", { month: "short" })}
              </label>
            ))}
          </fieldset>
          {canSet && (
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8 }}>
              <button type="button" className={season.mode === "auto" ? "" : "secondary"} onClick={() => void setSeason("auto")} disabled={shown.length === 0}>{t("wadi.mode.auto")}</button>
              <button type="button" className={season.mode === "on" ? "" : "secondary"} onClick={() => void setSeason("on")}>{t("wadi.mode.on")}</button>
              <button type="button" className={season.mode === "off" ? "" : "secondary"} onClick={() => void setSeason("off")}>{t("wadi.mode.off")}</button>
            </div>
          )}
        </section>
      )}

      <section className="card" aria-label={t("wadi.nearNow")}>
        <h2>{t("wadi.nearNow")}</h2>
        {status.data && !status.data.season.active && <p className="muted">{t("wadi.seasonOff")}</p>}
        {status.data && status.data.season.active && status.data.near.length === 0 && <EmptyState compact icon="check" title={t("wadi.noneNear")} />}
        {(status.data?.near ?? []).map((n) => (
          <p key={n.vehicle.id}><strong>{n.vehicle.vehicle_id}</strong> · {n.vehicle.plate} — {n.watercourse.name || t("wadi.unnamed")}
            {n.distance_m !== null && <> ({n.distance_m} m)</>} <span className="muted">{formatDateTime(n.as_of, lang)}</span></p>
        ))}
      </section>

      <RouteCheck />

      <section className="card" aria-label={t("wadi.history")}>
        <h2>{t("wadi.history")}</h2>
        {alerts.data && alerts.data.results.length === 0 && <p className="muted">{t("wadi.noAlerts")}</p>}
        {(alerts.data?.results ?? []).map((a) => (
          <p key={a.id}>{formatDateTime(a.occurred_at, lang)} · <strong>{a.vehicle.vehicle_id}</strong> — {a.watercourse.name || t("wadi.unnamed")} ({a.distance_m} m)</p>
        ))}
      </section>
    </>
  );
}

function RouteCheck() {
  const { t } = useI18n();
  const [text, setText] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [active, setActive] = useState(false);
  const [error, setError] = useState<unknown>(null);

  function parse(): number[][] {
    return text.split(/\n/).map((l) => l.split(/[ ,;]+/).filter(Boolean).map(Number)).filter((p) => p.length === 2 && p.every(Number.isFinite));
  }
  async function submit(e: FormEvent) {
    e.preventDefault(); setError(null); setHits(null);
    try {
      const r = await api<{ hits: Hit[]; season: { active: boolean } }>("/wadis/route-check/", { method: "POST", body: { points: parse() } });
      setHits(r.hits); setActive(r.season.active);
    } catch (err) { setError(err); }
  }
  return (
    <form className="card" onSubmit={(e) => void submit(e)} aria-label={t("wadi.route")}>
      <h2>{t("wadi.route")}</h2>
      <ErrorNotice error={error} />
      <Field label={t("wadi.routeHint")}><textarea rows={4} value={text} placeholder="8.4000, 49.0800" onChange={(e) => setText(e.target.value)} /></Field>
      <button type="submit" disabled={parse().length < 2}>{t("wadi.check")}</button>
      {hits && hits.length === 0 && <p>{t("wadi.routeClear")}</p>}
      {hits && hits.length > 0 && <>
        {!active && <p className="muted">{t("wadi.seasonOff")}</p>}
        <ol>{hits.map((h) => <li key={h.id}>{h.name || t("wadi.unnamed")}</li>)}</ol>
      </>}
    </form>
  );
}
