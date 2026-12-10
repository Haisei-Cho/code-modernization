# MailReader end-to-end 検証チェックリスト（#9 / #24）

Struts 1 の MailReader を Spring Boot 4.2 + Java 21（Thymeleaf）へ移行する transform トラックを、**Windows 上の VS Code と Copilot CLI の両方**で最初から最後まで実行します。各項目は、成果物（ファイル）と runtime の出力で確認します。

## 準備

- [ ] `uv run python e2e/mailreader/setup.py --build` が成功する（DAO のテスト 13 件、`struts-mailreader.war`）
- [ ] Docker Desktop が起動している
- [ ] CLI：`copilot --plugin-dir <repo>/plugin --add-dir <repo>/plugin`（ワークフローも試す場合は `--experimental`）
  - `--add-dir` がないと、ワークスペースの外にあるランチャーの実行が毎回確認になります（`-p` では拒否されます）
  - `-p` で流すときは `--trust-folder` も付けます（付けないと hook が動きません）
- [ ] VS Code：`chat.pluginLocations` に `<repo>/plugin` を追加
- [ ] ワークスペース：`e2e/mailreader/workspace` を開く

## 第 1 段階（#9）

| # | コマンド（CLI の書き方） | 確認すること | CLI | VS Code |
|---|---|---|---|---|
| 1 | `/modernize-status` | 「次のコマンド: /modernize mailreader」（VS Code ではプラグイン名付き） | [ ] | [ ] |
| 2 | `/modernize mailreader` | 質問 UI → `analysis/mailreader/INTENT.md`、`.modernize/config.json`、道筋の表示 | [ ] | [ ] |
| 3 | `/modernize-preflight mailreader "Spring Boot 4.2 + Java 21"` | 5 つの質問、`buildenv detect` が Docker、`BUILD_CHECK.json` が成功、`PREFLIGHT.md` | [ ] | [ ] |
| 4 | `/modernize-assess mailreader` | subagent 3 つ、`assess check` に合格した `ASSESSMENT.md`、`REPORT.html` | [ ] | [ ] |
| 5 | ダッシュボード | セッション開始で自動起動、ステップ表示、コピーボタン、マップが読み書きで光る | [ ] | [ ] |

## 第 2 段階以降（#24）

| # | コマンド | 確認すること | CLI | VS Code |
|---|---|---|---|---|
| 6 | `/modernize-map mailreader` | 抽出スクリプト → `topology check` 合格 → `TOPOLOGY.html`（業務フローの再生） | [ ] | [ ] |
| 7 | `/modernize-extract-rules mailreader` | 深さの質問、抽出 → `rules check` → レフェリー → `BUSINESS_RULES.md`（CLI はワークフローでも） | [ ] | [ ] |
| 8 | `/modernize-review mailreader` | 質問 UI とダッシュボードのカードの両方で判定でき、`RULE_REVIEWS.md` に残る | [ ] | [ ] |
| 9 | `/modernize-brief mailreader` | JSP → Thymeleaf の確認、`brief check` 合格、`--approve` で承認 | [ ] | [ ] |
| 10 | `/modernize-transform mailreader` | ゲート → 計画の承認 → 特性テスト → 実装 → `modules test` が Docker（JDK 21）で全件成功 → Canary → `notes-check` 合格 | [ ] | [ ] |
| 11 | `/modernize-verify mailreader <パイロット>` | テストの再実行、Canary、開発ケースと新しい入力 10 件以上の比較 → `verify pack` で判定 | [ ] | [ ] |
| 12 | 残りのモジュール | `status` が transform → verify を交互に示し、最後に harden | [ ] | [ ] |
| 13 | `/modernize-harden mailreader` | 指摘、パッチ、`security check` 合格（パッチはドライランで当たる） | [ ] | [ ] |

## スモークテスト

| # | トラック | 確認すること | 結果 |
|---|---|---|---|
| S1 | uplift（Java 8 → 21） | `uplift workcopy` → `catalog-check` → 旧 JDK でのベースライン記録 → パイロット → `uplift diff` | [ ] |
| S2 | reimagine | `spec-check` → `architecture-check` → `reimagine approve` → 雛形（ワークフローか subagent） | [ ] |
| S3 | portfolio | `/modernize-assess --portfolio <dir>` → `portfolio.html` | [ ] |

## 記録

各ステップで、うまくいかなかったこと（ツール名や引数の違い、hook の動作、`${PLUGIN_ROOT}` の展開、質問 UI の挙動）をここに追記し、必要なら issue にします。

| 日付 | 環境 | ステップ | 内容 |
|---|---|---|---|
| 2026-12-10 | CLI（`-p`、Windows） | 1〜11 | `-p` のため質問 UI は未確認（回答はプロンプトで指定）。1〜10 は成功 |
| 2026-12-10 | CLI | 5 | `${PLUGIN_ROOT}` は展開される。ダッシュボード自動起動・読み取りの記録 OK。書き込み（`apply_patch`）が記録されなかった → #47 で修正 |
| 2026-12-10 | CLI | 4, 7 | プラグインの agent（legacy-analyst / security-auditor / business-rules-extractor）は subagent として呼べる |
| 2026-12-10 | CLI | 7 | ワークフロー拡張がワークスペース（git のサブフォルダ）に入り、読み込まれなかった → #48 でリポジトリのルートへ。`-p` では起動の承認が保存済みである必要あり（未確認） |
| 2026-12-10 | CLI | 8 | CLI の判定とダッシュボードのカードの判定が同じ `RULE_REVIEWS.md` に入る |
| 2026-12-10 | CLI | 10 | Docker（JDK 21）でテスト 7/7、Canary で 4 件失敗。新アプリを起動し、Thymeleaf の `/Welcome` を実際に取得 |
| 2026-12-10 | CLI | 11 | 1 回目：旧システムを試さずに「起動できない」→ PARTLY PROVEN。#49 で `verify serve` を追加。2 回目：新旧を起動して 10 件比較 → NOT PROVEN（`.do` の削除、リンク先、Struts の画像、空白）。相違の受け入れは人の判断 |
| 2026-12-10 | CLI | 全体 | モデルが git のルートをワークスペースと取り違える → #49 で全 skill に明記 |
| 2026-12-10 | CLI | 11 | バイト比較では空白や DOCTYPE だけで全件が相違 → #51 で `compare: html` を追加。日本語のリクエストで新が英語のままという本当の不具合が見つかった |
| 2026-12-10 | CLI | 12 | transform で日本語を修正（テスト 8/8、Canary 1 件失敗）。モデルが `.modernize/config.json` の JDK を 21 に書き換えた → 戻し、skill で禁止 |
| 2026-12-10 | CLI | 12 | verify が 127.0.0.1 の取得を URL 許可で拒否され、修正前の出力で比較 → #52 で `verify record`（ランタイムが新旧に送って保存）。以後、serve → record → stop → pack の流れで動作 |
| 2026-12-11 | CLI | 12 | 相違は人が 3 種類（URL の `.do`、Struts の画像、HTML5 の整理）を受け入れ。機械的な照合でロシア語が新では英語のままと判明（未修正） |
| 2026-12-11 | — | 12 以降 | CLI での流れの検証はここで終了（判断）。残りのモジュール、13（harden）、S1〜S3 は未実施 |
