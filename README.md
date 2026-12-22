# Android Test Report Portal

Androidアプリの手動・自動テスト結果を記録するローカルWebアプリのベース実装です。
React + TypeScript / Go + Echo / PostgreSQL 17。要件定義は [docs/requirements.md](docs/requirements.md)、ER図・DB設計は [docs/er-diagram.md](docs/er-diagram.md)。
画面の使い方は [利用ガイド](frontend/src/docs/user-guide.md)、テストの考え方は [テストの基礎知識](frontend/src/docs/testing-basics.md)（どちらもアプリのサイドバー「ドキュメント」から開けます）。
設計判断は [docs/adr/](docs/adr/)、作業範囲は [docs/sow/](docs/sow/) に記録します。

## 起動

Docker Engine と Docker Compose v2 を用意し、このディレクトリで実行します。

```sh
cp .env.example .env   # 初回のみ。最初の管理者のIDとパスワード（8文字以上）を書く
docker compose up -d --build
curl --fail http://127.0.0.1:3000/api/health
```

ブラウザーでポート3000を開いてログインし、アプリ → テスト項目 → テスト実行を順に登録します。
初期データは自動投入しません。「アプリバージョン」を登録すると、実行時に対象のアプリバージョンを選ぶだけで、その版のテスト一式を使えます。
APIの `case_ids` または `case_keys` では、その一式から対象を選択できます。

```sh
docker compose down     # データを保持して停止
# docker compose down -v はDBと画像を削除するので通常は使わない
```

Compose はWeb（ポート3000）とAPI（ポート8080）を127.0.0.1にだけ公開し、DBは内部ネットワークに閉じています。
利用にはログインが必要です（[ADR-0002](docs/adr/0002-auth-and-attachment-deletion.md)）。最初の管理者は、ユーザーが1人もいないときの起動で
`.env` の `INITIAL_ADMIN_ID` / `INITIAL_ADMIN_PASSWORD` から作り、以後この値は使いません。ほかのユーザーと機械用トークンは画面の「管理」で追加します。
通信はHTTPのままなので、LANなどに公開する前にHTTPS化してください。
DBの既定資格情報はローカル開発用です。必要なら `.env` に `POSTGRES_PASSWORD` を設定してください
（接続文字列に使うため英数字を推奨）。既存ボリュームのパスワード変更は別途DB側の変更が必要です。
`PORT` で公開ポートを変更できます。

クラウド等のTLS検査プロキシ下では、信頼するCAバンドルのパスを
`BUILD_CA_FILE=/etc/ssl/certs/ca-certificates.crt` としてビルドに渡します。
CAはBuildKit secretでのみ使用し、イメージに埋め込みません。

既定値は Linux (Debian/Ubuntu系) のパスです。macOS には
`/etc/ssl/certs/ca-certificates.crt` が存在せず、`docker compose up` が
`failed to stat /etc/ssl/certs/ca-certificates.crt` で失敗します。
その場合は macOS のCAバンドルを指定してください。

```sh
BUILD_CA_FILE=/etc/ssl/cert.pem docker compose up -d
# 毎回指定したくない場合は .env に書く
echo 'BUILD_CA_FILE=/etc/ssl/cert.pem' >> .env
```

Homebrew の `ca-certificates` を使う場合は
`/opt/homebrew/etc/ca-certificates/cert.pem` も指定できます。
社内プロキシ等の独自CAが必要な場合は、そのCAを含むバンドルファイルを指定してください。

## 実装済み

- アプリ登録・切り替え、ケース追加／編集／無効化／再有効化
- カテゴリ、手順、期待結果、手動／自動／両対応のケース定義
- 手動／自動の実行回と環境情報、4種類の結果・実際の結果・コメント
- ケースごとの過去履歴、実行開始日時による直近2回の比較
- ケースの実行時スナップショット、ケース／結果の編集前後の追記履歴
- 結果を履歴の状態に復元（復元操作も新たな履歴として記録）
- 画像（PNG/JPEG/WebP、10MB）の添付と表示、ログ等の添付（テキスト/JSON/XML 20MB、ZIP 50MB、MP4 100MB）とプレビュー・ダウンロード（複数可、ローカル永続ボリューム）
- 一覧の検索、結果・方法による絞り込み、実行履歴の日付・方法・端末名・Androidバージョンによる絞り込み
- テスト項目・実行履歴のCSVエクスポート・インポート（UTF-8、事前確認つき、全件まとめて反映。ファイル名はアプリ名と出力日時）
- ログイン、一般／管理者の権限、APIとMCP用の機械用トークン、操作履歴
- 添付の削除申請（申請した時点で非表示）と、管理者の承認による完全な削除
- DBヘルスチェック、DBと画像の永続化、バックアップ

自動テストは構造化API、AIエージェントはMCPサーバーから登録できます。Excelとの受け渡しはCSVで行います。
Maestro実行・専用レポート変換、添付ファイルのインポート・エクスポート、添付の世代管理は未実装です。テスト項目の復元は履歴を参照して手動編集します。

## AIエージェント連携（MCP）

`mcp/` に Claude Code などから使う MCP サーバー（stdio）があります。
実行回の作成 → 結果登録 → スクリーンショット・ログ添付 → 終了を、操作を絞ったツールで行えます。

```sh
cd mcp && go build -o ../.local/bin/ledger-mcp .
```

テストするプロジェクトの `.mcp.json` に追加します。

```json
{
  "mcpServers": {
    "test-report-portal": {
      "command": "/path/to/TestReportPortal/.local/bin/ledger-mcp",
      "env": { "LEDGER_URL": "http://127.0.0.1:3000", "LEDGER_ACTOR": "Claude Code", "LEDGER_TOKEN": "trp_..." }
    }
  }
}
```

`LEDGER_TOKEN` は、管理者が画面の「管理 → 機械用トークン」で発行します。
ツール一覧・環境変数・添付を許可するディレクトリの設定は [docs/mcp.md](docs/mcp.md)。

## 開発

Composeによる一括起動が標準です。webコンテナはビルド済みのファイルを配信するだけなので、
フロントの変更を反映するには `docker compose build web` が必要です。
フロントを開発するときは、webコンテナを使わずローカルのVite（ホットリロード）で動かします。
Nodeのバージョンは `frontend/mise.toml` で固定しています（Dockerfileと同じ版）。

```sh
cd frontend
mise install             # 初回のみ
npm ci                   # 初回と、依存を更新したとき
npm start                # DB・API・画面をまとめて起動 → http://localhost:5173
```

| コマンド | 内容 |
|---|---|
| `npm start` | `backend` と `dev` を続けて実行 |
| `npm run backend` | DBとAPIだけをDockerでビルド・起動し、APIを127.0.0.1:8080に公開（バックエンドの変更後もこれ） |
| `npm run dev` | 画面だけを起動（`/api` は127.0.0.1:8080へ中継）。このPCからだけ開ける |
| `npm run dev:lan` | 同じ画面をLANにも公開する。HTTPのためパスワードが暗号化されずに流れる点に注意 |
| `npm run build` | TypeScript + 本番ビルド |

Ctrl+C で止まるのは画面だけです。DBとAPIも止めるときは、リポジトリ直下で `docker compose stop` を実行します。

APIを別の場所で動かす場合は `API_PROXY_TARGET` で中継先を指定します。
Nodeのバージョンを上げるときは `frontend/mise.toml` と `frontend/Dockerfile` を揃えてください。

バックエンドはGo 1.25以上。`backend` で `go mod download; go run .`。
`DATABASE_URL`、`LISTEN_ADDR`（既定127.0.0.1:8080）、`STORAGE_DIR` を環境変数で指定できます。
DBは起動前に利用可能にしておきます。標準ComposeはDBのホストポートを公開しないため、
個別開発時はローカルのDBを用意するか、自分のCompose overrideでループバックに公開してください。
スキーマは初回起動時に `backend/schema.sql` から作成されます。
現在は初版のスキーマ作成のみで、既存テーブルを変更するマイグレーションはまだありません。

## 検証

```sh
LEDGER_LOGIN_ID=... LEDGER_PASSWORD=... python3 scripts/smoke.py   # 管理者のIDとパスワード
```

起動済みのポート3000に対し、登録・スナップショット・比較・訂正・復元・画像・ログ添付・入力制約・
アプリ間分離・無効化・ログインと権限・添付の削除を検証します。専用の `Smoke ...` / `Other ...` アプリと、検証後に無効化するユーザーを追加します。
既存データは削除しません。接続先変更は `LEDGER_URL` を指定してください。

ブラウザーによる操作検証（同じく検証用アプリを追加）：

```sh
cd frontend
npm ci
npx playwright install chromium  # システムのChromiumを利用する場合は不要
LEDGER_LOGIN_ID=... LEDGER_PASSWORD=... npm run test:e2e
```

`CHROMIUM_PATH` でブラウザー実行ファイルを指定できます。
日本語のファイル名でダウンロードを検証するため、UTF-8ロケール（例 `LANG=C.UTF-8`）で実行してください。
デスクトップ／モバイルのスクリーンショットは `.local/` に保存します。

## バックアップと復元

```sh
bash scripts/backup.sh             # .local/backups/<日時> に保存
# 任意の保存先を引数に指定可能。DBと画像の整合性のためAPIを短時間停止する
```

承認して削除した添付も、それより前のバックアップには残ります。不要になったバックアップは消してください。

復元先は新規の空環境を推奨します。既存データへの復元は上書き操作なので、必ず先にバックアップを取ってください。

```sh
docker compose up -d db
docker compose stop api
docker compose exec -T db pg_restore -U ledger -d ledger --clean --if-exists --no-owner < BACKUP/database.dump
docker compose run --rm --no-deps -T --user 0 --entrypoint tar api -C /data/attachments -xzf - < BACKUP/attachments.tar.gz
docker compose run --rm --no-deps -T --user 0 --entrypoint chown api -R 10001:10001 /data/attachments
docker compose up -d
```

バックアップにはテスト結果・端末情報・画像が含まれます。保存先は運用に合わせて保護してください。
APIの使い方は [docs/api.md](docs/api.md)、MCPサーバーは [docs/mcp.md](docs/mcp.md)。
