/** "NAME (username) - ROLE - 2026-12-01 1430 UTC": who took the data out and when. Printed on exported PDFs and CSV files. */
export function exportStamp(me: { full_name: string; username: string }, role: string, now = new Date()): string {
  const iso = now.toISOString();
  const when = `${iso.slice(0, 10)} ${iso.slice(11, 16).replace(":", "")} UTC`;
  return [`${me.full_name} (${me.username})`, role, when].filter(Boolean).join(" - ");
}

/** Set by the signed-in shell; read by the download helper so every CSV leaves with the same stamp. Null when nobody is signed in. */
let current: (() => string) | null = null;
export function setExportStamp(fn: (() => string) | null): void { current = fn; }
export function currentExportStamp(): string | null { return current ? current() : null; }
