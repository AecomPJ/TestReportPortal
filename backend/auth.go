package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"log"
	"net/http"
	"regexp"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/labstack/echo/v4"
	"golang.org/x/crypto/bcrypt"
)

const (
	sessionCookie   = "ledger_session"
	sessionLifetime = 7 * 24 * time.Hour
	roleMember      = "member"
	roleAdmin       = "admin"
	roleToken       = "token"
	principalKey    = "principal"
)

// principal is who is calling: a logged-in user, or a machine token.
type principal struct {
	UserID  int64  `json:"id"`
	TokenID int64  `json:"-"`
	LoginID string `json:"login_id"`
	Name    string `json:"display_name"`
	Role    string `json:"role"`
}

func currentUser(c echo.Context) *principal {
	p, _ := c.Get(principalKey).(*principal)
	if p == nil {
		return &principal{}
	}
	return p
}

// actor is the name recorded for a change. People cannot choose it; for a token the name the client
// claims is kept next to the token's name, because several tools may share one token.
func actor(c echo.Context, claimed string) string {
	p := currentUser(c)
	claimed = strings.TrimSpace(claimed)
	if p.Role == roleToken && claimed != "" && claimed != p.Name {
		return p.Name + "（" + claimed + "）"
	}
	return p.Name
}

func newSecret() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return hex.EncodeToString(b), nil
}

func hashSecret(v string) string {
	sum := sha256.Sum256([]byte(v))
	return hex.EncodeToString(sum[:])
}

var loginIDPattern = regexp.MustCompile(`^[A-Za-z0-9._-]{1,50}$`)

func validLoginID(v string) error {
	if !loginIDPattern.MatchString(v) {
		return echo.NewHTTPError(400, "ログインIDは半角英数字と . _ - の50文字以内にしてください")
	}
	return nil
}

func hashPassword(v string) (string, error) {
	// bcrypt only looks at the first 72 bytes.
	if len(v) < 8 || len(v) > 72 {
		return "", echo.NewHTTPError(400, "パスワードは8文字以上、72バイト以内にしてください")
	}
	b, err := bcrypt.GenerateFromPassword([]byte(v), bcrypt.DefaultCost)
	return string(b), err
}

// ensureInitialAdmin creates the first administrator from the environment when there are no users.
func ensureInitialAdmin(ctx context.Context, db *pgxpool.Pool, login, password string) error {
	var exists bool
	if err := db.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM users)").Scan(&exists); err != nil || exists {
		return err
	}
	if login == "" || password == "" {
		return errors.New("ユーザーがいません。.env に INITIAL_ADMIN_ID と INITIAL_ADMIN_PASSWORD を設定して起動してください")
	}
	if err := validLoginID(login); err != nil {
		return err
	}
	hash, err := hashPassword(password)
	if err != nil {
		return err
	}
	if _, err = db.Exec(ctx, "INSERT INTO users(login_id,display_name,password_hash,role) VALUES($1,$1,$2,'admin')", login, hash); err != nil {
		return err
	}
	log.Printf("最初の管理者「%s」を作成しました", login)
	return nil
}

// tokenRoutes is everything a machine token may change. Other writes are refused, so a new endpoint
// is closed to tokens until it is listed here.
var tokenRoutes = map[string]bool{
	"POST /api/apps/:app/runs":                                 true,
	"PATCH /api/runs/:id":                                      true,
	"PUT /api/apps/:app/cases/by-key/:case_key":                true,
	"PUT /api/results/:id":                                     true,
	"PUT /api/runs/:run/results/by-key/:case_key":              true,
	"PATCH /api/runs/:run/results/by-key/:case_key":            true,
	"POST /api/results/:id/attachments":                        true,
	"POST /api/runs/:run/results/by-key/:case_key/attachments": true,
}

// authenticate resolves the caller and rejects everyone else. It also applies the token allowlist.
func (s *server) authenticate(next echo.HandlerFunc) echo.HandlerFunc {
	return func(c echo.Context) error {
		r := c.Request()
		if path := c.Path(); path == "/api/health" || path == "/api/login" {
			return next(c)
		}
		ctx := r.Context()
		p := &principal{}
		var err error
		if header := r.Header.Get(echo.HeaderAuthorization); header != "" {
			secret, ok := strings.CutPrefix(header, "Bearer ")
			if !ok {
				return echo.NewHTTPError(401, "AuthorizationはBearerトークンを指定してください")
			}
			p.Role = roleToken
			err = s.db.QueryRow(ctx, "UPDATE api_tokens SET last_used_at=now() WHERE token_hash=$1 AND revoked_at IS NULL RETURNING id,name", hashSecret(secret)).Scan(&p.TokenID, &p.Name)
			if errors.Is(err, pgx.ErrNoRows) {
				return echo.NewHTTPError(401, "トークンが無効です")
			}
		} else {
			cookie, e := c.Cookie(sessionCookie)
			if e != nil {
				return echo.NewHTTPError(401, "ログインしてください")
			}
			err = s.db.QueryRow(ctx, "SELECT u.id,u.login_id,u.display_name,u.role FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=$1 AND s.expires_at>now() AND u.is_active", hashSecret(cookie.Value)).Scan(&p.UserID, &p.LoginID, &p.Name, &p.Role)
			if errors.Is(err, pgx.ErrNoRows) {
				return echo.NewHTTPError(401, "ログインしてください")
			}
		}
		if err != nil {
			return err
		}
		if p.Role == roleToken && r.Method != http.MethodGet && r.Method != http.MethodHead && !tokenRoutes[r.Method+" "+c.Path()] {
			return echo.NewHTTPError(403, "機械用トークンではこの操作はできません")
		}
		c.Set(principalKey, p)
		return next(c)
	}
}

func adminOnly(next echo.HandlerFunc) echo.HandlerFunc {
	return func(c echo.Context) error {
		if currentUser(c).Role != roleAdmin {
			return echo.NewHTTPError(403, "管理者だけが操作できます")
		}
		return next(c)
	}
}

func setSessionCookie(c echo.Context, value string, maxAge int) {
	// Not Secure: the portal is served over plain HTTP for local use (ADR-0002).
	c.SetCookie(&http.Cookie{Name: sessionCookie, Value: value, Path: "/", MaxAge: maxAge, HttpOnly: true, SameSite: http.SameSiteStrictMode})
}

// dummyHash keeps the response time of an unknown ID close to that of a wrong password.
var dummyHash, _ = bcrypt.GenerateFromPassword([]byte("unused password"), bcrypt.DefaultCost)

func (s *server) login(c echo.Context) error {
	var v struct {
		LoginID  string `json:"login_id"`
		Password string `json:"password"`
	}
	if err := decode(c, &v); err != nil {
		return err
	}
	ctx := c.Request().Context()
	p := &principal{}
	hash := string(dummyHash)
	err := s.db.QueryRow(ctx, "SELECT id,login_id,display_name,role,password_hash FROM users WHERE lower(login_id)=lower($1) AND is_active", strings.TrimSpace(v.LoginID)).Scan(&p.UserID, &p.LoginID, &p.Name, &p.Role, &hash)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return err
	}
	if bcrypt.CompareHashAndPassword([]byte(hash), []byte(v.Password)) != nil || p.UserID == 0 {
		tried := []rune(v.LoginID)
		if len(tried) > 50 {
			tried = tried[:50]
		}
		s.logActivity(c, "ログイン失敗", map[string]any{"login_id": string(tried)})
		return echo.NewHTTPError(401, "IDまたはパスワードが違います")
	}
	secret, err := newSecret()
	if err != nil {
		return err
	}
	if _, err = s.db.Exec(ctx, "DELETE FROM sessions WHERE expires_at<now()"); err != nil {
		return err
	}
	if _, err = s.db.Exec(ctx, "INSERT INTO sessions(token_hash,user_id,expires_at) VALUES($1,$2,$3)", hashSecret(secret), p.UserID, time.Now().Add(sessionLifetime)); err != nil {
		return err
	}
	c.Set(principalKey, p)
	setSessionCookie(c, secret, int(sessionLifetime.Seconds()))
	return c.JSON(200, p)
}

func (s *server) logout(c echo.Context) error {
	if cookie, err := c.Cookie(sessionCookie); err == nil {
		if _, err = s.db.Exec(c.Request().Context(), "DELETE FROM sessions WHERE token_hash=$1", hashSecret(cookie.Value)); err != nil {
			return err
		}
	}
	setSessionCookie(c, "", -1)
	return c.JSON(200, map[string]bool{"ok": true})
}

func (s *server) changePassword(c echo.Context) error {
	var v struct {
		Current string `json:"current_password"`
		New     string `json:"new_password"`
	}
	if err := decode(c, &v); err != nil {
		return err
	}
	ctx := c.Request().Context()
	p := currentUser(c)
	var hash string
	if err := s.db.QueryRow(ctx, "SELECT password_hash FROM users WHERE id=$1", p.UserID).Scan(&hash); err != nil {
		return err
	}
	if bcrypt.CompareHashAndPassword([]byte(hash), []byte(v.Current)) != nil {
		return echo.NewHTTPError(400, "現在のパスワードが違います")
	}
	hash, err := hashPassword(v.New)
	if err != nil {
		return err
	}
	tx, err := s.db.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if _, err = tx.Exec(ctx, "UPDATE users SET password_hash=$2,updated_at=now() WHERE id=$1", p.UserID, hash); err != nil {
		return err
	}
	// Sign out everywhere else; keep the session that made the change.
	current := ""
	if cookie, e := c.Cookie(sessionCookie); e == nil {
		current = hashSecret(cookie.Value)
	}
	if _, err = tx.Exec(ctx, "DELETE FROM sessions WHERE user_id=$1 AND token_hash<>$2", p.UserID, current); err != nil {
		return err
	}
	if err = tx.Commit(ctx); err != nil {
		return err
	}
	return c.JSON(200, map[string]bool{"ok": true})
}
