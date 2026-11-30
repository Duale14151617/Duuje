import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { useI18n } from "../i18n";
import { ThemeToggle } from "../theme/ThemeToggle";
import { ErrorNotice } from "./ui";

/** Account page: language, theme, email alerts and a shortcut to the person's own personnel record. */
export function MyPreferences() {
  const { me, reload, can } = useAuth();
  const { t, lang, setLang } = useI18n();
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  if (!me) return null;

  async function patch(body: Record<string, unknown>) {
    setBusy(true); setError(null);
    try { await api("/auth/me/", { method: "PATCH", body }); await reload(); }
    catch (e) { setError(e); }
    finally { setBusy(false); }
  }
  const chooseLang = (next: "en" | "so") => { setLang(next); void patch({ preferred_language: next }); };
  const canEmailAlerts = Boolean(me.features.notification_email);
  const hasRecord = Boolean(me.personnel_id) && (can("personnel.view") || can("personnel.view_team"));

  return (
    <section className="card">
      <h2>{t("pref.title")}</h2>
      <ErrorNotice error={error} />
      <ul className="list">
        <li className="item">
          <label htmlFor="pref-lang">{t("pref.language")}</label>{" "}
          <select id="pref-lang" value={lang} disabled={busy} onChange={(e) => chooseLang(e.target.value as "en" | "so")}>
            <option value="en">English</option>
            <option value="so">Soomaali</option>
          </select>
        </li>
        <li className="item">{t("pref.theme")} <ThemeToggle /></li>
        {canEmailAlerts && (
          <li className="item">
            <label>
              <input type="checkbox" checked={Boolean(me.notify_email)} disabled={busy || !me.email_verified}
                     onChange={(e) => void patch({ notify_email: e.target.checked })} />{" "}
              {t("pref.emailAlerts")}
            </label>
            {!me.email_verified && <span className="muted"> · {t("pref.needVerified")}</span>}
          </li>
        )}
        {hasRecord && <li className="item"><Link to="/my-record">{t("pref.myRecord")}</Link></li>}
      </ul>
    </section>
  );
}
