import { useState } from "react";
import { Link } from "react-router-dom";
import { useFetch } from "../api/useFetch";
import { Chip, EmptyState, ErrorNotice, Loading, Notice, PageHeader } from "../components/ui";
import { UnitPicker } from "../components/UnitPicker";
import { useI18n, type Key } from "../i18n";

interface Person { id: string; full_name: string; service_number: string; unit: string; status: string; detail: Record<string, number | string> }
interface Check { code: string; level: "high" | "review" | "info"; count: number; people: Person[]; truncated: boolean }
interface Result {
  note: string; limited: boolean;
  summary: { people: number; serving: number; with_issues: number; complete_pct: number; high: number };
  checks: Check[]; units: { unit: string; unit_name: string; people: number; with_issues: number; complete_pct: number }[];
}
const TONE = { high: "bad", review: "warn", info: "neutral" } as const;

/** Which personnel records are incomplete, look duplicated, or still have an open login after the person left service. */
export function DataQuality() {
  const { t } = useI18n();
  const [unit, setUnit] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const res = useFetch<Result>("/data-quality/report/", { org_unit: unit || undefined });
  const s = res.data?.summary;

  return (
    <>
      <PageHeader title={t("dq.title")} subtitle={t("dq.subtitle")} />
      <ErrorNotice error={res.error} />
      <Notice kind="info">{res.data?.note ?? t("dq.note")}</Notice>
      <section className="card"><UnitPicker label={t("dq.unit")} value={unit} onChange={setUnit} /></section>
      {res.loading && <Loading variant="cards" />}
      {res.data?.limited && <Notice kind="warn">{t("dq.limited")}</Notice>}
      {s && (
        <section className="card" aria-label={t("dq.summaryTitle")}>
          <h2 style={{ marginTop: 0 }}>{t("dq.complete", { pct: s.complete_pct })}</h2>
          <p className="muted">{t("dq.summary", { people: s.people, serving: s.serving, issues: s.with_issues })}</p>
          {s.high > 0 && <Notice kind="warn">{t("dq.loginWarn", { n: s.high })}</Notice>}
        </section>
      )}
      {res.data && s?.people === 0 && <EmptyState icon="inbox" title={t("dq.empty")} />}
      {(res.data?.checks ?? []).filter((c) => c.count > 0).map((c) => (
        <section className="card" key={c.code} aria-label={t(`dq.check.${c.code}` as Key)}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <strong>{t(`dq.check.${c.code}` as Key)}</strong>
            <span><Chip tone={TONE[c.level]}>{c.count}</Chip>{" "}
              <button type="button" className="secondary" onClick={() => setOpen(open === c.code ? null : c.code)}>{open === c.code ? t("dq.hide") : t("dq.show")}</button></span>
          </div>
          <p className="muted">{t(`dq.why.${c.code}` as Key)}</p>
          {open === c.code && (
            <>
              <ul>
                {c.people.map((p) => (
                  <li key={p.id}><Link to={`/personnel/${p.id}`}>{p.full_name}</Link>{p.service_number ? ` · ${p.service_number}` : ""} <span className="muted">{p.unit}</span></li>
                ))}
              </ul>
              {c.truncated && <p className="muted">{t("dq.truncated", { n: c.people.length, total: c.count })}</p>}
            </>
          )}
        </section>
      ))}
      {res.data && res.data.units.some((u) => u.with_issues > 0) && (
        <section className="card" style={{ overflowX: "auto" }}>
          <h2 style={{ marginTop: 0 }}>{t("dq.units")}</h2>
          <table className="table">
            <thead><tr><th>{t("dq.col.unit")}</th><th>{t("dq.col.people")}</th><th>{t("dq.col.issues")}</th><th>{t("dq.col.complete")}</th></tr></thead>
            <tbody>
              {res.data.units.filter((u) => u.with_issues > 0).slice(0, 25).map((u) => (
                <tr key={u.unit}><td>{u.unit_name || u.unit}</td><td>{u.people}</td><td>{u.with_issues}</td><td>{u.complete_pct}%</td></tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </>
  );
}
