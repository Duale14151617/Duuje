import { useMemo, useState } from "react";
import { useFetch } from "../api/useFetch";
import { Chip, EmptyState, ErrorNotice, Field, Loading, Notice, PageHeader } from "../components/ui";
import { useI18n, type Key } from "../i18n";
import { formatDay } from "../lib/format";

interface Flag { code: string; level: "high" | "review"; detail: Record<string, number | string | string[]> }
interface Row {
  id: string; vehicle_id: string; plate: string; category: string; litres: number; km: number | null; source: string | null;
  l_per_100km: number | null; peer_median_l_per_100km: number | null; ratio: number | null; judged: boolean; flags: Flag[];
  gps_km: number | null; trip_km: number | null; odo_km: number | null;
}
interface Result {
  from: string; to: string; note: string; peers: Record<string, { vehicles: number; median_l_per_100km: number }>;
  summary: { vehicles: number; judged: number; flagged: number; high: number; litres: number; no_distance_data: number };
  vehicles: Row[];
}

const today = () => new Date().toISOString().slice(0, 10);
const daysAgo = (n: number) => new Date(Date.now() - n * 86400000).toISOString().slice(0, 10);
const FLAG_KEY: Record<string, Key> = {
  high_burn: "fuelchk.flag.high_burn", above_limit: "fuelchk.flag.above_limit",
  fuel_without_movement: "fuelchk.flag.fuel_without_movement", distances_disagree: "fuelchk.flag.distances_disagree",
};

/** Fuel issued against distance driven. A flag is a question for a person, never a finding. */
export function FuelCheck() {
  const { t, lang } = useI18n();
  const [from, setFrom] = useState(daysAgo(30));
  const [to, setTo] = useState(today());
  const [onlyFlagged, setOnlyFlagged] = useState(true);
  const res = useFetch<Result>("/vehicle-insights/fuel-check/", { from, to });
  const rows = useMemo(() => (res.data?.vehicles ?? []).filter((r) => !onlyFlagged || r.flags.length > 0), [res.data, onlyFlagged]);
  const num = (v: number | null | undefined, d = 1) => (v === null || v === undefined ? "–" : v.toFixed(d));

  return (
    <>
      <PageHeader title={t("fuelchk.title")} subtitle={t("fuelchk.subtitle")} />
      <ErrorNotice error={res.error} />
      <Notice kind="info">{res.data?.note ?? t("fuelchk.note")}</Notice>
      <section className="card" aria-label={t("fuelchk.title")}>
        <div className="row" style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "end" }}>
          <Field label={t("fuelchk.from")}><input type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} /></Field>
          <Field label={t("fuelchk.to")}><input type="date" value={to} min={from} max={today()} onChange={(e) => setTo(e.target.value)} /></Field>
          <label style={{ display: "flex", gap: 6, alignItems: "center" }}>
            <input type="checkbox" checked={onlyFlagged} onChange={(e) => setOnlyFlagged(e.target.checked)} />{t("fuelchk.onlyFlagged")}
          </label>
        </div>
        {res.data && (
          <p className="muted">
            {t("fuelchk.summary", { n: res.data.summary.vehicles, judged: res.data.summary.judged, flagged: res.data.summary.flagged, high: res.data.summary.high })}
            {" · "}{formatDay(res.data.from, lang)} – {formatDay(res.data.to, lang)}
          </p>
        )}
      </section>
      {res.loading && <Loading variant="table" />}
      {!res.loading && res.data && rows.length === 0 && <EmptyState icon="check" title={t("fuelchk.none")} hint={t("fuelchk.noneHint")} />}
      {rows.length > 0 && (
        <section className="card" style={{ overflowX: "auto" }}>
          <table className="table">
            <caption className="sr-only">{t("fuelchk.title")}</caption>
            <thead><tr>
              <th>{t("fuelchk.col.vehicle")}</th><th>{t("fuelchk.col.litres")}</th><th>{t("fuelchk.col.km")}</th>
              <th>{t("fuelchk.col.l100")}</th><th>{t("fuelchk.col.median")}</th><th>{t("fuelchk.col.flags")}</th>
            </tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td><strong>{r.vehicle_id}</strong><br /><span className="muted">{r.plate}{r.category ? ` · ${r.category}` : ""}</span></td>
                  <td>{num(r.litres)}</td>
                  <td>{num(r.km)}{r.source ? <><br /><span className="muted">{t("fuelchk.source." + r.source as Key)}</span></> : null}</td>
                  <td>{num(r.l_per_100km)}</td>
                  <td>{num(r.peer_median_l_per_100km)}{r.ratio ? <><br /><span className="muted">×{r.ratio}</span></> : null}</td>
                  <td>
                    {r.flags.length === 0 && <span className="muted">{r.judged ? t("fuelchk.ok") : t("fuelchk.cannotJudge")}</span>}
                    {r.flags.map((f) => <div key={f.code}><Chip tone={f.level === "high" ? "bad" : "warn"}>{t(FLAG_KEY[f.code] ?? "fuelchk.flag.high_burn")}</Chip></div>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </>
  );
}
