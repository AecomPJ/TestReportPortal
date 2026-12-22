const { chromium } = require("playwright");
const assert = require("node:assert/strict");
(async () => {
  const output = require("path").resolve(__dirname, "../../.local");
  require("fs").mkdirSync(output, { recursive: true });
  const browser = await chromium.launch({
    executablePath:
      process.env.CHROMIUM_PATH ||
      (require("fs").existsSync("/usr/bin/chromium")
        ? "/usr/bin/chromium"
        : undefined),
    headless: true,
    args: ["--no-sandbox"],
  });
  const page = await browser.newPage({
    viewport: { width: 1440, height: 1000 },
  });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const checkDocs = async () => {
    await page
      .getByRole("button", { name: "? ドキュメント", exact: true })
      .click();
    await page.locator(".docs .doc-body h1").waitFor();
    for (const title of ["利用ガイド", "テストの基礎知識"]) {
      await page.getByRole("button", { name: title, exact: true }).click();
      await page
        .locator(".doc-body")
        .getByRole("heading", { level: 1, name: new RegExp(title) })
        .waitFor();
    }
    assert.equal(await page.locator(".heading").count(), 0);
    assert.equal(
      await page.getByRole("heading", { name: "最初のアプリを登録しましょう" }).count(),
      0,
    );
  };
  const base = process.env.LEDGER_URL || "http://127.0.0.1:3000";
  const loginID = process.env.LEDGER_LOGIN_ID,
    password = process.env.LEDGER_PASSWORD;
  if (!loginID || !password)
    throw Error("LEDGER_LOGIN_ID と LEDGER_PASSWORD に管理者のIDとパスワードを設定してください");
  const login = async (target, id, secret) => {
    await target.getByLabel("ログインID").fill(id);
    await target.getByLabel("パスワード").fill(secret);
    await target.getByRole("button", { name: "ログイン", exact: true }).click();
  };
  await page.goto(base);
  await login(page, loginID, "wrong-password");
  await page.getByText("IDまたはパスワードが違います").waitFor();
  await login(page, loginID, password);
  await page.getByRole("button", { name: "ログアウト" }).waitFor();
  // Exercise the no-app state without relying on an empty database.
  await page.route("**/api/apps", (route) => route.fulfill({ json: [] }));
  await page.goto(process.env.LEDGER_URL || "http://127.0.0.1:3000");
  await page.getByRole("heading", { name: "最初のアプリを登録しましょう" }).waitFor();
  await checkDocs();
  await page.getByRole("button", { name: /テスト一覧/ }).click();
  await page.getByRole("heading", { name: "最初のアプリを登録しましょう" }).waitFor();
  await page.unroute("**/api/apps");
  await page.goto(process.env.LEDGER_URL || "http://127.0.0.1:3000");
  await page.getByRole("button", { name: "＋ アプリを追加" }).click();
  let dialog = page.getByRole("dialog");
  await dialog.getByLabel("アプリ名").fill("UI検証 " + Date.now());
  await dialog.getByLabel("パッケージ名").fill("com.example.ledger");
  await dialog.getByRole("button", { name: "保存する" }).click();
  await dialog.waitFor({ state: "detached" });
  await page.getByRole("button", { name: "アプリ情報を編集" }).click();
  dialog = page.getByRole("dialog");
  const renamed = "UI検証（編集後） " + Date.now();
  await dialog.getByLabel("アプリ名").fill(renamed);
  await dialog.getByLabel("説明").fill("編集UIの確認");
  await dialog.getByRole("button", { name: "保存する" }).click();
  await dialog.waitFor({ state: "detached" });
  await page.getByRole("heading", { level: 1, name: renamed }).waitFor();
  await page.getByText("編集UIの確認").waitFor();
  await checkDocs();
  for (const tabName of [/テスト一覧/, /実行履歴/]) {
    await page.getByRole("button", { name: tabName }).click();
    await page.getByRole("heading", { level: 1, name: renamed }).waitFor();
    assert.equal(await page.locator(".heading").count(), 1);
    for (const name of ["アプリ情報を編集", "＋ テスト実行を作成"]) {
      assert.equal(await page.getByRole("button", { name, exact: true }).count(), 1);
    }
  }
  await page.getByRole("button", { name: /テスト一覧/ }).click();
  await page.getByRole("button", { name: "＋ テスト項目を追加" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("識別子").fill("UI-001");
  await dialog.getByLabel("カテゴリ").fill("基本操作");
  await dialog.getByLabel("テスト項目名").fill("ログイン画面が表示される");
  await dialog.getByLabel("手順").fill("アプリを起動する");
  await dialog.getByLabel("期待結果").fill("ログイン画面を表示する");
  await dialog.getByRole("button", { name: "保存する" }).click();
  await dialog.waitFor({ state: "detached" });
  await page.getByRole("button", { name: "＋ テスト実行を作成" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("アプリのバージョン").fill("1.0.0");
  await dialog.getByLabel("端末名").fill("Pixel 9");
  await dialog.getByLabel("実行者").fill("UI検証");
  await dialog.getByRole("button", { name: "保存する" }).click();
  await dialog.waitFor({ state: "detached" });
  await page.getByRole("button", { name: "結果を記録・編集" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("結果", { exact: true }).selectOption("passed");
  await dialog.getByLabel("実際の結果").fill("期待どおりログイン画面を表示");
  await dialog.getByRole("button", { name: "保存する" }).click();
  await dialog.waitFor({ state: "detached" });
  await page.locator(".result .badge.passed").waitFor();
  // Deletion: request hides the attachment, rejecting restores it, approving removes it.
  const png = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aX1sAAAAASUVORK5CYII=",
    "base64",
  );
  await page
    .locator('.upload input[type="file"]')
    .setInputFiles({ name: "face.png", mimeType: "image/png", buffer: png });
  await page.locator(".attachment img").waitFor();
  const requestDeletion = async () => {
    await page.getByRole("button", { name: "削除を申請" }).click();
    dialog = page.getByRole("dialog");
    await dialog.getByLabel(/削除の理由/).fill("顔が写っている");
    await dialog.getByRole("button", { name: "申請して非表示にする" }).click();
    await dialog.waitFor({ state: "detached" });
    await page.locator(".attachment-hidden").waitFor();
    assert.equal(await page.locator(".attachment img").count(), 0);
    await page.getByRole("button", { name: /⚙ 管理/ }).click();
  };
  const pendingItem = page
    .locator(".deletion")
    .filter({ has: page.getByRole("button", { name: "承認して削除" }) });
  await requestDeletion();
  await pendingItem.first().waitFor();
  await page.screenshot({ path: require("path").join(output, "admin-deletions.png"), fullPage: true });
  await pendingItem.first().getByRole("button", { name: "却下して元に戻す" }).click();
  await pendingItem.first().waitFor({ state: "detached" });
  await page.getByRole("button", { name: /実行履歴/ }).click();
  await page.locator(".attachment img").waitFor();
  await page.screenshot({ path: require("path").join(output, "run-attachment.png"), fullPage: true });
  await requestDeletion();
  page.once("dialog", (d) => d.accept());
  await pendingItem.first().getByRole("button", { name: "承認して削除" }).click();
  await pendingItem.first().waitFor({ state: "detached" });
  for (const name of ["ユーザー", "機械用トークン", "操作履歴"]) {
    await page.getByRole("button", { name, exact: true }).click();
    await page.locator(".admin tbody tr, .admin-form").first().waitFor();
  }
  await page.getByRole("cell", { name: "添付の削除を承認" }).first().waitFor();
  // A member sees neither the admin page nor anything after being deactivated.
  const memberID = "ui-" + Date.now();
  await page.getByRole("button", { name: "ユーザー", exact: true }).click();
  await page.locator(".admin").getByLabel("ログインID").fill(memberID);
  await page.getByLabel("初期パスワード").fill("ui-member-pass");
  await page.getByRole("button", { name: "ユーザーを追加" }).click();
  const memberRow = page.getByRole("row").filter({ hasText: memberID });
  await memberRow.waitFor();
  const other = await (await browser.newContext()).newPage();
  other.on("pageerror", (e) => errors.push(e.message));
  await other.goto(base);
  await login(other, memberID, "ui-member-pass");
  await other.getByRole("button", { name: "ログアウト" }).waitFor();
  assert.equal(await other.getByRole("button", { name: /⚙ 管理/ }).count(), 0);
  await memberRow.getByRole("button", { name: "無効化" }).click();
  await memberRow.getByRole("button", { name: "有効化" }).waitFor();
  await other.reload();
  await other.getByRole("button", { name: "ログイン", exact: true }).waitFor();
  await page.getByRole("button", { name: /実行履歴/ }).click();
  assert.equal(await page.locator(".attachment, .attachment-hidden").count(), 0);
  await page.getByRole("button", { name: "編集履歴・復元" }).click();
  await page
    .getByRole("dialog")
    .locator("strong")
    .filter({ hasText: "updated" })
    .waitFor();
  await page.getByRole("button", { name: "閉じる", exact: true }).click();
  await page.getByRole("button", { name: /テスト一覧/ }).click();
  await page.locator("table .badge.passed").waitFor();
  await page.getByRole("button", { name: "＋ テスト実行を作成" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("実行方法").selectOption("automated");
  await dialog.getByRole("button", { name: "保存する" }).click();
  await dialog.waitFor({ state: "detached" });
  await page.getByRole("button", { name: "結果を記録・編集" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("結果", { exact: true }).selectOption("failed");
  await dialog.getByLabel("コメント").fill("ネットワークエラーを確認");
  await dialog.getByRole("button", { name: "保存する" }).click();
  await dialog.waitFor({ state: "detached" });
  await page.getByRole("button", { name: /テスト一覧/ }).click();
  await page.locator("table .badge.failed").waitFor();
  await page.locator("table .badge.passed").waitFor();
  // CSV: export cases, edit a title, preview the import, apply it, then export run history.
  const fs = require("fs"),
    path = require("path");
  let [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "エクスポート" }).click(),
  ]);
  if (!/_テスト項目_\d{8}_\d{6}\.csv$/.test(download.suggestedFilename()))
    throw Error("Unexpected file name " + download.suggestedFilename());
  const exported = path.join(output, "cases.csv");
  await download.saveAs(exported);
  const csv = fs.readFileSync(exported, "utf8");
  if (!csv.startsWith("\ufeffcase_key,")) throw Error("CSV header/BOM missing");
  if (
    !/\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}/.test(csv)
  )
    throw Error("CSVの日時にUTCオフセットがありません");
  const edited = path.join(output, "cases-edited.csv");
  fs.writeFileSync(
    edited,
    csv.replace("ログイン画面が表示される", "ログイン画面が表示される（CSV）"),
  );
  await page.getByRole("button", { name: "インポート" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("CSVファイル").setInputFiles(edited);
  await dialog.getByRole("button", { name: "事前確認" }).click();
  await dialog.getByText(/更新 1\s*件/).waitFor();
  await dialog
    .getByText("ログイン画面が表示される（CSV）", { exact: false })
    .waitFor();
  // 反映リクエストを保留し、処理中のEscapeでダイアログが閉じないことを確認する。
  let releaseApply;
  const applyGate = new Promise((resolve) => {
    releaseApply = resolve;
  });
  let markApplyPending;
  const applyPending = new Promise((resolve) => {
    markApplyPending = resolve;
  });
  await page.route("**/cases/import?*", async (route) => {
    markApplyPending();
    await applyGate;
    await route.continue();
  });
  await dialog.getByRole("button", { name: "反映する" }).click();
  let applyTimeout;
  try {
    await Promise.race([
      applyPending,
      new Promise((_, reject) => {
        applyTimeout = setTimeout(() => {
          reject(new Error([
            "反映リクエストが送信されませんでした",
            ...errors,
          ].join("\n")));
        }, 10000);
        applyTimeout.unref();
      }),
    ]);
  } finally {
    clearTimeout(applyTimeout);
  }
  await page.keyboard.press("Escape");
  if (
    !(await dialog.isVisible()) ||
    !(await dialog.getByRole("button", { name: "キャンセル", exact: true }).isDisabled())
  )
    throw Error("反映中にインポート画面が閉じました");
  releaseApply();
  await dialog.getByText("反映しました").waitFor();
  await page.unroute("**/cases/import?*");
  await dialog.getByRole("button", { name: "閉じる" }).click();
  await dialog.waitFor({ state: "detached" });
  await page.getByText("ログイン画面が表示される（CSV）").first().waitFor();
  await page.getByRole("button", { name: /実行履歴/ }).click();
  [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "エクスポート" }).click(),
  ]);
  if (!/_実行履歴_\d{8}_\d{6}\.csv$/.test(download.suggestedFilename()))
    throw Error("Unexpected file name " + download.suggestedFilename());
  // Versions: the test list shows one version at a time, and changes stay in that version.
  await page.getByRole("button", { name: /テスト一覧/ }).click();
  const versionSelect = page.locator(".version-bar select");
  const caseRow = (key) => page.locator("#case-list tbody tr").filter({ hasText: key });
  const listHeading = (name) =>
    page.getByRole("heading", { level: 2, name, exact: true }).waitFor();
  const registerVersion = async (name) => {
    await page.getByRole("button", { name: "＋ アプリバージョンを登録" }).click();
    dialog = page.getByRole("dialog");
    await dialog.getByLabel(/アプリバージョン/).fill(name);
    await dialog.getByRole("button", { name: "保存する" }).click();
    await dialog.waitFor({ state: "detached" });
    await listHeading(`${name} のテスト一覧`);
    await caseRow("UI-001").waitFor();
  };
  await registerVersion("v1.0");
  await page.getByRole("button", { name: "＋ テスト項目を追加" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("識別子").fill("UI-002");
  await dialog.getByLabel("テスト項目名").fill("設定画面が表示される");
  await dialog.getByLabel("手順").fill("設定を開く");
  await dialog.getByLabel("期待結果").fill("設定画面を表示する");
  await dialog.getByRole("button", { name: "保存する" }).click();
  await dialog.waitFor({ state: "detached" });
  await caseRow("UI-002").waitFor();
  await registerVersion("v1.1");
  await caseRow("UI-002").getByRole("button", { name: "除外" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "除外する" }).click();
  await caseRow("UI-002").waitFor({ state: "detached" });
  await caseRow("UI-001").getByRole("button", { name: "編集" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("テスト項目名").fill("v1.1のログイン画面");
  await dialog.getByRole("button", { name: "保存する" }).click();
  await dialog.waitFor({ state: "detached" });
  await caseRow("v1.1のログイン画面").waitFor();
  await page.getByRole("button", { name: "＋ テスト実行を作成" }).click();
  dialog = page.getByRole("dialog");
  assert.equal(await dialog.getByLabel("アプリのバージョン").inputValue(), "v1.1");
  await dialog.getByLabel("Androidバージョン").fill("OS15");
  await dialog.getByRole("button", { name: "保存する" }).click();
  assert.equal(
    await dialog.getByLabel("Androidバージョン").evaluate((e) => e.checkValidity()),
    false,
  );
  await dialog.getByLabel("Androidバージョン").fill("15");
  await dialog.getByRole("button", { name: "保存する" }).click();
  await dialog.waitFor({ state: "detached" });
  await page.getByRole("button", { name: "結果を記録・編集" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("結果", { exact: true }).selectOption("passed");
  await dialog.getByRole("button", { name: "保存する" }).click();
  await dialog.waitFor({ state: "detached" });
  await page.getByRole("button", { name: /テスト一覧/ }).click();
  await listHeading("v1.1 のテスト一覧");
  await caseRow("UI-001").locator(".badge.passed").waitFor();
  await versionSelect.selectOption({ label: "v1.0" });
  await listHeading("v1.0 のテスト一覧");
  await caseRow("UI-002").waitFor();
  await caseRow("ログイン画面が表示される").waitFor();
  assert.equal(await page.locator("#case-list .badge").count(), 0);
  assert.deepEqual(await versionSelect.locator("option").allInnerTexts(), ["v1.1", "v1.0"]);
  await versionSelect.selectOption({ label: "v1.1" });
  await caseRow("UI-001").locator(".badge.passed").waitFor();
  // CSV follows the selected version.
  [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "エクスポート" }).click(),
  ]);
  const versionCSV = path.join(output, "cases-version.csv");
  await download.saveAs(versionCSV);
  const versionText = fs.readFileSync(versionCSV, "utf8");
  assert.ok(versionText.includes("v1.1のログイン画面") && !versionText.includes("UI-002"));
  fs.writeFileSync(versionCSV, versionText.replace("v1.1のログイン画面", "v1.1のログイン画面（CSV）"));
  await page.getByRole("button", { name: "インポート" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByRole("heading", { name: "v1.1 のテスト項目のインポート" }).waitFor();
  await dialog.getByLabel("CSVファイル").setInputFiles(versionCSV);
  await dialog.getByRole("button", { name: "事前確認" }).click();
  await dialog.getByText(/更新 1\s*件/).waitFor();
  await dialog.getByRole("button", { name: "反映する" }).click();
  await dialog.getByText("反映しました").waitFor();
  await dialog.getByRole("button", { name: "閉じる" }).click();
  await caseRow("v1.1のログイン画面（CSV）").waitFor();
  await page.screenshot({
    path: require("path").join(output, "desktop.png"),
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({
    path: require("path").join(output, "mobile.png"),
    fullPage: true,
  });
  if (
    await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)
  )
    throw Error("Mobile page overflow");
  if (errors.length) throw Error(errors.join("\n"));
  console.log(
    "PASS: login, member restrictions, attachment deletion request/reject/approve, documentation with/without an app, unique management headings/actions, UI app/case/run registration, result edit, history, recent comparison, CSV export/import, per-version test list, mobile layout; no browser errors",
  );
  await browser.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
