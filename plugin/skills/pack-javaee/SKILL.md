---
name: pack-javaee
description: 旧システムの Java EE の入口を、配置記述子（web.xml、ejb-jar.xml、jboss.xml、weblogic-ejb-jar.xml、Axis の wsdd、jboss-service.xml）とアノテーションから機械的に洗い出す。サーブレット、直接開く JSP、メッセージ駆動 Bean、EJB のタイマー、JAX-RS・JAX-WS・Axis の Web サービス、Quartz のジョブ、TimerTask、シェルから起動する main、JBoss のサービスが入口になり、フィルターとリスナーはリクエストの前後で動く処理として機能に含まれる。EJB 2 のリモート・ローカルインターフェースから Bean クラスへの呼び出しもつなぐ。「画面以外の機能が一覧に出てこない」「バッチや Web サービスが漏れている」「EJB の先がつながらない」と言われたとき、web.xml や ejb-jar.xml のある旧コードの機能を洗い出すときに使う。
---

# Java EE パック

コンテナ（Web コンテナ、EJB コンテナ、スケジューラー）が呼ぶ処理を**入口**として洗い出す。画面のフレームワーク（例: Struts 1）の入口はそのパックが、メソッドどうしの呼び出しは Java パックが受け持つ。このパックの ID（`パス#メソッド名`）は Java パックと同じ書き方なので、入口から先は Java パックの地図でつながる。

## 自動で分かること

`scripts/detect.py`（標準ライブラリだけ）が読むもの:

| 入口・処理 | 根拠 | 入口のモジュール |
|---|---|---|
| サーブレット | web.xml の `servlet` / `@WebServlet`（プログラムのクラスだけ） | `web.xml#<servlet-name>` から `doGet` などへ dispatch |
| 直接開く JSP | Web ルートの JSP のうち、WEB-INF の外にあり、設定ファイル・Java・include のどれにも名前が出てこないもの（ようこそページは常に） | JSP のファイル |
| メッセージの受信 | ejb-jar.xml の `message-driven` / `@MessageDriven` | `#onMessage` |
| 定期実行 | `ejbTimeout`、`@Schedule`・`@Timeout`・`@Scheduled`、Quartz の `Job`、`TimerTask` | そのメソッド |
| Web サービス | JAX-RS（`@Path`、インターフェースに付いていれば実装クラス）、JAX-WS（`@WebService`）、Axis 1（wsdd の `service`） | そのメソッド |
| バッチ | `main` のあるクラスのうち、シェル・バッチファイル・crontab に完全な名前が書かれているもの | `#main` |
| サービス | jboss-service.xml の `mbean`（ソケットのサーバーなど、起動時に動き続けるもの） | クラスのファイル |
| フィルター・リスナー | web.xml の `filter` / `listener`、`@WebFilter` / `@WebListener` | interceptors（URL パターンに合う入口からつながる。リスナーは `/*`） |

EJB は、`remote` / `local` / `business-*` のインターフェースのメソッドから Bean クラスの同じ名前のメソッドへ、`home` / `local-home` の `create*` / `find*` から `ejbCreate*` / `ejbFind*` へ dispatch でつなぐ（EJB 2 の Bean はインターフェースを実装しないため、Java パックだけではつながらない）。

入口には `group`（サーブレット名、JAX-RS のパス、サービス名、クラス名）が付き、`cm features derive` はまとまりごとに機能の案を作る。

## gaps の読み方

- **ライブラリのサーブレット**: その URL で動く処理は、そのライブラリのパック（例: Struts 1 の ActionServlet はそのパックが読むので gaps に出ない）か、agent が調べる。
- **ライブラリのフィルター**（`注意:`）: 認証や文字コードの処理なら、該当する画面のシナリオで確かめる。
- 読み方の詳細と、ここで取れない入口の探し方は `references/discover.md` を参照する。
