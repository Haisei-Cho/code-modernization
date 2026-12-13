## Spring Boot（新側）: 強化の観点

`cm harden` に記録する指摘の `category` の目安。

| 観点 | 見ること |
|---|---|
| 入力の検証 | `@Valid` の付け忘れ、`@RequestParam` を検証せず SQL や画面へ。`BindingResult` の無視 |
| SQL インジェクション | 文字列連結の SQL（`JdbcTemplate`、`@Query(nativeQuery)`、`EntityManager.createNativeQuery`）。パラメータ化する |
| XSS | Thymeleaf の `th:utext`、JSP の `<%= %>`、`escape="false"` |
| CSRF | `csrf().disable()` が理由なく入っていないか。更新系を GET で受けていないか |
| 認可 | URL ごとの `authorizeHttpRequests` の抜け、`@PreAuthorize` の付け忘れ。旧にあった権限判定の取りこぼし |
| マスアサインメント | エンティティを直接 `@ModelAttribute` で受けている（意図しないフィールドが書き換わる）。フォーム用のクラスに分ける |
| 設定 | Actuator の公開範囲、`spring.devtools`、デバッグログに入力値や個人情報が出ていないか |
| 依存 | 既知の脆弱性のある依存（`mvn dependency:tree`、`gradle dependencies` で確認） |
| Cookie | `HttpOnly` / `Secure` / `SameSite` の指定 |

強化でコードを変えたら、**必ず `cm migrate` で登録し直し、`cm verify` で比べ直す**。強化は挙動を変えないのが前提で、比較がそれを確かめる。
