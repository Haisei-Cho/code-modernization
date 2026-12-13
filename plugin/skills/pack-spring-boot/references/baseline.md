## Spring Boot（新側）: 比較できる状態にしておく

比較は、旧と同じシナリオを新側の**動いているアプリ**に当てて行う。次を先に整える。

- **起動**: `commands.start` に、起動コマンドを配列で登録する（例: `["./mvnw", "-q", "spring-boot:run"]`、Gradle なら `["./gradlew", "bootRun"]`）。`cm` は URL が応答しないときだけ起動し、終わったら止める。起動が遅いなら `startTimeout`（秒）を増やす。
- **試験用の設定**: 旧と同じ初期データで動くよう、`test` プロファイルを分ける。接続先は環境変数名で指定し、値をファイルに書かない。
- **リセット**: 更新を伴うシナリオのために `commands.reset` を登録する。旧と**同じ初期データ**に戻ること（片方だけ戻ると、差異が出る）。
- **試験の報告**: `commands.test` が JUnit XML を出す場所（Maven は `target/surefire-reports/*.xml`、Gradle は `build/test-results/test/*.xml`）を `testReports` に登録する。登録すると、`cm verify` が件数を確認し、0 件を失敗にする。
- **canary**: 試験が空振りしていないかを確かめるスクリプトを `commands.canary` に登録できる。実装を 1 か所わざと壊し、試験を走らせ、**落ちたら終了値 0**、そして必ず元に戻す。
