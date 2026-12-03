import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import { useFetch } from "../api/useFetch";
import { useAuth } from "../auth/AuthContext";
import { Chip, EmptyState, ErrorNotice, Field, Loading, Notice, PageHeader } from "../components/ui";
import { SmsRecalls } from "../components/SmsRecalls";
import { UnitPicker } from "../components/UnitPicker";
import { useI18n } from "../i18n";
import { formatDateTime } from "../lib/format";

interface Unit { id?: string; code: string; name_en: string; name_so: string }
interface Sender { id: string; phone: string; label: string; active: boolean; version: number; org_unit?: Unit }
interface Strength {
  date: string; note?: string;
  reported: { org_unit: Unit; present: number; absent: number; on_leave: number; on_register: number | null; received_at: string; from: string }[];
  not_reported: Unit[];
}
interface Msg { at: string; direction: string; phone: string; command: string; status: string; note: string }

/** SMS fallback for remote posts: a post texts its daily strength, a soldier texts for leave status. Counts and status only; SMS is not encrypted. */
export function SmsGateway() {
  const { t, lang } = useI18n();
  const { can } = useAuth();
  const canManage = can("sms.manage");
  const status = useFetch<{ enabled: boolean; backend: string; codes: string }>("/sms/status/");
  const senders = useFetch<{ results: Sender[] }>("/sms/senders/");
  const strength = useFetch<Strength>("/sms/strength/");
  const msgs = useFetch<{ results: Msg[] }>("/sms/messages/");
  const [error, setError] = useState<unknown>(null);
  const [unit, setUnit] = useState("");
  const [phone, setPhone] = useState("");
  const [label, setLabel] = useState("");
  const name = (u: Unit) => (lang === "so" ? u.name_so || u.name_en : u.name_en);

  async function add(e: FormEvent) {
    e.preventDefault(); setError(null);
    try { await api("/sms/senders/add/", { method: "POST", body: { org_unit: unit, phone, label } }); setPhone(""); setLabel(""); senders.reload(); strength.reload(); } catch (err) { setError(err); }
  }
  async function off(id: string, version: number) {
    setError(null);
    try { await api(`/sms/${id}/senders/off/`, { method: "POST", body: { version } }); senders.reload(); strength.reload(); } catch (err) { setError(err); }
  }

  return (
    <>
      <PageHeader title={t("sms.title")} subtitle={t("sms.subtitle")} />
      <ErrorNotice error={error ?? status.error} />
      {status.loading && <Loading variant="cards" />}
      {status.data && !status.data.enabled && <Notice kind="warn">{t("sms.disabled")}</Notice>}
      <Notice kind="info">{t("sms.safety")}</Notice>
      {status.data && <section className="card"><h2>{t("sms.codes")}</h2><pre style={{ whiteSpace: "pre-wrap", margin: 0 }}>{status.data.codes}</pre></section>}

      <SmsRecalls />

      <section className="card" aria-label={t("sms.strength")}>
        <h2>{t("sms.strength")}</h2>
        <p className="muted">{t("sms.unverified")}</p>
        {strength.data && strength.data.reported.length === 0 && strength.data.not_reported.length === 0 && <EmptyState compact icon="inbox" title={t("sms.noStrength")} />}
        {(strength.data?.reported ?? []).map((r) => (
          <p key={r.org_unit.code}><strong>{name(r.org_unit)}</strong> — {t("sms.counts", { p: r.present, a: r.absent, l: r.on_leave })}
            {r.on_register !== null && <> · {t("sms.register", { n: r.on_register })}</>} <span className="muted">{formatDateTime(r.received_at, lang)}</span></p>
        ))}
        {(strength.data?.not_reported ?? []).map((u) => <p key={u.code}><Chip tone="warn">{t("sms.notReported")}</Chip> {name(u)}</p>)}
      </section>

      {canManage && (
        <form className="card" onSubmit={(e) => void add(e)}>
          <h2>{t("sms.addSender")}</h2>
          <UnitPicker label={t("sms.unit")} value={unit} onChange={setUnit} required />
          <Field label={t("sms.phone")}><input value={phone} inputMode="tel" placeholder="+252…" onChange={(e) => setPhone(e.target.value)} /></Field>
          <Field label={t("sms.label")}><input value={label} maxLength={80} onChange={(e) => setLabel(e.target.value)} /></Field>
          <button type="submit" disabled={!unit || !phone}>{t("sms.add")}</button>
        </form>
      )}
      <section className="card" aria-label={t("sms.senders")}>
        <h2>{t("sms.senders")}</h2>
        {(senders.data?.results ?? []).map((s) => (
          <p key={s.id}>{s.phone} · {s.label} {!s.active && <Chip tone="neutral">{t("sms.off")}</Chip>}{" "}
            {canManage && s.active && <button type="button" className="secondary" onClick={() => void off(s.id, s.version)}>{t("sms.switchOff")}</button>}</p>
        ))}
        {senders.data && senders.data.results.length === 0 && <p className="muted">{t("sms.noSenders")}</p>}
      </section>
      <section className="card" aria-label={t("sms.log")}>
        <h2>{t("sms.log")}</h2>
        {(msgs.data?.results ?? []).map((m, i) => <p key={i} className="muted">{formatDateTime(m.at, lang)} · {m.direction} · {m.phone} · {m.command} · {m.status}</p>)}
      </section>
    </>
  );
}
