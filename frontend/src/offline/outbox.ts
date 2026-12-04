/**
 * Outbox: a save that could not reach the server is kept on this device and sent when the connection returns.
 *
 * What it is: a queue of write requests in the browser's own database (IndexedDB), keyed by the signed-in username.
 * What it is not: it does not store pages or API answers, and the service worker still caches none of them. Only the request that the
 * person just made is kept, and only when the server could not be reached at all (network error), never when the server answered.
 *
 * Safety rules: items belong to one username and are sent only when that user is signed in; another user signing in removes the
 * previous user's items; items older than MAX_AGE_MS are dropped; signing out removes everything; the person can discard any item.
 * Replay is safe because each kind is idempotent on the server (incident reports carry a client_id; an attendance roll that was
 * already saved answers "already_recorded" for every row, which counts as saved).
 */
import { api, ApiError } from "../api/client";

export type OutboxKind = "attendance" | "incident";
export interface OutboxItem {
  id: string; user: string; kind: OutboxKind; label: string; path: string; body: unknown; created: number; attempts: number;
  /** Set when the server answered with a refusal: the item stays so the person can read the reason and discard it. */
  error?: string; errorCode?: string;
}
export type SendResult<T> = { queued: false; data: T } | { queued: true; item: OutboxItem };

export const MAX_AGE_MS = 72 * 60 * 60 * 1000;
const DB = "armyhq-outbox";
const STORE = "items";

const listeners = new Set<() => void>();
export const subscribe = (fn: () => void): (() => void) => { listeners.add(fn); return () => { listeners.delete(fn); }; };
const changed = () => listeners.forEach((fn) => fn());

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    if (typeof indexedDB === "undefined") { reject(new Error("no indexedDB")); return; }
    const req = indexedDB.open(DB, 1);
    req.onupgradeneeded = () => { req.result.createObjectStore(STORE, { keyPath: "id" }); };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error ?? new Error("indexedDB error"));
  });
}

async function tx<T>(mode: IDBTransactionMode, run: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open();
  try {
    return await new Promise<T>((resolve, reject) => {
      const t = db.transaction(STORE, mode);
      const r = run(t.objectStore(STORE));
      t.oncomplete = () => resolve(r.result);
      t.onerror = () => reject(t.error ?? new Error("indexedDB error"));
      t.onabort = () => reject(t.error ?? new Error("indexedDB aborted"));
    });
  } finally { db.close(); }
}

async function all(): Promise<OutboxItem[]> {
  try { return (await tx<OutboxItem[]>("readonly", (s) => s.getAll() as IDBRequest<OutboxItem[]>)).sort((a, b) => a.created - b.created); } catch { return []; }
}

const newId = (): string => (typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`);
export const isNetworkError = (e: unknown): boolean => e instanceof ApiError && e.status === 0 && e.code === "network";

/** Items waiting for `user`. Expired items are removed as a side effect. */
export async function pending(user: string, now = Date.now()): Promise<OutboxItem[]> {
  const rows = await all();
  const keep: OutboxItem[] = [];
  for (const r of rows) {
    if (now - r.created > MAX_AGE_MS) { await discard(r.id, false); continue; }
    if (r.user === user) keep.push(r);
  }
  return keep;
}

export async function discard(id: string, notify = true): Promise<void> {
  try { await tx("readwrite", (s) => s.delete(id)); } catch { /* nothing to remove */ }
  if (notify) changed();
}

/** Signing out, or a different person signing in: remove what belongs to anyone else (or everyone when `keepUser` is empty). */
export async function purge(keepUser = ""): Promise<void> {
  for (const r of await all()) if (r.user !== keepUser || !keepUser) await discard(r.id, false);
  changed();
}

async function put(item: OutboxItem): Promise<boolean> {
  try { await tx("readwrite", (s) => s.put(item)); changed(); return true; } catch { return false; }
}

/**
 * Send now; if the server cannot be reached, keep the request and report `queued`. Any other failure (a refusal, a validation error)
 * is thrown unchanged so the form can show it. If the device cannot keep the item either, the original network error is thrown.
 */
export async function sendOrQueue<T>(user: string, spec: { kind: OutboxKind; label: string; path: string; body: unknown }): Promise<SendResult<T>> {
  try {
    return { queued: false, data: await api<T>(spec.path, { method: "POST", body: spec.body }) };
  } catch (e) {
    if (!isNetworkError(e)) throw e;
    const item: OutboxItem = { id: newId(), user, kind: spec.kind, label: spec.label, path: spec.path, body: spec.body, created: Date.now(), attempts: 0 };
    if (await put(item)) return { queued: true, item };
    throw e;
  }
}

/** True when a refusal means the server already holds what this item would have saved. */
export function alreadySaved(item: Pick<OutboxItem, "kind">, e: unknown): boolean {
  if (!(e instanceof ApiError) || item.kind !== "attendance" || e.status !== 400) return false;
  const rows = (e.body as unknown as { rows?: { code: string }[] }).rows;
  return !!rows && rows.length > 0 && rows.every((r) => r.code === "already_recorded");
}

let flushing = false;
/** Send `user`'s waiting items, oldest first. Stops at the first network error (still offline). Returns how many were sent or already held. */
export async function flush(user: string): Promise<{ sent: number; left: number }> {
  if (flushing) return { sent: 0, left: (await pending(user)).length };
  flushing = true;
  let sent = 0;
  try {
    for (const item of await pending(user)) {
      if (item.error) continue; // refused earlier: waits for the person to read it and discard it
      try {
        await api(item.path, { method: "POST", body: item.body });
        await discard(item.id); sent++;
      } catch (e) {
        if (isNetworkError(e)) break;
        if (alreadySaved(item, e)) { await discard(item.id); sent++; continue; }
        if (e instanceof ApiError && e.status === 401) break; // signed out on the server: try again after sign-in
        const msg = e instanceof ApiError ? e.message : "Request failed";
        await put({ ...item, attempts: item.attempts + 1, error: msg, errorCode: e instanceof ApiError ? e.code : "error" });
      }
    }
  } finally { flushing = false; }
  return { sent, left: (await pending(user)).length };
}
