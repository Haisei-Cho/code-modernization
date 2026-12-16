## Spring Boot（新側）: 比較できる状態にしておく

比較は、旧システムと同じシナリオを、新側の**起動中のアプリケーション**に対して実行して行う。プロジェクトを作ったら（modernize-migrate）、次の項目を `cm init --file` で新側のコンポーネントに登録する（初期設定では聞いていない）。

- **起動**: `commands.start` に起動コマンドを配列で登録する（例: `["./mvnw", "-q", "spring-boot:run"]`、Gradle なら `["./gradlew", "bootRun"]`）。`cm` は URL が応答しないときだけアプリケーションを起動し、終わったら停止する。起動に時間がかかる場合は `startTimeout`（秒）を増やす。
- **テスト用の設定**: 旧システムと同じ初期データで動くように、`test` プロファイルを分ける。接続先は環境変数名で指定し、値はファイルに書かない。
- **リセット**: データを更新するシナリオのために `commands.reset` を登録する。旧システムと**同じ初期データ**に戻ることが条件（片方だけが戻ると差異が出る）。
- **テストレポート**: `commands.test` が JUnit XML を出力する場所（Maven は `target/surefire-reports/*.xml`、Gradle は `build/test-results/test/*.xml`）を `testReports` に登録する。登録すると、`cm verify` がテストの件数を確認し、0 件の場合は失敗として扱う。
- **テストのコマンド**: `commands.test` に `["./mvnw", "-q", "test"]`（Gradle なら `["./gradlew", "test"]`）を登録する。
- **canary**: 登録するものはない。`cm verify` が、機能の実装（`src/test/` 以外の `.java` / `.kt`）の比較・条件・`return` を 1 行ずつ一時的に変えてテストを実行し、失敗するかを確かめて元に戻す（規則はこのパックの `pack.json` の `canary`）。コンパイルできない変更は、テストレポートが作られないので数に入れない。
