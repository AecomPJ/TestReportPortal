export type Row = Record<string, any>;
export const stamp = (v: string) => new Date(v).toLocaleString("ja-JP");
// Fired when the session has ended, so the whole page goes back to the login form.
export const signedOutEvent = "ledger:signed-out";
export async function failure(r: Response): Promise<Error> {
  let msg = `HTTP ${r.status}`;
  try {
    msg = (await r.json()).message || msg;
  } catch {}
  if (r.status === 401) window.dispatchEvent(new Event(signedOutEvent));
  return Error(msg);
}
export async function api(path: string, method = "GET", data?: unknown) {
  const r = await fetch("/api" + path, {
    method,
    headers:
      data instanceof FormData ? {} : { "Content-Type": "application/json" },
    body:
      data === undefined
        ? undefined
        : data instanceof FormData
          ? data
          : JSON.stringify(data),
  });
  if (!r.ok) throw await failure(r);
  return r.json();
}
