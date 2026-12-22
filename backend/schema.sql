CREATE TABLE IF NOT EXISTS apps (
 id bigserial PRIMARY KEY, name text NOT NULL CHECK(length(trim(name))>0), package_name text NOT NULL DEFAULT '',
 description text NOT NULL DEFAULT '', is_active boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS test_cases (
 id bigserial PRIMARY KEY, app_id bigint NOT NULL REFERENCES apps(id), case_key text NOT NULL CHECK(length(trim(case_key))>0),
 category text NOT NULL DEFAULT '', title text NOT NULL CHECK(length(trim(title))>0), precondition text NOT NULL DEFAULT '',
 steps text NOT NULL, expected_result text NOT NULL, test_type text NOT NULL CHECK(test_type IN ('manual','automated','both')),
 sort_order integer NOT NULL DEFAULT 0, is_active boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), UNIQUE(app_id,case_key)
);
CREATE TABLE IF NOT EXISTS test_runs (
 id bigserial PRIMARY KEY, app_id bigint NOT NULL REFERENCES apps(id), run_type text NOT NULL CHECK(run_type IN ('manual','automated')),
 runner_name text NOT NULL DEFAULT '', executed_by text NOT NULL DEFAULT '', started_at timestamptz NOT NULL,
 finished_at timestamptz, app_version text NOT NULL DEFAULT '', device_name text NOT NULL DEFAULT '', android_version text NOT NULL DEFAULT '',
 notes text NOT NULL DEFAULT '', summary text NOT NULL DEFAULT '', created_at timestamptz NOT NULL DEFAULT now(),
 CHECK(finished_at IS NULL OR finished_at >= started_at)
);
CREATE TABLE IF NOT EXISTS test_results (
 id bigserial PRIMARY KEY, test_run_id bigint NOT NULL REFERENCES test_runs(id), test_case_id bigint NOT NULL REFERENCES test_cases(id),
 status text NOT NULL DEFAULT 'not_run' CHECK(status IN ('not_run','passed','failed','blocked')),
 actual_result text NOT NULL DEFAULT '', comment text NOT NULL DEFAULT '', case_snapshot jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), UNIQUE(test_run_id,test_case_id)
);
CREATE TABLE IF NOT EXISTS attachments (
 id bigserial PRIMARY KEY, test_result_id bigint NOT NULL REFERENCES test_results(id), file_name text NOT NULL,
 storage_path text NOT NULL UNIQUE, mime_type text NOT NULL, file_size_bytes bigint NOT NULL CHECK(file_size_bytes>0),
 uploaded_at timestamptz NOT NULL DEFAULT now(), uploaded_by text NOT NULL DEFAULT '', caption text NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS edit_history (
 id bigserial PRIMARY KEY, test_case_id bigint REFERENCES test_cases(id), test_result_id bigint REFERENCES test_results(id),
 action text NOT NULL CHECK(action IN ('created','updated','deactivated','restored')), before_data jsonb, after_data jsonb NOT NULL,
 changed_at timestamptz NOT NULL DEFAULT now(), changed_by text NOT NULL DEFAULT '', reason text NOT NULL DEFAULT '',
 CHECK((test_case_id IS NULL) <> (test_result_id IS NULL))
);
CREATE INDEX IF NOT EXISTS cases_app_idx ON test_cases(app_id,sort_order,id);
CREATE INDEX IF NOT EXISTS runs_app_idx ON test_runs(app_id,started_at DESC,id DESC);
CREATE INDEX IF NOT EXISTS results_case_idx ON test_results(test_case_id,test_run_id);
CREATE INDEX IF NOT EXISTS history_case_idx ON edit_history(test_case_id,id DESC);
CREATE INDEX IF NOT EXISTS history_result_idx ON edit_history(test_result_id,id DESC);
CREATE TABLE IF NOT EXISTS idempotency_keys (
 scope text NOT NULL, key text NOT NULL, request_hash text NOT NULL, status_code integer, response_body bytea,
 content_type text NOT NULL DEFAULT '', created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(scope,key)
);
CREATE INDEX IF NOT EXISTS idempotency_created_idx ON idempotency_keys(created_at);
ALTER TABLE apps DROP COLUMN IF EXISTS current_version;
CREATE TABLE IF NOT EXISTS users (
 id bigserial PRIMARY KEY, login_id text NOT NULL CHECK(length(trim(login_id))>0), display_name text NOT NULL DEFAULT '',
 password_hash text NOT NULL, role text NOT NULL CHECK(role IN ('member','admin')), is_active boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS users_login_idx ON users(lower(login_id));
CREATE TABLE IF NOT EXISTS sessions (
 token_hash text PRIMARY KEY, user_id bigint NOT NULL REFERENCES users(id), created_at timestamptz NOT NULL DEFAULT now(), expires_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS api_tokens (
 id bigserial PRIMARY KEY, name text NOT NULL CHECK(length(trim(name))>0), token_hash text NOT NULL UNIQUE, created_by text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(), last_used_at timestamptz, revoked_at timestamptz
);
-- attachment_id has no foreign key on purpose: the request outlives the attachment it deletes.
CREATE TABLE IF NOT EXISTS attachment_deletions (
 id bigserial PRIMARY KEY, attachment_id bigint NOT NULL, test_result_id bigint NOT NULL REFERENCES test_results(id), file_name text NOT NULL,
 reason text NOT NULL CHECK(length(trim(reason))>0), status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
 requested_by text NOT NULL, requested_at timestamptz NOT NULL DEFAULT now(),
 decided_by text NOT NULL DEFAULT '', decided_at timestamptz, decision_note text NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS deletions_pending_idx ON attachment_deletions(attachment_id) WHERE status='pending';
CREATE TABLE IF NOT EXISTS activity_log (
 id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), actor text NOT NULL, user_id bigint REFERENCES users(id), token_id bigint REFERENCES api_tokens(id),
 action text NOT NULL, path text NOT NULL, detail jsonb NOT NULL DEFAULT '{}'
);

-- Published suite revisions are append-only. An app version can advance its pointer
-- without changing the revision referenced by existing runs or other app versions.
CREATE TABLE IF NOT EXISTS test_suite_versions (
 id bigserial PRIMARY KEY, app_id bigint NOT NULL REFERENCES apps(id), parent_id bigint,
 created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(app_id,id),
 FOREIGN KEY(app_id,parent_id) REFERENCES test_suite_versions(app_id,id)
);
CREATE TABLE IF NOT EXISTS app_versions (
 id bigserial PRIMARY KEY, app_id bigint NOT NULL REFERENCES apps(id),
 version text NOT NULL CHECK(version<>'' AND version=trim(version)),
 test_suite_version_id bigint NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(app_id,version), UNIQUE(app_id,id,version),
 FOREIGN KEY(app_id,test_suite_version_id) REFERENCES test_suite_versions(app_id,id)
);
CREATE UNIQUE INDEX IF NOT EXISTS cases_app_id_idx ON test_cases(app_id,id);
CREATE TABLE IF NOT EXISTS test_suite_version_cases (
 app_id bigint NOT NULL, test_suite_version_id bigint NOT NULL, test_case_id bigint NOT NULL,
 case_snapshot jsonb NOT NULL,
 PRIMARY KEY(test_suite_version_id,test_case_id),
 FOREIGN KEY(app_id,test_suite_version_id) REFERENCES test_suite_versions(app_id,id),
 FOREIGN KEY(app_id,test_case_id) REFERENCES test_cases(app_id,id)
);
CREATE UNIQUE INDEX IF NOT EXISTS suite_cases_key_idx ON test_suite_version_cases(test_suite_version_id,(case_snapshot->>'case_key'));
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS app_version_id bigint;
ALTER TABLE test_runs ADD COLUMN IF NOT EXISTS test_suite_version_id bigint;
DO $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='runs_app_version_fk' AND conrelid='test_runs'::regclass) THEN
  ALTER TABLE test_runs
   ADD CONSTRAINT runs_app_version_fk FOREIGN KEY(app_id,app_version_id,app_version) REFERENCES app_versions(app_id,id,version),
   ADD CONSTRAINT runs_suite_version_fk FOREIGN KEY(app_id,test_suite_version_id) REFERENCES test_suite_versions(app_id,id),
   ADD CONSTRAINT runs_version_pair CHECK ((app_version_id IS NULL) = (test_suite_version_id IS NULL));
 END IF;
END;
$$;
