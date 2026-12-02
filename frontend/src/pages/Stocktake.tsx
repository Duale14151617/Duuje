import { useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { Page } from "../api/types";
import { useFetch } from "../api/useFetch";
import { useAuth } from "../auth/AuthContext";
import { QrCode } from "../components/QrCode";
import { Chip, EmptyState, ErrorNotice, Field, Loading, Notice, PageHeader, Tabs, TabPanel } from "../components/ui";
import { UnitPicker } from "../components/UnitPicker";
import { useI18n, type Key } from "../i18n";
import { formatDateTime } from "../lib/format";

interface Counts { expected: number; found: number; unexpected: number; not_yet_found: number }
interface Brief { id: string; identifier: string; description: string; status: string; category: { name_en: string; restricted: boolean } }
interface Stocktake {
  id: string; name: string; state: "open" | "closed" | "cancelled"; org_unit: { code: string; name_en: string }; counts: Counts;
  started_at: string; closed_at: string | null; version: number; not_found?: Brief[]; unexpected?: Brief[];
}
interface Resolved extends Brief { kind: "weapon" | "equipment"; weapon?: { weapon_type: string; make_model: string }; custody?: { personnel_name: string; service_number: string | null } | null }

// the phone camera reader is built into some browsers only; where it is missing the typed serial number and a USB/Bluetooth scanner still work
type Detector = { detect: (src: CanvasImageSource) => Promise<{ rawValue: string }[]> };
const makeDetector = (): Detector | null => {
  const Ctor = (window as unknown as { BarcodeDetector?: new (o: { formats: string[] }) => Detector }).BarcodeDetector;
  try { return Ctor ? new Ctor({ formats: ["qr_code"] }) : null; } catch { return null; }
};

/** Counting the store with a phone: scan each item's QR label, see what is missing, and print labels. Nothing here changes an item's record. */
export function StocktakePage() {
  const { t } = useI18n();
  const { can } = useAuth();
  const canManage = can("logistics.manage");
  const [tab, setTab] = useState<"counts" | "lookup" | "labels">("counts");
  return (
    <>
      <PageHeader title={t("stk.title")} subtitle={t("stk.subtitle")} />
      <Tabs label={t("stk.title")} value={tab} onChange={setTab} controls idPrefix="stk"
        tabs={[{ id: "counts", label: t("stk.tab.counts") }, { id: "lookup", label: t("stk.tab.lookup") }, ...(canManage ? [{ id: "labels" as const, label: t("stk.tab.labels") }] : [])]} />
      <TabPanel id="counts" active={tab === "counts"} idPrefix="stk"><Counts canManage={canManage} /></TabPanel>
      <TabPanel id="lookup" active={tab === "lookup"} idPrefix="stk"><Lookup /></TabPanel>
      <TabPanel id="labels" active={tab === "labels" && canManage} idPrefix="stk"><Labels /></TabPanel>
    </>
  );
}

function Scanner({ onCode, onClose }: { onCode: (code: string) => void; onClose: () => void }) {
  const { t } = useI18n();
  const video = useRef<HTMLVideoElement>(null);
  const [problem, setProblem] = useState(false);
  useEffect(() => {
    const det = makeDetector();
    if (!det || !navigator.mediaDevices?.getUserMedia) { setProblem(true); return; }
    let stream: MediaStream | null = null; let live = true; let last = ""; let lastAt = 0;
    navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } }).then(async (s) => {
      if (!live) { s.getTracks().forEach((x) => x.stop()); return; }
      stream = s;
      const v = video.current; if (!v) return;
      v.srcObject = s; await v.play();
      const tick = async () => {
        if (!live) return;
        try {
          const found = await det.detect(v);
          const raw = found[0]?.rawValue;
          if (raw && (raw !== last || Date.now() - lastAt > 3000)) { last = raw; lastAt = Date.now(); onCode(raw); }
        } catch { /* a frame that cannot be read is skipped */ }
        setTimeout(() => void tick(), 350);
      };
      void tick();
    }).catch(() => setProblem(true));
    return () => { live = false; stream?.getTracks().forEach((x) => x.stop()); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <div>
      {problem ? <Notice kind="warn">{t("stk.noCamera")}</Notice> : <video ref={video} muted playsInline style={{ width: "100%", maxWidth: 420, borderRadius: 8 }} aria-label={t("stk.camera")} />}
      <div><button type="button" className="secondary" onClick={onClose}>{t("stk.stopCamera")}</button></div>
    </div>
  );
}

function Counts({ canManage }: { canManage: boolean }) {
  const { t, lang } = useI18n();
  const list = useFetch<Page<Stocktake>>("/stocktakes/");
  const [open, setOpen] = useState<string | null>(null);
  const [unit, setUnit] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<unknown>(null);
  async function start(e: FormEvent) {
    e.preventDefault(); setError(null);
    try { const s = await api<Stocktake>("/stocktakes/", { method: "POST", body: { org_unit: unit, name } }); setName(""); list.reload(); setOpen(s.id); } catch (err) { setError(err); }
  }
  return (
    <>
      <ErrorNotice error={error ?? list.error} />
      {canManage && (
        <form className="card" onSubmit={(e) => void start(e)}>
          <h2>{t("stk.new")}</h2>
          <UnitPicker label={t("stk.unit")} value={unit} onChange={setUnit} required />
          <Field label={t("stk.name")}><input value={name} maxLength={100} onChange={(e) => setName(e.target.value)} /></Field>
          <button type="submit" disabled={!unit}>{t("stk.start")}</button>
        </form>
      )}
      {list.loading && <Loading variant="table" />}
      {list.data && list.data.results.length === 0 && <EmptyState icon="inbox" title={t("stk.none")} />}
      {list.data?.results.map((s) => (
        <section className="card" key={s.id} aria-label={s.name}>
          <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
            <strong>{s.name}</strong>
            <Chip tone={s.state === "open" ? "info" : "neutral"}>{t(`stk.state.${s.state}` as Key)}</Chip>
          </div>
          <p className="muted">{s.org_unit.code} · {formatDateTime(s.started_at, lang)}</p>
          <p>{t("stk.counts", { found: s.counts.found, expected: s.counts.expected, missing: s.counts.not_yet_found, extra: s.counts.unexpected })}</p>
          <button type="button" className="secondary" onClick={() => setOpen(open === s.id ? null : s.id)}>{open === s.id ? t("stk.hide") : t("stk.open")}</button>
          {open === s.id && <CountDetail id={s.id} canManage={canManage} onChanged={list.reload} />}
        </section>
      ))}
    </>
  );
}

function CountDetail({ id, canManage, onChanged }: { id: string; canManage: boolean; onChanged: () => void }) {
  const { t } = useI18n();
  const st = useFetch<Stocktake>(`/stocktakes/${id}/`);
  const [typed, setTyped] = useState("");
  const [camera, setCamera] = useState(false);
  const [msg, setMsg] = useState<{ result: string; id?: string } | null>(null);
  const [note, setNote] = useState("");
  const [error, setError] = useState<unknown>(null);
  const busy = useRef(false);
  const open = st.data?.state === "open";

  async function scan(body: { code?: string; identifier?: string }) {
    if (busy.current) return;
    busy.current = true; setError(null);
    try {
      const r = await api<{ result: string; asset?: Brief }>(`/stocktakes/${id}/scan/`, { method: "POST", body });
      setMsg({ result: r.result, id: r.asset?.identifier }); st.reload(); onChanged();
      if (r.result === "found" && navigator.vibrate) navigator.vibrate(60);
    } catch (e) { setError(e); } finally { busy.current = false; }
  }
  async function finish(action: "close" | "cancel") {
    setError(null);
    try { await api(`/stocktakes/${id}/${action}/`, { method: "POST", body: { version: st.data?.version, note } }); st.reload(); onChanged(); } catch (e) { setError(e); }
  }
  if (!st.data) return <Loading variant="lines" />;
  const d = st.data;
  return (
    <div style={{ marginTop: 12 }}>
      <ErrorNotice error={error} />
      {open && canManage && (
        <>
          <form onSubmit={(e) => { e.preventDefault(); if (typed.trim()) { void scan({ identifier: typed.trim() }); setTyped(""); } }} style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "end" }}>
            <Field label={t("stk.typed")}><input value={typed} autoComplete="off" autoFocus onChange={(e) => setTyped(e.target.value)} /></Field>
            <button type="submit" disabled={!typed.trim()}>{t("stk.record")}</button>
            <button type="button" className="secondary" onClick={() => setCamera(!camera)}>{t("stk.scanCamera")}</button>
          </form>
          {camera && <Scanner onCode={(code) => void scan({ code })} onClose={() => setCamera(false)} />}
          {msg && <div role="status"><Notice kind={msg.result === "found" ? "info" : "warn"}>{t(`stk.result.${msg.result}` as Key, { id: msg.id ?? "" })}</Notice></div>}
        </>
      )}
      {(d.not_found ?? []).length > 0 && (
        <>
          <h3>{t("stk.notFound")}</h3>
          <ul>{d.not_found!.map((a) => <li key={a.id}>{a.identifier} · {a.category.name_en}</li>)}</ul>
        </>
      )}
      {(d.unexpected ?? []).length > 0 && (
        <>
          <h3>{t("stk.unexpected")}</h3>
          <ul>{d.unexpected!.map((a) => <li key={a.id}>{a.identifier} · {a.category.name_en} ({a.status})</li>)}</ul>
        </>
      )}
      {open && canManage && (
        <>
          <Field label={t("stk.closeNote")}><textarea rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
          <div style={{ display: "flex", gap: 8 }}>
            <button type="button" onClick={() => void finish("close")}>{t("stk.close")}</button>
            <button type="button" className="secondary" onClick={() => void finish("cancel")}>{t("stk.cancel")}</button>
          </div>
        </>
      )}
    </div>
  );
}

function Lookup() {
  const { t } = useI18n();
  const [camera, setCamera] = useState(false);
  const [typed, setTyped] = useState("");
  const [found, setFound] = useState<Resolved | null>(null);
  const [miss, setMiss] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function resolve(q: { code?: string; identifier?: string }) {
    setError(null); setMiss(false); setFound(null);
    try { setFound(await api<Resolved>("/asset-qr/resolve/", { query: q })); } catch (e) {
      if ((e as { status?: number }).status === 404) setMiss(true); else setError(e);
    }
  }
  return (
    <section className="card">
      <ErrorNotice error={error} />
      <form onSubmit={(e) => { e.preventDefault(); if (typed.trim()) void resolve({ identifier: typed.trim() }); }} style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "end" }}>
        <Field label={t("stk.typed")}><input value={typed} autoComplete="off" onChange={(e) => setTyped(e.target.value)} /></Field>
        <button type="submit" disabled={!typed.trim()}>{t("stk.find")}</button>
        <button type="button" className="secondary" onClick={() => setCamera(!camera)}>{t("stk.scanCamera")}</button>
      </form>
      {camera && <Scanner onCode={(code) => { setCamera(false); void resolve({ code }); }} onClose={() => setCamera(false)} />}
      {miss && <Notice kind="warn">{t("stk.unknown")}</Notice>}
      {found && (
        <div role="status">
          <h2>{found.identifier} <Chip tone="info">{found.status}</Chip></h2>
          <p>{found.category.name_en}{found.weapon ? ` · ${found.weapon.weapon_type} ${found.weapon.make_model}` : ""}</p>
          {found.kind === "weapon" && (found.custody
            ? <p>{t("stk.heldBy", { name: found.custody.personnel_name, no: found.custody.service_number ?? "–" })}</p>
            : <p className="muted">{t("stk.notIssued")}</p>)}
          {found.kind === "weapon" && <p><a href="/weapons">{t("stk.openWeapons")}</a></p>}
        </div>
      )}
    </section>
  );
}

interface Label { id: string; identifier: string; category: string; payload: string }
function Labels() {
  const { t } = useI18n();
  const [unit, setUnit] = useState("");
  const res = useFetch<{ labels: Label[]; truncated: boolean }>(unit ? "/asset-qr/labels/" : null, { org_unit: unit });
  return (
    <section className="card">
      <div className="no-print"><UnitPicker label={t("stk.unit")} value={unit} onChange={setUnit} />
        <Notice kind="info">{t("stk.labelNote")}</Notice>
        {res.data && <button type="button" onClick={() => window.print()}>{t("stk.print")}</button>}
        {res.data?.truncated && <Notice kind="warn">{t("stk.truncated")}</Notice>}
      </div>
      <ErrorNotice error={res.error} />
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(150px, 1fr))", gap: 12, marginTop: 12 }}>
        {(res.data?.labels ?? []).map((l) => (
          <figure key={l.id} style={{ margin: 0, textAlign: "center", breakInside: "avoid" }}>
            <QrCode text={l.payload} label={l.identifier} size={130} />
            <figcaption><strong>{l.identifier}</strong><br /><span className="muted">{l.category}</span></figcaption>
          </figure>
        ))}
      </div>
    </section>
  );
}
