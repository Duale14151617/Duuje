import { useState } from "react";
import { api } from "../api/client";
import { useFetch } from "../api/useFetch";
import { useAuth } from "../auth/AuthContext";
import { Chip, EmptyState, ErrorNotice, Field, Loading, Notice, PageHeader } from "../components/ui";
import { useI18n } from "../i18n";
import { formatDateTime } from "../lib/format";

interface Flag {
  id: string; rule: string; rule_text: string; level: string; personnel: { full_name: string; service_number: string | null };
  org_unit: { code: string; name_en: string; name_so: string }; period: string; status: string; still_present: boolean;
  last_seen_at: string; reviewed_by: string | null; review_note: string; detail: Record<string, unknown>; version: number;
}
interface Result {
  enabled: boolean; rules: Record<string, string>; results: Flag[]; note: string;
  last_scan: { at: string; by: string; window: string; people: number; new: number; open: number } | null;
}

/** Payroll integrity flags. Questions for a reviewer: nothing here holds, changes or blocks a payment, and the person is not told. */
export function PayrollIntegrity() {
  const { t, lang } = useI18n();
  const { can } = useAuth();
  const res = useFetch<Result>("/payroll-integrity/");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [rule, setRule] = useState("");
  const canScan = can("payroll.integrity");

  async function scan() {
    setBusy(true); setError(null);
    try { await api("/payroll-integrity/scan/", { method: "POST", body: {} }); res.reload(); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  const rows = (res.data?.results ?? []).filter((f) => !rule || f.rule === rule);

  return (
    <>
      <PageHeader title={t("integ.title")} subtitle={t("integ.subtitle")}
        actions={canScan && res.data?.enabled ? <button type="button" disabled={busy} onClick={() => void scan()}>{t("integ.scan")}</button> : undefined} />
      <ErrorNotice error={error ?? res.error} />
      <Notice kind="info">{t("integ.note")}</Notice>
      {res.loading && <Loading variant="table" />}
      {res.data && !res.data.enabled && <Notice kind="warn">{t("integ.off")}</Notice>}
      {res.data?.last_scan && (
        <p className="muted">{t("integ.last", { at: formatDateTime(res.data.last_scan.at, lang), window: res.data.last_scan.window, people: res.data.last_scan.people, open: res.data.last_scan.open })}</p>
      )}
      {res.data && (
        <section className="card">
          <Field label={t("integ.rule")}>
            <select value={rule} onChange={(e) => setRule(e.target.value)}>
              <option value="">{t("integ.allRules")}</option>
              {Object.entries(res.data.rules).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
        </section>
      )}
      {res.data && rows.length === 0 && <EmptyState icon="check" title={t("integ.none")} />}
      {rows.map((f) => <FlagCard key={f.id} flag={f} onDone={res.reload} />)}
    </>
  );
}

function FlagCard({ flag, onDone }: { flag: Flag; onDone: () => void }) {
  const { t, lang } = useI18n();
  const [note, setNote] = useState("");
  const [error, setError] = useState<unknown>(null);
  const open = flag.status === "open";
  async function review(outcome: "cleared" | "referred") {
    setError(null);
    try { await api(`/payroll-integrity/${flag.id}/review/`, { method: "POST", body: { outcome, note, version: flag.version } }); onDone(); } catch (e) { setError(e); }
  }
  return (
    <section className="card" aria-label={flag.personnel.full_name}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
        <strong>{flag.personnel.full_name}{flag.personnel.service_number ? ` · ${flag.personnel.service_number}` : ""}</strong>
        <span><Chip tone={flag.level === "high" ? "bad" : "warn"}>{flag.rule_text}</Chip> <Chip tone={open ? "info" : "neutral"}>{t(`integ.status.${flag.status}` as "integ.status.open")}</Chip></span>
      </div>
      <p className="muted">{lang === "so" ? flag.org_unit.name_so || flag.org_unit.name_en : flag.org_unit.name_en} · {flag.period}</p>
      <pre className="muted" style={{ whiteSpace: "pre-wrap", margin: 0 }}>{Object.entries(flag.detail).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join("\n")}</pre>
      {!open && <p>{flag.reviewed_by} · {flag.review_note}</p>}
      {open && (
        <>
          <ErrorNotice error={error} />
          <Field label={t("integ.reviewNote")}><textarea rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
          <div style={{ display: "flex", gap: 8 }}>
            <button type="button" disabled={!note.trim()} onClick={() => void review("cleared")}>{t("integ.clear")}</button>
            <button type="button" className="secondary" disabled={!note.trim()} onClick={() => void review("referred")}>{t("integ.refer")}</button>
          </div>
        </>
      )}
    </section>
  );
}
