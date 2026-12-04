import { useCallback, useEffect, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import { Chip, Notice } from "../components/ui";
import { useI18n } from "../i18n";
import { discard, flush, pending, purge, subscribe, type OutboxItem } from "./outbox";
import { formatDateTime } from "../lib/format";

/** Count of this user's waiting items, kept current as the outbox changes. */
export function useOutbox(): { items: OutboxItem[]; refresh: () => void } {
  const { me } = useAuth();
  const user = me?.username ?? "";
  const [items, setItems] = useState<OutboxItem[]>([]);
  const refresh = useCallback(() => { if (!user) { setItems([]); return; } void pending(user).then(setItems); }, [user]);
  useEffect(() => { refresh(); return subscribe(refresh); }, [refresh]);
  return { items, refresh };
}

/**
 * Shown above every page while something is waiting to be sent. Sends the queue when the browser comes back online and right after
 * sign-in; lists anything the server refused so it can be read and discarded.
 */
export function OutboxBar() {
  const { t, lang } = useI18n();
  const { me } = useAuth();
  const user = me?.username ?? "";
  const { items, refresh } = useOutbox();
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(0);

  const run = useCallback(async () => {
    if (!user) return;
    setBusy(true);
    try { const r = await flush(user); if (r.sent) setSent((n) => n + r.sent); } finally { setBusy(false); refresh(); }
  }, [user, refresh]);

  useEffect(() => { if (user) void purge(user).then(run); }, [user, run]); // another person's items go; this person's are sent
  useEffect(() => { window.addEventListener("online", run); return () => window.removeEventListener("online", run); }, [run]);

  const waiting = items.filter((i) => !i.error);
  const refused = items.filter((i) => i.error);
  if (items.length === 0 && sent === 0) return null;
  return (
    <>
      {sent > 0 && items.length === 0 && <Notice kind="info">{t("off.sent", { n: sent })} <button type="button" className="secondary" onClick={() => setSent(0)}>{t("off.close")}</button></Notice>}
      {waiting.length > 0 && (
        <Notice kind="warn">
          <strong>{t("off.waiting", { n: waiting.length })}</strong> {t("off.waitingHint")}{" "}
          <button type="button" className="secondary" disabled={busy} onClick={() => void run()}>{t("off.sendNow")}</button>
          <ul className="plain">
            {waiting.map((i) => (
              <li key={i.id}>{i.label} <span className="muted">· {formatDateTime(new Date(i.created), lang)}</span>{" "}
                <button type="button" className="secondary" onClick={() => { if (window.confirm(t("off.discardAsk"))) void discard(i.id); }}>{t("off.discard")}</button></li>
            ))}
          </ul>
        </Notice>
      )}
      {refused.length > 0 && (
        <Notice kind="error">
          <strong>{t("off.refused", { n: refused.length })}</strong>
          <ul className="plain">
            {refused.map((i) => (
              <li key={i.id}><Chip tone="bad">{i.label}</Chip> {i.error}{" "}
                <button type="button" className="secondary" onClick={() => void discard(i.id)}>{t("off.discard")}</button></li>
            ))}
          </ul>
        </Notice>
      )}
    </>
  );
}

/** Sign out by hand: warn if something is still waiting to be sent, then remove everything kept on this device. */
export function useSignOut(): () => Promise<void> {
  const { t } = useI18n();
  const { logout } = useAuth();
  const { items } = useOutbox();
  return useCallback(async () => {
    if (items.length > 0 && !window.confirm(t("off.signOutAsk", { n: items.length }))) return;
    await purge("");
    await logout();
  }, [items.length, logout, t]);
}
