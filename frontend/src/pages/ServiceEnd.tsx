import { useState } from "react";
import { api } from "../api/client";
import { useFetch } from "../api/useFetch";
import { useAuth } from "../auth/AuthContext";
import { Chip, EmptyState, ErrorNotice, Field, Loading, Notice, PageHeader } from "../components/ui";
import { UnitPicker } from "../components/UnitPicker";
import { useI18n, type Key } from "../i18n";
import { formatDay } from "../lib/format";

type Stage = "overdue" | "soon" | "planned" | "complete";
interface Brief { id: string; full_name: string; service_number: string; unit: string; unit_name: string; status: string }
interface Item { code: "weapon" | "vehicle" | "login" | "final_pay"; done: boolean; count: number }
interface Case {
  id: string; personnel: Brief; kind: string; planned_end_date: string; days: number; reason: string; stage: Stage;
  checklist: { items: Item[]; open: number; ready: boolean }; final_pay: { confirmed_at: string | null; by: string; ref: string };
}
interface Suggestion { id: string; personnel: Brief; retirement_date: string; days: number; age_now: number }
interface Result {
  note: string; retirement_age: number | null; soon_days: number;
  summary: { cases: number; overdue: number; soon: number; planned: number; complete: number; items_open: number };
  cases: Case[]; suggestions: Suggestion[];
}
const TONE = { overdue: "bad", soon: "warn", planned: "info", complete: "ok" } as const;

/** People approaching the end of service and the handover still open: weapon, vehicle, login and final pay. Lists only; changes nothing. */
export function ServiceEnd() {
  const { t, lang } = useI18n();
  const { can } = useAuth();
  const [unit, setUnit] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [prefill, setPrefill] = useState<{ person: Brief; date: string } | null>(null);
  const res = useFetch<Result>("/service-end/pipeline/", { org_unit: unit || undefined });
  const s = res.data?.summary;
  const canManage = can("personnel.manage");

  async function post(path: string, body: Record<string, unknown>) {
    setError(null);
    try { await api(path, { method: "POST", body }); res.reload(); } catch (e) { setError(e); }
  }
  const when = (n: number) => (n === 0 ? t("send.today") : n > 0 ? t("send.days", { n }) : t("send.daysAgo", { n: -n }));

  return (
    <>
      <PageHeader title={t("send.title")} subtitle={t("send.subtitle")} />
      <ErrorNotice error={error ?? res.error} />
      <Notice kind="info">{res.data?.note ?? t("send.note")}</Notice>
      <section className="card">
        <UnitPicker label={t("send.unit")} value={unit} onChange={setUnit} />
        {s && <p className="muted">{t("send.summary", { overdue: s.overdue, soon: s.soon, planned: s.planned, complete: s.complete, items: s.items_open })}</p>}
      </section>
      {res.loading && <Loading variant="table" />}
      {res.data && res.data.cases.length === 0 && <EmptyState icon="inbox" title={t("send.empty")} hint={t("send.emptyHint")} />}
      {(res.data?.cases ?? []).length > 0 && (
        <section className="card" style={{ overflowX: "auto" }}>
          <table className="table">
            <caption className="sr-only">{t("send.title")}</caption>
            <thead><tr><th>{t("send.col.person")}</th><th>{t("send.col.date")}</th><th>{t("send.col.stage")}</th><th>{t("send.col.handover")}</th><th>{t("send.col.actions")}</th></tr></thead>
            <tbody>
              {res.data!.cases.map((c) => (
                <tr key={c.id}>
                  <td><strong>{c.personnel.full_name}</strong><br /><span className="muted">{c.personnel.service_number} · {c.personnel.unit} · {t(`send.kind.${c.kind}` as Key)}</span></td>
                  <td>{formatDay(c.planned_end_date, lang)}<br /><span className="muted">{when(c.days)}</span></td>
                  <td><Chip tone={TONE[c.stage]}>{t(`send.stage.${c.stage}` as Key)}</Chip></td>
                  <td>
                    {c.checklist.items.map((i) => {
                      const item = t(`send.item.${i.code}` as Key);
                      return <span key={i.code} style={{ marginRight: 6 }}><Chip tone={i.done ? "ok" : "warn"}>{i.done ? t("send.itemDone", { item }) : t("send.itemOpen", { item })}{!i.done && i.count > 1 ? ` (${i.count})` : ""}</Chip></span>;
                    })}
                    {c.final_pay.confirmed_at && <div className="muted">{t("send.payBy", { by: c.final_pay.by, ref: c.final_pay.ref })}</div>}
                  </td>
                  <td style={{ whiteSpace: "nowrap" }}>
                    {can("payroll.view") && !c.final_pay.confirmed_at && <button type="button" onClick={() => { const ref = window.prompt(t("send.payRef")); if (ref) void post(`/service-end/${c.id}/confirm-pay/`, { ref }); }}>{t("send.confirmPay")}</button>}
                    {can("payroll.view") && c.final_pay.confirmed_at && <button type="button" className="secondary" onClick={() => void post(`/service-end/${c.id}/confirm-pay/`, { undo: true })}>{t("send.undoPay")}</button>}
                    {canManage && <> <button type="button" className="secondary" onClick={() => { const d = window.prompt(t("send.newDate"), c.planned_end_date); if (d) void post(`/service-end/${c.id}/edit/`, { planned_end_date: d }); }}>{t("send.edit")}</button>
                    {" "}<button type="button" className="secondary" onClick={() => { const reason = window.prompt(t("send.withdrawWhy")); if (reason) void post(`/service-end/${c.id}/withdraw/`, { reason }); }}>{t("send.withdraw")}</button></>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {res.data && !res.data.retirement_age && canManage && <Notice kind="info">{t("send.noAge")}</Notice>}
      {(res.data?.suggestions ?? []).length > 0 && (
        <section className="card" style={{ overflowX: "auto" }}>
          <h2 style={{ marginTop: 0 }}>{t("send.suggest", { age: res.data!.retirement_age ?? "" })}</h2>
          <p className="muted">{t("send.suggestHint")}</p>
          <table className="table">
            <tbody>
              {res.data!.suggestions.map((x) => (
                <tr key={x.id}>
                  <td><strong>{x.personnel.full_name}</strong><br /><span className="muted">{x.personnel.service_number} · {x.personnel.unit}</span></td>
                  <td>{formatDay(x.retirement_date, lang)}<br /><span className="muted">{when(x.days)}</span></td>
                  <td><button type="button" onClick={() => setPrefill({ person: x.personnel, date: x.retirement_date })}>{t("send.add")}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {canManage && <OpenCase key={prefill?.person.id ?? "new"} prefill={prefill} onDone={() => { setPrefill(null); res.reload(); }} />}
    </>
  );
}

function OpenCase({ prefill, onDone }: { prefill: { person: Brief; date: string } | null; onDone: () => void }) {
  const { t } = useI18n();
  const [q, setQ] = useState("");
  const [person, setPerson] = useState<{ id: string; full_name: string; service_number?: string } | null>(prefill?.person ?? null);
  const [f, setF] = useState({ planned_end_date: prefill?.date ?? "", kind: "retirement", reason: "" });
  const [error, setError] = useState<unknown>(null);
  const found = useFetch<{ results: Brief[] }>(q.length >= 2 && !person ? "/service-end/people/" : null, { q });

  async function submit(e: React.FormEvent) {
    e.preventDefault(); setError(null);
    try { await api("/service-end/open/", { method: "POST", body: { personnel: person?.id, ...f } }); onDone(); } catch (err) { setError(err); }
  }
  return (
    <form className="card" onSubmit={(e) => void submit(e)}>
      <h2 style={{ marginTop: 0 }}>{t("send.open")}</h2>
      <ErrorNotice error={error} />
      <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "end" }}>
        <Field label={t("send.person")}>
          {person ? <span><strong>{person.full_name}</strong> <button type="button" className="secondary" onClick={() => setPerson(null)}>×</button></span>
            : <input value={q} onChange={(e) => setQ(e.target.value)} />}
        </Field>
        <Field label={t("send.date")}><input type="date" value={f.planned_end_date} onChange={(e) => setF({ ...f, planned_end_date: e.target.value })} required /></Field>
        <Field label={t("send.kind")}>
          <select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
            {(["retirement", "discharge", "other"] as const).map((k) => <option key={k} value={k}>{t(`send.kind.${k}` as Key)}</option>)}
          </select>
        </Field>
        <Field label={t("send.reason")}><input value={f.reason} maxLength={300} onChange={(e) => setF({ ...f, reason: e.target.value })} /></Field>
        <button type="submit" disabled={!person || !f.planned_end_date}>{t("send.save")}</button>
      </div>
      {!person && (found.data?.results ?? []).length > 0 && (
        <ul className="plain">{found.data!.results.map((p) => <li key={p.id}><button type="button" className="secondary" onClick={() => setPerson(p)}>{p.full_name}{p.service_number ? ` · ${p.service_number}` : ""}</button></li>)}</ul>
      )}
    </form>
  );
}
