import { useEffect, useState } from "react";
import { api, stamp, type Row } from "./api";

const sections = {
  deletions: "削除申請",
  users: "ユーザー",
  tokens: "機械用トークン",
  activity: "操作履歴",
};
type Section = keyof typeof sections;
const roles: Record<string, string> = { member: "一般", admin: "管理者" };
const decisions: Record<string, string> = {
  pending: "承認待ち",
  approved: "削除済み",
  rejected: "却下",
};

export function Admin({
  user,
  pending,
  onChanged,
}: {
  user: Row;
  pending: number;
  onChanged: () => Promise<void>;
}) {
  const [section, SectionTab] = useState<Section>("deletions"),
    [rows, Rows] = useState<Row[]>([]),
    [loaded, Loaded] = useState<Section | null>(null),
    [more, More] = useState(false),
    [token, Token] = useState<Row | null>(null),
    [error, ErrorMsg] = useState(""),
    [busy, Busy] = useState(false);
  async function load(target: Section) {
    const data: Row[] = await api("/" + target);
    Rows(data);
    More(target === "activity" && data.length === 100);
    Loaded(target);
  }
  async function act(fn: () => Promise<void>) {
    ErrorMsg("");
    Busy(true);
    try {
      await fn();
    } catch (e) {
      ErrorMsg((e as Error).message);
    } finally {
      Busy(false);
    }
  }
  useEffect(() => {
    let stale = false;
    ErrorMsg("");
    Token(null);
    Loaded(null);
    api("/" + section)
      .then((data: Row[]) => {
        if (stale) return;
        Rows(data);
        More(section === "activity" && data.length === 100);
        Loaded(section);
      })
      .catch((e) => !stale && ErrorMsg((e as Error).message));
    return () => {
      stale = true;
    };
  }, [section]);
  const change = (path: string, method: string, body: Row) =>
    void act(async () => {
      await api(path, method, body);
      await load(section);
      await onChanged();
    });
  const shown = loaded === section ? rows : [];
  return (
    <div className="admin">
      <h1>管理</h1>
      <div className="admin-tabs">
        {(Object.keys(sections) as Section[]).map((k) => (
          <button
            key={k}
            className={section === k ? "primary" : ""}
            aria-pressed={section === k}
            onClick={() => SectionTab(k)}
          >
            {sections[k]}
            {k === "deletions" && pending > 0 ? `（${pending}）` : ""}
          </button>
        ))}
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {section === "deletions" && (
        <>
          <p className="muted">
            申請中の添付は管理者だけが開けます。承認するとファイルを完全に削除し、元に戻せません。却下すると元の表示に戻ります。
          </p>
          {loaded === section && !shown.length && (
            <div className="empty">削除の申請はありません。</div>
          )}
          {shown.map((d) => (
            <article className="deletion" key={d.id}>
              {d.status === "pending" && (
                <a
                  href={`/api/attachments/${d.attachment_id}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  {d.mime_type?.startsWith("image/") ? (
                    <img
                      src={`/api/attachments/${d.attachment_id}`}
                      alt={d.file_name}
                    />
                  ) : (
                    "内容を確認"
                  )}
                </a>
              )}
              <div>
                <b>{d.file_name}</b>{" "}
                <span className={"decision " + d.status}>
                  {decisions[d.status]}
                </span>
                <p>
                  {d.case_key} {d.case_title}（実行回 #{d.run_id}）
                </p>
                <p>理由：{d.reason}</p>
                <small>
                  申請：{d.requested_by} {stamp(d.requested_at)}
                  {d.decided_at &&
                    ` ／ 処理：${d.decided_by} ${stamp(d.decided_at)}`}
                </small>
                {d.status === "pending" && (
                  <div className="row-actions">
                    <button
                      className="danger"
                      disabled={busy}
                      onClick={() => {
                        if (
                          confirm(
                            `「${d.file_name}」を完全に削除します。元に戻せません。よろしいですか？`,
                          )
                        )
                          change(`/deletions/${d.id}/approve`, "POST", {});
                      }}
                    >
                      承認して削除
                    </button>
                    <button
                      disabled={busy}
                      onClick={() =>
                        change(`/deletions/${d.id}/reject`, "POST", {})
                      }
                    >
                      却下して元に戻す
                    </button>
                  </div>
                )}
              </div>
            </article>
          ))}
        </>
      )}
      {section === "users" && (
        <>
          <form
            className="admin-form"
            onSubmit={(e) => {
              e.preventDefault();
              const form = e.currentTarget;
              const v = Object.fromEntries(new FormData(form).entries());
              void act(async () => {
                await api("/users", "POST", v);
                form.reset();
                await load("users");
              });
            }}
          >
            <input
              name="login_id"
              aria-label="ログインID"
              placeholder="ログインID"
              autoComplete="off"
              required
            />
            <input
              name="display_name"
              aria-label="表示名"
              placeholder="表示名（省略時はID）"
              autoComplete="off"
            />
            <input
              name="password"
              type="password"
              aria-label="初期パスワード"
              placeholder="初期パスワード（8文字以上）"
              autoComplete="new-password"
              minLength={8}
              required
            />
            <select name="role" aria-label="権限" defaultValue="member">
              <option value="member">一般</option>
              <option value="admin">管理者</option>
            </select>
            <button className="primary" disabled={busy}>
              ユーザーを追加
            </button>
          </form>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ログインID</th>
                  <th>表示名</th>
                  <th>権限</th>
                  <th>状態</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((u) => (
                  <tr key={u.id} className={u.is_active ? "" : "inactive"}>
                    <td>{u.login_id}</td>
                    <td>{u.display_name}</td>
                    <td>{roles[u.role]}</td>
                    <td>{u.is_active ? "有効" : "無効"}</td>
                    <td>
                      <div className="row-actions">
                        <button
                          disabled={busy || u.id === user.id}
                          onClick={() =>
                            change(`/users/${u.id}`, "PATCH", {
                              role: u.role === "admin" ? "member" : "admin",
                            })
                          }
                        >
                          {u.role === "admin" ? "一般にする" : "管理者にする"}
                        </button>
                        <button
                          disabled={busy || u.id === user.id}
                          onClick={() =>
                            change(`/users/${u.id}`, "PATCH", {
                              is_active: !u.is_active,
                            })
                          }
                        >
                          {u.is_active ? "無効化" : "有効化"}
                        </button>
                        <button
                          disabled={busy || u.id === user.id}
                          onClick={() => {
                            const password = prompt(
                              `${u.login_id} の新しいパスワード（8文字以上）`,
                            );
                            if (password)
                              change(`/users/${u.id}`, "PATCH", { password });
                          }}
                        >
                          パスワード再設定
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {section === "tokens" && (
        <>
          <p className="muted">
            MCPサーバーや自動登録スクリプト用です。結果の登録・添付と参照、テスト項目の同期だけができます。
          </p>
          <form
            className="admin-form"
            onSubmit={(e) => {
              e.preventDefault();
              const form = e.currentTarget;
              const v = Object.fromEntries(new FormData(form).entries());
              void act(async () => {
                Token(await api("/tokens", "POST", v));
                form.reset();
                await load("tokens");
              });
            }}
          >
            <input
              name="name"
              aria-label="トークン名"
              placeholder="トークン名（例：maestro-runner）"
              autoComplete="off"
              required
            />
            <button className="primary" disabled={busy}>
              トークンを発行
            </button>
          </form>
          {token && (
            <div className="new-token" role="status">
              <b>「{token.name}」のトークン（今だけ表示します）</b>
              <code>{token.token}</code>
            </div>
          )}
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>名前</th>
                  <th>発行</th>
                  <th>最終利用</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((t) => (
                  <tr key={t.id} className={t.revoked_at ? "inactive" : ""}>
                    <td>{t.name}</td>
                    <td>
                      {t.created_by}
                      <small>{stamp(t.created_at)}</small>
                    </td>
                    <td>{t.last_used_at ? stamp(t.last_used_at) : "—"}</td>
                    <td>
                      {t.revoked_at ? (
                        "無効"
                      ) : (
                        <button
                          disabled={busy}
                          onClick={() => {
                            if (
                              confirm(
                                `「${t.name}」を無効にします。このトークンを使うツールは登録できなくなります。`,
                              )
                            )
                              change(`/tokens/${t.id}/revoke`, "POST", {});
                          }}
                        >
                          無効化
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {section === "activity" && (
        <>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>日時</th>
                  <th>操作した人</th>
                  <th>操作</th>
                  <th>内容</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((h) => (
                  <tr key={h.id}>
                    <td>{stamp(h.at)}</td>
                    <td>{h.actor || "—"}</td>
                    <td>{h.action}</td>
                    <td className="activity-detail">
                      {Object.entries(h.detail)
                        .map(
                          ([k, v]) =>
                            `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`,
                        )
                        .join(" ／ ")}
                      <small>{h.path}</small>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {more && loaded === section && (
            <button
              disabled={busy}
              onClick={() =>
                void act(async () => {
                  const older: Row[] = await api(
                    `/activity?before=${rows[rows.length - 1].id}`,
                  );
                  Rows([...rows, ...older]);
                  More(older.length === 100);
                })
              }
            >
              さらに表示
            </button>
          )}
        </>
      )}
    </div>
  );
}
