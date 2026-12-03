import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import { useFetch } from "../api/useFetch";
import { useAuth } from "../auth/AuthContext";
import { Chip, EmptyState, ErrorNotice, Field, Loading, Notice } from "./ui";
import { UnitPicker } from "./UnitPicker";
import { useI18n, type Key } from "../i18n";
import { formatDateTime } from "../lib/format";

type PState = "replied" | "awaiting" | "failed" | "no_phone";
interface Summary { replied: number; awaiting: number; failed: number; no_phone: number; total: number; unaccounted: number }
interface Recall {
  id: string; org_unit: { code: string; name_en: string; name_so: string }; body: string; code: string; created_at: string; created_by: string;
  closed_at: string | null; summary: Summary;
}
interface Detail extends Recall { people: { id: string; personnel: { full_name: string; service_number: string }; state: PState }[] }
const TONE = { replied: "ok", awaiting: "warn", failed: "bad", no_phone: "neutral" } as const;
const LABEL = { replied: "rcl.replied", awaiting: "rcl.awaiting", failed: "rcl.failed", no_phone: "rcl.noPhone" } as const;

/** Send a recall to a unit by SMS and see who has answered. Nothing leaves the server unless outgoing SMS is set up. */
export function SmsRecalls() {
  const { t, lang } = useI18n();
  const { can } = useAuth();
  const canManage = can("sms.manage");
  const list = useFetch<{ ready: boolean; max_people: number; results: Recall[] }>("/sms/recalls/");
  const [unit, setUnit] = useState("");
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const detail = useFetch<Detail>(open ? `/sms/${open}/recall/` : null);
  const name = (u: { name_en: string; name_so: string }) => (lang === "so" ? u.name_so || u.name_en : u.name_en);

  async function send(e: FormEvent) {
    e.preventDefault(); setError(null); setDone(false); setBusy(true);
    try { await api("/sms/recalls/send/", { method: "POST", body: { org_unit: unit, body } }); setBody(""); setDone(true); list.reload(); } catch (err) { setError(err); } finally { setBusy(false); }
  }
  async function act(id: string, what: "remind" | "close") {
    setError(null);
    try { await api(`/sms/${id}/recall/${what}/`, { method: "POST", body: {} }); list.reload(); if (open === id) detail.reload(); } catch (err) { setError(err); }
  }

  return (
    <section className="card" aria-label={t("rcl.title")}>
      <h2>{t("rcl.title")}</h2>
      <p className="muted">{t("rcl.hint")}</p>
      <Notice kind="info">{t("rcl.safety")}</Notice>
      <ErrorNotice error={error ?? list.error} />
      {list.data && !list.data.ready && <Notice kind="warn">{t("rcl.notReady")}</Notice>}
      {canManage && list.data?.ready && (
        <form onSubmit={(e) => void send(e)} style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "end", marginBottom: 12 }}>
          <UnitPicker label={t("rcl.unit")} value={unit} onChange={setUnit} />
          <Field label={t("rcl.body", { n: 110 })}><input value={body} maxLength={110} style={{ minWidth: 280 }} onChange={(e) => setBody(e.target.value)} /></Field>
          <button type="submit" disabled={busy || !unit || !body.trim()}>{busy ? t("rcl.sending") : t("rcl.send")}</button>
          {done && <Chip tone="ok">{t("rcl.sent")}</Chip>}
          <span className="muted">{t("rcl.max", { n: list.data.max_people })}</span>
        </form>
      )}
      {list.loading && <Loading variant="table" />}
      {list.data && list.data.results.length === 0 && <EmptyState compact icon="inbox" title={t("rcl.empty")} />}
      {(list.data?.results ?? []).map((r) => (
        <div key={r.id} style={{ borderTop: "1px solid var(--border, #ddd)", padding: "8px 0" }}>
          <p style={{ margin: 0 }}>
            <strong>{name(r.org_unit)}</strong> · “{r.body}” <Chip tone="info">{t("rcl.code", { code: r.code })}</Chip> {r.closed_at && <Chip tone="neutral">{t("rcl.closed")}</Chip>}
          </p>
          <p className="muted" style={{ margin: "2px 0" }}>{t("rcl.sentTo", { at: formatDateTime(r.created_at, lang), by: r.created_by })}</p>
          <p style={{ margin: "2px 0" }}>
            <Chip tone={r.summary.unaccounted === 0 ? "ok" : "warn"}>{t("rcl.of", { replied: r.summary.replied, total: r.summary.total })}</Chip>{" "}
            {r.summary.failed > 0 && <Chip tone="bad">{t("rcl.failed")}: {r.summary.failed}</Chip>}{" "}
            {r.summary.no_phone > 0 && <Chip tone="neutral">{t("rcl.noPhone")}: {r.summary.no_phone}</Chip>}
          </p>
          <button type="button" className="secondary" onClick={() => setOpen(open === r.id ? null : r.id)}>{open === r.id ? t("rcl.hide") : t("rcl.view")}</button>{" "}
          {canManage && !r.closed_at && <>
            <button type="button" className="secondary" onClick={() => void act(r.id, "remind")}>{t("rcl.remind")}</button>{" "}
            <button type="button" className="secondary" onClick={() => void act(r.id, "close")}>{t("rcl.close")}</button></>}
          {open === r.id && detail.data && (
            <ul className="plain" style={{ marginTop: 8 }}>
              {detail.data.people.map((p) => (
                <li key={p.id}><Chip tone={TONE[p.state]}>{t(LABEL[p.state] as Key)}</Chip> {p.personnel.full_name} <span className="muted">{p.personnel.service_number}</span></li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </section>
  );
}
