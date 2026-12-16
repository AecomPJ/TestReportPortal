package main

import (
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/labstack/echo/v4"
)

// requestDeletion hides an attachment at once and leaves the actual deletion to an administrator.
func (s *server) requestDeletion(c echo.Context) error {
	key, err := id(c, "id")
	if err != nil {
		return err
	}
	var v struct {
		Reason string `json:"reason"`
	}
	if err = decode(c, &v); err != nil {
		return err
	}
	if v.Reason = strings.TrimSpace(v.Reason); v.Reason == "" {
		return echo.NewHTTPError(400, "削除の理由を入力してください")
	}
	ctx := c.Request().Context()
	tx, err := s.db.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	var result int64
	var name string
	if err = tx.QueryRow(ctx, "SELECT test_result_id,file_name FROM attachments WHERE id=$1 FOR UPDATE", key).Scan(&result, &name); err != nil {
		return err
	}
	var pending bool
	if err = tx.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM attachment_deletions WHERE attachment_id=$1 AND status='pending')", key).Scan(&pending); err != nil {
		return err
	}
	if pending {
		return echo.NewHTTPError(409, "この添付はすでに削除を申請済みです")
	}
	b, err := object(ctx, tx, "INSERT INTO attachment_deletions(attachment_id,test_result_id,file_name,reason,requested_by) VALUES($1,$2,$3,$4,$5) RETURNING to_jsonb(attachment_deletions)", key, result, name, v.Reason, actor(c, ""))
	if err != nil {
		return err
	}
	if err = tx.Commit(ctx); err != nil {
		return err
	}
	note(c, "file_name", name, "reason", v.Reason)
	return c.JSONBlob(201, b)
}

func (s *server) approveDeletion(c echo.Context) error { return s.decideDeletion(c, "approved") }
func (s *server) rejectDeletion(c echo.Context) error  { return s.decideDeletion(c, "rejected") }

func (s *server) decideDeletion(c echo.Context, status string) error {
	key, err := id(c, "id")
	if err != nil {
		return err
	}
	var v struct {
		Note string `json:"note"`
	}
	if err = decode(c, &v); err != nil {
		return err
	}
	ctx := c.Request().Context()
	tx, err := s.db.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	var attachment int64
	var name, current string
	if err = tx.QueryRow(ctx, "SELECT attachment_id,file_name,status FROM attachment_deletions WHERE id=$1 FOR UPDATE", key).Scan(&attachment, &name, &current); err != nil {
		return err
	}
	if current != "pending" {
		return echo.NewHTTPError(409, "この申請は処理済みです")
	}
	b, err := object(ctx, tx, "UPDATE attachment_deletions SET status=$2,decided_by=$3,decided_at=now(),decision_note=$4 WHERE id=$1 RETURNING to_jsonb(attachment_deletions)", key, status, actor(c, ""), v.Note)
	if err != nil {
		return err
	}
	if status == "approved" {
		var path string
		err = tx.QueryRow(ctx, "DELETE FROM attachments WHERE id=$1 RETURNING storage_path", attachment).Scan(&path)
		if err != nil && !errors.Is(err, pgx.ErrNoRows) {
			return err
		}
		if err == nil {
			// Remove the file before committing: "approved" must mean the file is gone. If the commit then
			// fails, the request stays pending and hidden, and approving again succeeds without the file.
			if err = os.Remove(filepath.Join(s.storage, filepath.Base(path))); err != nil && !errors.Is(err, fs.ErrNotExist) {
				return err
			}
		}
	}
	if err = tx.Commit(ctx); err != nil {
		return err
	}
	note(c, "file_name", name, "attachment_id", attachment)
	return c.JSONBlob(200, b)
}
