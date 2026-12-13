## Spring Boot（新側）: セキュリティ強化の観点

`cm harden` に記録する指摘の `category` の目安。

| 観点 | 確認すること |
|---|---|
| 入力チェック | `@Valid` の付け忘れ、`@RequestParam` の値をチェックせずに SQL や画面に渡していないか、`BindingResult` を無視していないか |
| SQL インジェクション | 文字列連結で組み立てた SQL（`JdbcTemplate`、`@Query(nativeQuery = true)`、`EntityManager.createNativeQuery`）。パラメータ化する |
| XSS | Thymeleaf の `th:utext`、JSP の `<%= %>`、`escape="false"` |
| CSRF | 正当な理由なく CSRF 対策を無効にしていないか（`csrf(AbstractHttpConfigurer::disable)` や `csrf().disable()`）。更新処理を GET で受け付けていないか |
| 認可 | URL ごとの `authorizeHttpRequests` の設定漏れ、`@PreAuthorize` の付け忘れ。旧システムにあった権限チェックの取りこぼし |
| マスアサインメント | エンティティを `@ModelAttribute` で直接受け取っている（意図しないフィールドまで書き換えられる）。フォーム専用のクラスに分ける |
| 設定 | Actuator の公開範囲、`spring.devtools` の有効化、デバッグログに入力値や個人情報が出ていないか |
| 依存ライブラリ | 既知の脆弱性がある依存ライブラリ（`mvn dependency:tree`、`gradle dependencies` で確認） |
| Cookie | `HttpOnly` / `Secure` / `SameSite` の指定 |

セキュリティ強化でコードを変更したら、**必ず `cm migrate` で登録し直し、`cm verify` で比較し直す**。セキュリティ強化は挙動を変えないことが前提であり、それを確かめるのが比較である。
