package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"slices"
	"strconv"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/labstack/echo/v4"
)

type appVersion struct {
	ID      int64  `json:"id"`
	Version string `json:"version"`
	SuiteID int64  `json:"test_suite_version_id"`
}

var numericVersion = regexp.MustCompile(`^[vV]?([0-9]+)(?:\.([0-9]+))?(?:\.([0-9]+))?$`)

func versionParts(version string) ([]uint64, bool) {
	match := numericVersion.FindStringSubmatch(version)
	if match == nil {
		return nil, false
	}
	parts := make([]uint64, 3)
	for i, s := range match[1:] {
		if s == "" {
			continue
		}
		n, err := strconv.ParseUint(s, 10, 64)
		if err != nil {
			return nil, false
		}
		parts[i] = n
	}
	return parts, true
}

// Choose the closest lower release in the same major series. An explicit source
// is required for another series or when the most recent candidate is ambiguous.
func previousVersion(version string, versions []appVersion) appVersion {
	target, ok := versionParts(version)
	if !ok {
		return appVersion{}
	}
	var best appVersion
	var bestParts []uint64
	ambiguous := false
	for _, candidate := range versions {
		parts, ok := versionParts(candidate.Version)
		if !ok || parts[0] != target[0] || slices.Compare(parts, target) >= 0 {
			continue
		}
		switch cmp := slices.Compare(parts, bestParts); {
		case cmp > 0:
			best, bestParts, ambiguous = candidate, parts, false
		case cmp == 0:
			ambiguous = true
		}
	}
	if ambiguous {
		return appVersion{}
	}
	return best
}

// Serialize app-version operations while allowing foreign-key checks on the app.
func lockApp(ctx context.Context, tx pgx.Tx, app int64) error {
	var key int64
	err := tx.QueryRow(ctx, "SELECT id FROM apps WHERE id=$1 FOR NO KEY UPDATE", app).Scan(&key)
	if errors.Is(err, pgx.ErrNoRows) {
		return echo.NewHTTPError(404, "アプリが見つかりません")
	}
	return err
}

func (s *server) listAppVersions(c echo.Context) error {
	app, err := id(c, "app")
	if err != nil {
		return err
	}
	return s.list(c, "SELECT * FROM app_versions WHERE app_id=$1 ORDER BY id DESC", app)
}

func (s *server) registerAppVersion(c echo.Context) error {
	app, err := id(c, "app")
	if err != nil {
		return err
	}
	var input struct {
		Version         string `json:"version"`
		SourceVersionID int64  `json:"source_version_id"`
		UseCatalog      bool   `json:"use_catalog"`
	}
	if err = decode(c, &input); err != nil {
		return err
	}
	input.Version = strings.TrimSpace(input.Version)
	if input.Version == "" || len(input.Version) > 128 || input.SourceVersionID < 0 || (input.UseCatalog && input.SourceVersionID != 0) {
		return echo.NewHTTPError(400, "アプリバージョンと引き継ぎ元を確認してください")
	}
	ctx := c.Request().Context()
	tx, err := s.db.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if err = lockApp(ctx, tx, app); err != nil {
		return err
	}
	rows, err := tx.Query(ctx, "SELECT id,version,test_suite_version_id FROM app_versions WHERE app_id=$1", app)
	if err != nil {
		return err
	}
	versions, err := pgx.CollectRows(rows, func(row pgx.CollectableRow) (appVersion, error) {
		var v appVersion
		err := row.Scan(&v.ID, &v.Version, &v.SuiteID)
		return v, err
	})
	if err != nil {
		return err
	}
	source := previousVersion(input.Version, versions)
	if input.SourceVersionID != 0 {
		source = appVersion{}
	}
	for _, v := range versions {
		if v.Version == input.Version {
			return echo.NewHTTPError(409, "このアプリバージョンは登録済みです")
		}
		if v.ID == input.SourceVersionID {
			source = v
		}
	}
	suiteID := source.SuiteID
	if input.UseCatalog {
		if len(versions) != 0 {
			return echo.NewHTTPError(409, "登録済みのテスト項目を初期値にできるのは最初のアプリバージョンだけです")
		}
		err = tx.QueryRow(ctx, "INSERT INTO test_suite_versions(app_id) VALUES($1) RETURNING id", app).Scan(&suiteID)
		if err != nil {
			return err
		}
		_, err = tx.Exec(ctx, `INSERT INTO test_suite_version_cases(app_id,test_suite_version_id,test_case_id,case_snapshot)
			SELECT app_id,$2,id,to_jsonb(t) FROM test_cases t WHERE app_id=$1 AND is_active`, app, suiteID)
		if err != nil {
			return err
		}
	}
	if suiteID == 0 {
		return echo.NewHTTPError(400, "引き継ぎ元のアプリバージョンを選択してください")
	}
	result, err := object(ctx, tx, `INSERT INTO app_versions(app_id,version,test_suite_version_id)
		VALUES($1,$2,$3) RETURNING to_jsonb(app_versions)`, app, input.Version, suiteID)
	if err != nil {
		return err
	}
	if err = tx.Commit(ctx); err != nil {
		return err
	}
	note(c, "app_version", input.Version, "test_suite_version_id", suiteID)
	return c.JSONBlob(201, result)
}

func (s *server) listVersionCases(c echo.Context) error {
	app, err := id(c, "app")
	if err != nil {
		return err
	}
	ctx := c.Request().Context()
	version, err := findAppVersion(ctx, s.db, app, c.QueryParam("app_version"))
	if errors.Is(err, pgx.ErrNoRows) {
		return echo.NewHTTPError(404, "アプリバージョンが登録されていません")
	}
	if err != nil {
		return err
	}
	// Recent results are limited to this app version. Runs recorded before the version was
	// registered have no app_version_id, so they are matched by the version text.
	result, err := object(ctx, s.db, `SELECT jsonb_build_object('test_suite_version_id',$1::bigint,'cases',
		coalesce(jsonb_agg(item.case_snapshot || jsonb_build_object('recent_results',recent.results)
			ORDER BY (item.case_snapshot->>'sort_order')::int,item.test_case_id),'[]'::jsonb))
		FROM test_suite_version_cases item CROSS JOIN LATERAL (
			SELECT coalesce(jsonb_agg(h ORDER BY h.started_at DESC,h.test_run_id DESC),'[]'::jsonb) AS results FROM (
				SELECT r.id,r.status,r.test_run_id,u.started_at,u.run_type FROM test_results r JOIN test_runs u ON u.id=r.test_run_id
				WHERE r.test_case_id=item.test_case_id
					AND (u.app_version_id=$2 OR (u.app_version_id IS NULL AND btrim(u.app_version)=$3))
				ORDER BY u.started_at DESC,u.id DESC LIMIT 2) h) recent
		WHERE item.test_suite_version_id=$1`, version.SuiteID, version.ID, version.Version)
	if err != nil {
		return err
	}
	return c.JSONBlob(200, result)
}

func findAppVersion(ctx context.Context, q queryer, app int64, version string) (appVersion, error) {
	var row appVersion
	err := q.QueryRow(ctx, `SELECT id,version,test_suite_version_id FROM app_versions
		WHERE app_id=$1 AND version=$2`, app, strings.TrimSpace(version)).Scan(&row.ID, &row.Version, &row.SuiteID)
	return row, err
}

type versionCaseInput struct {
	caseInput
	SortOrder *int `json:"sort_order"`
}

func (s *server) changeVersionCase(c echo.Context) error {
	app, err := id(c, "app")
	if err != nil {
		return err
	}
	key, err := id(c, "case")
	if err != nil {
		return err
	}
	var input struct {
		Version string            `json:"app_version"`
		SuiteID int64             `json:"test_suite_version_id"`
		Action  string            `json:"action"`
		Case    *versionCaseInput `json:"case"`
	}
	if err = decode(c, &input); err != nil {
		return err
	}
	if input.Action != "include" && input.Action != "edit" && input.Action != "exclude" {
		return echo.NewHTTPError(400, "操作が不正です")
	}
	ctx := c.Request().Context()
	tx, err := s.db.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if err = lockApp(ctx, tx, app); err != nil {
		return err
	}
	version, err := findAppVersion(ctx, tx, app, input.Version)
	if errors.Is(err, pgx.ErrNoRows) {
		return echo.NewHTTPError(404, "アプリバージョンが登録されていません")
	}
	if err != nil {
		return err
	}
	if input.SuiteID != version.SuiteID {
		return echo.NewHTTPError(409, "テスト一式が更新されました。ダイアログを閉じて開き直してください")
	}
	snapshot, err := object(ctx, tx, `SELECT case_snapshot FROM test_suite_version_cases
		WHERE test_suite_version_id=$1 AND test_case_id=$2`, version.SuiteID, key)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return err
	}
	if (snapshot != nil) == (input.Action == "include") {
		return echo.NewHTTPError(400, "テスト項目の登録状態を確認してください")
	}
	switch input.Action {
	case "include":
		snapshot, err = object(ctx, tx, "SELECT to_jsonb(t) FROM test_cases t WHERE app_id=$1 AND id=$2 AND is_active", app, key)
		if errors.Is(err, pgx.ErrNoRows) {
			return echo.NewHTTPError(400, "有効なテスト項目を選択してください")
		}
		if err != nil {
			return err
		}
		var duplicate bool
		err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM test_suite_version_cases
			WHERE test_suite_version_id=$1 AND case_snapshot->>'case_key'=($2::jsonb->>'case_key'))`, version.SuiteID, snapshot).Scan(&duplicate)
		if err != nil {
			return err
		}
		if duplicate {
			return echo.NewHTTPError(409, "同じ識別子のテスト項目が既に含まれています")
		}
	case "edit":
		if input.Case == nil {
			return echo.NewHTTPError(400, "テスト項目の内容を指定してください")
		}
		var old map[string]any
		decoder := json.NewDecoder(bytes.NewReader(snapshot))
		decoder.UseNumber()
		if err = decoder.Decode(&old); err != nil {
			return err
		}
		v := input.Case.caseInput
		v.CaseKey, _ = old["case_key"].(string)
		if err = validateCase(v); err != nil {
			return err
		}
		old["title"], old["category"], old["precondition"] = v.Title, v.Category, v.Precondition
		old["steps"], old["expected_result"], old["test_type"] = v.Steps, v.Expected, v.TestType
		if input.Case.SortOrder != nil {
			old["sort_order"] = *input.Case.SortOrder
		}
		snapshot, err = json.Marshal(old)
		if err != nil {
			return err
		}
	case "exclude":
		snapshot = nil
	}
	suiteID, err := publishSuite(ctx, tx, app, version, map[int64]json.RawMessage{key: snapshot})
	if err != nil {
		return err
	}
	if err = tx.Commit(ctx); err != nil {
		return err
	}
	note(c, "app_version", version.Version, "test_suite_version_id", suiteID, "case_id", key, "action", input.Action)
	version.SuiteID = suiteID
	return c.JSON(200, version)
}

// publishSuite copies the version's suite with the given cases replaced, added, or (when the
// snapshot is nil) removed, and points the version at the copy. Suites are never edited in place
// because runs and other versions may refer to them.
func publishSuite(ctx context.Context, tx pgx.Tx, app int64, version appVersion, changes map[int64]json.RawMessage) (int64, error) {
	var suiteID int64
	err := tx.QueryRow(ctx, "INSERT INTO test_suite_versions(app_id,parent_id) VALUES($1,$2) RETURNING id", app, version.SuiteID).Scan(&suiteID)
	if err != nil {
		return 0, err
	}
	changed := make([]int64, 0, len(changes))
	for id := range changes {
		changed = append(changed, id)
	}
	_, err = tx.Exec(ctx, `INSERT INTO test_suite_version_cases(app_id,test_suite_version_id,test_case_id,case_snapshot)
		SELECT app_id,$2,test_case_id,case_snapshot FROM test_suite_version_cases
		WHERE test_suite_version_id=$1 AND test_case_id<>ALL($3::bigint[])`, version.SuiteID, suiteID, changed)
	if err != nil {
		return 0, err
	}
	for id, snapshot := range changes {
		if snapshot == nil {
			continue
		}
		_, err = tx.Exec(ctx, `INSERT INTO test_suite_version_cases(app_id,test_suite_version_id,test_case_id,case_snapshot)
			VALUES($1,$2,$3,$4)`, app, suiteID, id, snapshot)
		if err != nil {
			return 0, err
		}
	}
	_, err = tx.Exec(ctx, "UPDATE app_versions SET test_suite_version_id=$1 WHERE id=$2", suiteID, version.ID)
	return suiteID, err
}

type runCase struct {
	ID       int64
	Key      string
	Snapshot json.RawMessage
}

func runCases(ctx context.Context, tx pgx.Tx, app, suite int64, ids []int64, keys []string) ([]runCase, error) {
	if (ids != nil && len(ids) == 0) || (keys != nil && len(keys) == 0) || (suite == 0 && ids == nil && keys == nil) {
		return nil, echo.NewHTTPError(400, "テスト項目を1件以上選択してください")
	}
	var rows pgx.Rows
	var err error
	if suite != 0 {
		rows, err = tx.Query(ctx, `SELECT test_case_id,case_snapshot->>'case_key',case_snapshot
			FROM test_suite_version_cases WHERE test_suite_version_id=$1
			ORDER BY (case_snapshot->>'sort_order')::int,test_case_id`, suite)
	} else {
		rows, err = tx.Query(ctx, `SELECT id,case_key,to_jsonb(t) FROM test_cases t WHERE app_id=$1 AND is_active
			AND (id=ANY($2::bigint[]) OR case_key=ANY($3::text[])) ORDER BY id FOR SHARE`, app, ids, keys)
	}
	if err != nil {
		return nil, err
	}
	available, err := pgx.CollectRows(rows, scanRunCase)
	if err != nil {
		return nil, err
	}
	if ids == nil && keys == nil {
		if len(available) == 0 {
			return nil, echo.NewHTTPError(400, "このテスト一式に項目がありません")
		}
		return available, nil
	}
	byID := make(map[int64]runCase, len(available))
	byKey := make(map[string]runCase, len(available))
	for _, item := range available {
		byID[item.ID], byKey[item.Key] = item, item
	}
	selected := make([]runCase, 0, len(ids)+len(keys))
	for _, id := range ids {
		selected = append(selected, byID[id])
	}
	for _, key := range keys {
		item, ok := byKey[key]
		if !ok {
			return nil, echo.NewHTTPError(400, fmt.Sprintf("ケース %q は対象のテスト一式に含まれていません", key))
		}
		selected = append(selected, item)
	}
	seen := map[int64]bool{}
	for _, item := range selected {
		if item.ID == 0 {
			return nil, echo.NewHTTPError(400, "対象のテスト一式に含まれない項目が指定されました")
		}
		if seen[item.ID] {
			return nil, echo.NewHTTPError(400, "テスト項目が重複しています")
		}
		seen[item.ID] = true
	}
	return selected, nil
}

func runAppVersion(ctx context.Context, tx pgx.Tx, app int64, value string) (appVersion, error) {
	version, err := findAppVersion(ctx, tx, app, value)
	if !errors.Is(err, pgx.ErrNoRows) {
		return version, err
	}
	managed, err := hasAppVersions(ctx, tx, app)
	if err == nil && managed {
		err = echo.NewHTTPError(400, "登録済みのアプリバージョンを指定してください")
	}
	return appVersion{}, err
}

func hasAppVersions(ctx context.Context, tx pgx.Tx, app int64) (bool, error) {
	var managed bool
	err := tx.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM app_versions WHERE app_id=$1)", app).Scan(&managed)
	return managed, err
}

func rerunCases(ctx context.Context, tx pgx.Tx, app, run int64) (appVersion, []runCase, error) {
	var version appVersion
	err := tx.QueryRow(ctx, `SELECT app_version_id,app_version,test_suite_version_id FROM test_runs
		WHERE app_id=$1 AND id=$2 AND test_suite_version_id IS NOT NULL`, app, run).Scan(&version.ID, &version.Version, &version.SuiteID)
	if errors.Is(err, pgx.ErrNoRows) {
		return version, nil, echo.NewHTTPError(404, "版を指定した実行回が見つかりません")
	}
	if err != nil {
		return version, nil, err
	}
	rows, err := tx.Query(ctx, `SELECT test_case_id,case_snapshot->>'case_key',case_snapshot
		FROM test_results WHERE test_run_id=$1 ORDER BY id`, run)
	if err != nil {
		return version, nil, err
	}
	cases, err := pgx.CollectRows(rows, scanRunCase)
	return version, cases, err
}

func scanRunCase(row pgx.CollectableRow) (runCase, error) {
	var item runCase
	err := row.Scan(&item.ID, &item.Key, &item.Snapshot)
	return item, err
}
