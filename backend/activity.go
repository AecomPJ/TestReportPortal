package main

import (
	"context"
	"encoding/json"
	"net/http"

	"github.com/labstack/echo/v4"
)

const activityKey = "activity_detail"

// activityNames labels every route that changes something. TestActivityNames checks that none is missing.
var activityNames = map[string]string{
	"POST /api/login":                                          "ログイン",
	"POST /api/logout":                                         "ログアウト",
	"PUT /api/me/password":                                     "自分のパスワードを変更",
	"POST /api/users":                                          "ユーザーを追加",
	"PATCH /api/users/:id":                                     "ユーザーを変更",
	"POST /api/tokens":                                         "機械用トークンを発行",
	"POST /api/tokens/:id/revoke":                              "機械用トークンを無効化",
	"POST /api/apps":                                           "アプリを追加",
	"PUT /api/apps/:app":                                       "アプリを編集",
	"POST /api/apps/:app/cases":                                "テスト項目を追加",
	"PUT /api/cases/:id":                                       "テスト項目を編集",
	"PUT /api/apps/:app/cases/by-key/:case_key":                "テスト項目を同期",
	"POST /api/apps/:app/cases/import":                         "テスト項目をインポート",
	"POST /api/apps/:app/versions":                             "アプリバージョンを登録",
	"POST /api/apps/:app/version-cases/:case":                  "アプリバージョンのテスト項目を変更",
	"POST /api/apps/:app/runs":                                 "実行回を作成",
	"PATCH /api/runs/:id":                                      "実行回を更新",
	"POST /api/apps/:app/runs/import":                          "実行履歴をインポート",
	"PUT /api/results/:id":                                     "結果を編集",
	"PUT /api/runs/:run/results/by-key/:case_key":              "結果を編集",
	"PATCH /api/runs/:run/results/by-key/:case_key":            "結果を編集",
	"POST /api/results/:id/restore/:history":                   "結果を復元",
	"POST /api/results/:id/attachments":                        "ファイルを添付",
	"POST /api/runs/:run/results/by-key/:case_key/attachments": "ファイルを添付",
	"POST /api/attachments/:id/deletion":                       "添付の削除を申請",
	"POST /api/deletions/:id/approve":                          "添付の削除を承認",
	"POST /api/deletions/:id/reject":                           "添付の削除を却下",
}

// note adds key/value pairs to the activity entry of the current request. Never pass secrets.
func note(c echo.Context, pairs ...any) {
	m, _ := c.Get(activityKey).(map[string]any)
	if m == nil {
		m = map[string]any{}
		c.Set(activityKey, m)
	}
	for i := 0; i+1 < len(pairs); i += 2 {
		m[pairs[i].(string)] = pairs[i+1]
	}
}

func (s *server) logActivity(c echo.Context, action string, detail map[string]any) {
	if detail == nil {
		detail = map[string]any{}
	}
	b, err := json.Marshal(detail)
	if err != nil {
		b = []byte("{}")
	}
	p := currentUser(c)
	// The change is already committed, so record it even if the client has gone away.
	_, err = s.db.Exec(context.WithoutCancel(c.Request().Context()), "INSERT INTO activity_log(actor,user_id,token_id,action,path,detail) VALUES($1,nullif($2,0),nullif($3,0),$4,$5,$6)",
		actor(c, ""), p.UserID, p.TokenID, action, c.Request().Method+" "+c.Request().URL.Path, b)
	if err != nil {
		c.Logger().Error("操作履歴を記録できませんでした: ", err)
	}
}

// recordActivity logs every successful change. Dry runs and idempotent replays change nothing.
func (s *server) recordActivity(next echo.HandlerFunc) echo.HandlerFunc {
	return func(c echo.Context) error {
		err := next(c)
		method := c.Request().Method
		if err != nil || method == http.MethodGet || method == http.MethodHead || method == http.MethodOptions || c.Response().Status >= 300 ||
			c.QueryParam("dry_run") == "true" || c.Response().Header().Get("Idempotent-Replayed") != "" {
			return err
		}
		detail, _ := c.Get(activityKey).(map[string]any)
		name := activityNames[method+" "+c.Path()]
		if name == "" {
			name = method + " " + c.Path()
		}
		s.logActivity(c, name, detail)
		return nil
	}
}
