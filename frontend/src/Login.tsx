import { useState } from "react";
import { api, type Row } from "./api";

export function Login({ onLogin }: { onLogin: (user: Row) => void }) {
  const [error, ErrorMsg] = useState(""),
    [busy, Busy] = useState(false);
  return (
    <main className="login">
      <form
        className="dialog"
        onSubmit={async (e) => {
          e.preventDefault();
          const v = Object.fromEntries(new FormData(e.currentTarget).entries());
          ErrorMsg("");
          Busy(true);
          try {
            onLogin(await api("/login", "POST", v));
          } catch (err) {
            ErrorMsg((err as Error).message);
          } finally {
            Busy(false);
          }
        }}
      >
        <h1>Report Portal</h1>
        <label>
          ログインID
          <input
            name="login_id"
            autoComplete="username"
            autoCapitalize="none"
            required
            autoFocus
          />
        </label>
        <label>
          パスワード
          <input
            name="password"
            type="password"
            autoComplete="current-password"
            required
          />
        </label>
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <button className="primary" disabled={busy}>
          {busy ? "確認中…" : "ログイン"}
        </button>
      </form>
    </main>
  );
}
