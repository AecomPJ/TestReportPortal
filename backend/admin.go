package main

import (
	"strconv"
	"strings"

	"github.com/labstack/echo/v4"
)

const userColumns = "id,login_id,display_name,role,is_active,created_at,updated_at"

func (s *server) adminRoutes(e *echo.Echo) {
	e.POST("/api/login", s.login)
	e.POST("/api/logout", s.logout)
	e.GET("/api/me", func(c echo.Context) error { return c.JSON(200, currentUser(c)) })
	e.PUT("/api/me/password", s.changePassword)
	e.GET("/api/users", func(c echo.Context) error {
		return s.list(c, "SELECT "+userColumns+" FROM users ORDER BY id")
	}, adminOnly)
	e.POST("/api/users", s.createUser, adminOnly)
	e.PATCH("/api/users/:id", s.updateUser, adminOnly)
	e.GET("/api/tokens", func(c echo.Context) error {
		return s.list(c, "SELECT id,name,created_by,created_at,last_used_at,revoked_at FROM api_tokens ORDER BY id DESC")
	}, adminOnly)
	e.POST("/api/tokens", s.createToken, adminOnly)
	e.POST("/api/tokens/:id/revoke", s.revokeToken, adminOnly)
	e.GET("/api/activity", s.listActivity, adminOnly)
	e.POST("/api/attachments/:id/deletion", s.requestDeletion)
	e.GET("/api/deletions", func(c echo.Context) error {
		return s.list(c, `SELECT d.*,u.id AS run_id,u.app_id,r.case_snapshot->>'case_key' AS case_key,r.case_snapshot->>'title' AS case_title,a.mime_type
			FROM attachment_deletions d JOIN test_results r ON r.id=d.test_result_id JOIN test_runs u ON u.id=r.test_run_id LEFT JOIN attachments a ON a.id=d.attachment_id
			ORDER BY (d.status='pending') DESC,d.id DESC LIMIT 500`)
	}, adminOnly)
	e.POST("/api/deletions/:id/approve", s.approveDeletion, adminOnly)
	e.POST("/api/deletions/:id/reject", s.rejectDeletion, adminOnly)
}

func (s *server) createUser(c echo.Context) error {
	var v struct {
		LoginID  string `json:"login_id"`
		Name     string `json:"display_name"`
		Password string `json:"password"`
		Role     string `json:"role"`
	}
	if err := decode(c, &v); err != nil {
		return err
	}
	if err := validLoginID(v.LoginID); err != nil {
		return err
	}
	if v.Role != roleMember && v.Role != roleAdmin {
		return echo.NewHTTPError(400, "権限は member か admin を指定してください")
	}
	if v.Name = strings.TrimSpace(v.Name); v.Name == "" {
		v.Name = v.LoginID
	}
	hash, err := hashPassword(v.Password)
	if err != nil {
		return err
	}
	b, err := object(c.Request().Context(), s.db, "INSERT INTO users(login_id,display_name,password_hash,role) VALUES($1,$2,$3,$4) RETURNING to_jsonb(users)-'password_hash'", v.LoginID, v.Name, hash, v.Role)
	if err != nil {
		return err
	}
	note(c, "login_id", v.LoginID, "role", v.Role)
	return c.JSONBlob(201, b)
}

// updateUser changes only the given fields. Users are deactivated, never deleted, so history keeps its subject.
func (s *server) updateUser(c echo.Context) error {
	key, err := id(c, "id")
	if err != nil {
		return err
	}
	var v struct {
		Name     *string `json:"display_name"`
		Role     *string `json:"role"`
		Active   *bool   `json:"is_active"`
		Password *string `json:"password"`
	}
	if err = decode(c, &v); err != nil {
		return err
	}
	if v.Role != nil && *v.Role != roleMember && *v.Role != roleAdmin {
		return echo.NewHTTPError(400, "権限は member か admin を指定してください")
	}
	if v.Name != nil && strings.TrimSpace(*v.Name) == "" {
		return echo.NewHTTPError(400, "表示名は必須です")
	}
	var hash *string
	if v.Password != nil {
		h, e := hashPassword(*v.Password)
		if e != nil {
			return e
		}
		hash = &h
	}
	ctx := c.Request().Context()
	tx, err := s.db.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	// Serialize user updates so two admins cannot remove each other at the same time.
	if _, err = tx.Exec(ctx, "LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE"); err != nil {
		return err
	}
	b, err := object(ctx, tx, `UPDATE users SET display_name=coalesce(trim($2),display_name),role=coalesce($3,role),is_active=coalesce($4,is_active),
		password_hash=coalesce($5,password_hash),updated_at=now() WHERE id=$1 RETURNING to_jsonb(users)-'password_hash'`, key, v.Name, v.Role, v.Active, hash)
	if err != nil {
		return err
	}
	var admins int
	if err = tx.QueryRow(ctx, "SELECT count(*) FROM users WHERE role='admin' AND is_active").Scan(&admins); err != nil {
		return err
	}
	if admins == 0 {
		return echo.NewHTTPError(400, "有効な管理者が1人もいなくなるため変更できません")
	}
	if hash != nil || (v.Active != nil && !*v.Active) {
		if _, err = tx.Exec(ctx, "DELETE FROM sessions WHERE user_id=$1", key); err != nil {
			return err
		}
	}
	if err = tx.Commit(ctx); err != nil {
		return err
	}
	changed := map[string]any{}
	if v.Name != nil {
		changed["display_name"] = *v.Name
	}
	if v.Role != nil {
		changed["role"] = *v.Role
	}
	if v.Active != nil {
		changed["is_active"] = *v.Active
	}
	if hash != nil {
		changed["password"] = "変更"
	}
	note(c, "changed", changed)
	return c.JSONBlob(200, b)
}

func (s *server) createToken(c echo.Context) error {
	var v struct {
		Name string `json:"name"`
	}
	if err := decode(c, &v); err != nil {
		return err
	}
	if v.Name = strings.TrimSpace(v.Name); v.Name == "" {
		return echo.NewHTTPError(400, "トークン名は必須です")
	}
	secret, err := newSecret()
	if err != nil {
		return err
	}
	secret = "trp_" + secret
	var key int64
	if err = s.db.QueryRow(c.Request().Context(), "INSERT INTO api_tokens(name,token_hash,created_by) VALUES($1,$2,$3) RETURNING id", v.Name, hashSecret(secret), actor(c, "")).Scan(&key); err != nil {
		return err
	}
	note(c, "token_id", key, "name", v.Name)
	// The only time the token itself is returned; the database keeps its hash.
	return c.JSON(201, map[string]any{"id": key, "name": v.Name, "token": secret})
}

func (s *server) revokeToken(c echo.Context) error {
	key, err := id(c, "id")
	if err != nil {
		return err
	}
	b, err := object(c.Request().Context(), s.db, "UPDATE api_tokens SET revoked_at=coalesce(revoked_at,now()) WHERE id=$1 RETURNING to_jsonb(api_tokens)-'token_hash'", key)
	if err != nil {
		return err
	}
	return c.JSONBlob(200, b)
}

// listActivity returns the newest entries; ?before=<id> continues from the last one shown.
func (s *server) listActivity(c echo.Context) error {
	before := int64(1<<63 - 1)
	if q := c.QueryParam("before"); q != "" {
		v, err := strconv.ParseInt(q, 10, 64)
		if err != nil || v <= 0 {
			return echo.NewHTTPError(400, "beforeが不正です")
		}
		before = v
	}
	return s.list(c, "SELECT id,at,actor,action,path,detail FROM activity_log WHERE id<$1 ORDER BY id DESC LIMIT 100", before)
}
