import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useFetch } from "../api/useFetch";
import { Chip, EmptyState, ErrorNotice, Loading, PageHeader } from "../components/ui";
import { UnitPicker } from "../components/UnitPicker";
import { useI18n, type Key } from "../i18n";
import { formatDateTime } from "../lib/format";

interface Sections {
  attendance: { serving: number; present: number; absent: number; on_leave: number; not_recorded: number } | null;
  due: { kind: string; count: number; link: string }[];
  vehicles: { service: { overdue: number; due_soon: number }; drivers: { flagged: number }; incidents?: { open: number; serious_open: number } } | null;
  people: {
    qualifications?: { expired: number; revoked: number; missing: number; expiring: number };
    service_end?: { overdue: number; soon: number; items_open: number };
    record_quality?: { with_issues: number };
  } | null;
  recalls: { id: string; body: string; replied: number; total: number; unaccounted: number }[] | null;
}
interface Morning { unit: { code: string; name_en: string; name_so: string }; as_of: string; attention: number; sections: Sections }

function Line({ label, n, tone, to }: { label: string; n: number; tone?: "bad" | "warn"; to?: string }) {
  const { t } = useI18n();
  if (!n) return null;
  return <p style={{ margin: "4px 0" }}><Chip tone={tone ?? "warn"}>{n}</Chip> {label} {to && <Link to={to}>{t("mor.open")}</Link>}</p>;
}
function Card({ title, children }: { title: string; children: ReactNode }) {
  return <section className="card"><h2 style={{ marginTop: 0 }}>{title}</h2>{children}</section>;
}

/** The commander's morning page: one unit, one screen. Every figure comes from the same rules as its own page; names are one click away. */
export function MorningPage() {
  const { t, lang } = useI18n();
  const [unit, setUnit] = useState("");
  const res = useFetch<Morning>("/morning/", { org_unit: unit || undefined });
  const d = res.data;
  const s = d?.sections;
  const q = s?.people?.qualifications, e = s?.people?.service_end, rq = s?.people?.record_quality;

  return (
    <>
      <PageHeader title={t("mor.title")} subtitle={t("mor.subtitle")} />
      <section className="card">
        <UnitPicker label={t("mor.unit")} value={unit} onChange={setUnit} />
        {d && <p className="muted">{lang === "so" && d.unit.name_so ? d.unit.name_so : d.unit.name_en} · {t("mor.asOf", { at: formatDateTime(d.as_of, lang) })}</p>}
      </section>
      <ErrorNotice error={res.error} />
      {res.loading && <Loading variant="cards" />}
      {d && (d.attention === 0
        ? <EmptyState icon="check" title={t("mor.quiet")} hint={t("mor.quietHint")} />
        : <p><Chip tone="warn">{t("mor.attention", { n: d.attention })}</Chip></p>)}
      {s?.attendance && (
        <Card title={t("mor.attendance")}>
          <p style={{ margin: 0 }}>
            <Chip tone="neutral">{t("mor.serving")}: {s.attendance.serving}</Chip> <Chip tone="ok">{t("mor.present")}: {s.attendance.present}</Chip>{" "}
            <Chip tone="bad">{t("mor.absent")}: {s.attendance.absent}</Chip> <Chip tone="info">{t("mor.onLeave")}: {s.attendance.on_leave}</Chip>{" "}
            {s.attendance.not_recorded > 0 && <Chip tone="warn">{t("mor.notRecorded")}: {s.attendance.not_recorded}</Chip>}
          </p>
        </Card>
      )}
      {(s?.due ?? []).length > 0 && (
        <Card title={t("mor.due")}>
          {s!.due.map((g) => <Line key={g.kind} label={t(`mor.due.${g.kind}` as Key)} n={g.count} to={g.link} />)}
        </Card>
      )}
      {s?.vehicles && (s.vehicles.service.overdue + s.vehicles.service.due_soon + s.vehicles.drivers.flagged + (s.vehicles.incidents?.open ?? 0)) > 0 && (
        <Card title={t("mor.vehicles")}>
          <Line label={t("mor.svcOverdue")} n={s.vehicles.service.overdue} tone="bad" to="/service-due" />
          <Line label={t("mor.svcSoon")} n={s.vehicles.service.due_soon} to="/service-due" />
          <Line label={t("mor.driversFlagged")} n={s.vehicles.drivers.flagged} tone="bad" to="/driver-auth" />
          <Line label={t("mor.incidentsOpen")} n={s.vehicles.incidents?.open ?? 0} tone={(s.vehicles.incidents?.serious_open ?? 0) > 0 ? "bad" : undefined} to="/incidents" />
        </Card>
      )}
      {s?.people && ((q ? q.expired + q.revoked + q.missing + q.expiring : 0) + (e ? e.overdue + e.soon + e.items_open : 0) + (rq?.with_issues ?? 0)) > 0 && (
        <Card title={t("mor.people")}>
          {q && <>
            <Line label={t("mor.qualLapsed")} n={q.expired + q.revoked} tone="bad" to="/qualifications" />
            <Line label={t("mor.qualMissing")} n={q.missing} to="/qualifications" />
            <Line label={t("mor.qualSoon")} n={q.expiring} to="/qualifications" /></>}
          {e && <>
            <Line label={t("mor.endOverdue")} n={e.overdue} tone="bad" to="/service-end" />
            <Line label={t("mor.endSoon")} n={e.soon} to="/service-end" />
            <Line label={t("mor.endItems")} n={e.items_open} to="/service-end" /></>}
          {rq && <Line label={t("mor.recordIssues")} n={rq.with_issues} to="/data-quality" />}
        </Card>
      )}
      {(s?.recalls ?? []).length > 0 && (
        <Card title={t("mor.recalls")}>
          {s!.recalls!.map((r) => <p key={r.id} style={{ margin: "4px 0" }}><Chip tone={r.unaccounted ? "warn" : "ok"}>{r.replied}/{r.total}</Chip> {t("mor.recallLine", { body: r.body, replied: r.replied, total: r.total })} <Link to="/sms">{t("mor.open")}</Link></p>)}
        </Card>
      )}
    </>
  );
}
