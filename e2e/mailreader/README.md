# e2e シナリオ: MailReader（Struts 1 → Spring Boot 4.2）

プラグイン全体の流れを確かめるための end-to-end シナリオです。レガシーシステムには、Apache Struts 1.3.10 のソースリリースに含まれる **MailReader** サンプル（Web アプリケーションと DAO モジュール）を使います。

## 準備

Python 3.14 以上と、ビルドする場合は Docker が必要です。リポジトリのルートで実行します。

```sh
# 取得して legacy/mailreader に配置する
uv run python e2e/mailreader/setup.py

# 配置したうえで、Docker（JDK 8 + Maven）でビルドとテストも行う
uv run python e2e/mailreader/setup.py --build
```

- ソースは `https://archive.apache.org/dist/struts/1.3.10/struts-1.3.10-src.zip` から取得し、SHA-256 で検証します。取得したファイルは `.cache/` に保存し、2 回目以降はそれを使います。
- 実行するたびに `workspace/legacy/mailreader/` を作り直すので、何度実行しても同じ結果になります。`workspace/` の `analysis/` と `modernized/` には手を触れません。
- `workspace/` と `.cache/` は git の管理外です。

## 配置されるもの

```
workspace/
└─ legacy/mailreader/
   ├─ pom.xml               ← e2e 用に追加した集約 POM（2 つのモジュールをまとめてビルドする）
   ├─ mailreader-dao/       ← DAO モジュール（JUnit のテストあり）
   └─ apps/
      ├─ pom.xml            ← 元の struts-apps 親 POM（Maven Central にないため同梱）
      └─ mailreader/        ← Web アプリケーション（Action、ActionForm、JSP、struts-config.xml）
```

集約 POM 以外は、ソースリリースの中身そのままです。

## ビルドの中身

- イメージ: `maven:3.9.9-eclipse-temurin-8`
- コマンド: `mvn -B -ntp package`
- Maven のローカルリポジトリは Docker ボリューム `code-modernization-e2e-m2` にキャッシュします。

成功すると、DAO のテスト（13 件）が通り、`apps/mailreader/target/struts-mailreader.war` ができます。

## シナリオ

`workspace/` を Copilot のワークスペースとして開き、次の順に実行します（後続のチケットで手順を追加していきます）。

1. `/modernize-status` で、システム `mailreader` が見つかり、次のコマンドが `/modernize mailreader` になることを確認する
