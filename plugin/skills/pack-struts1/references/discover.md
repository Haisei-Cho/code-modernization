## Struts 1: 機能の洗い出し

### 入口の見つけ方

1. `web.xml` で `ActionServlet` に割り当てられた `servlet-mapping`（`*.do` や `/do/*`）。外部から見える URL の形はここで決まる。
2. 同じ servlet の `init-param` の `config`。**複数定義されていることがある**（`config/admin` のように `config/<名前>` がモジュールを表し、その名前が URL の接頭辞になる）。見落とすと、そのモジュールの機能がまるごと一覧から漏れる。
3. 各 `struts-config.xml` の `action-mappings/action`。`path` が URL、`type` が Action クラス、`name` が ActionForm、`input` が入力エラー時の戻り先を表す。

`detect.py` はこのほかに、次の対応も機械的に解決する。

- **遷移先の action**: `/order/edit.do` のような URL を action のパスに直して探す。モジュール内の相対パス、`module` 属性、別モジュールの接頭辞付きのパスも見る。`?method=cancel` のように DispatchAction のメソッドを指定した遷移は、そのメソッドの入口にだけつなぐ。
- **遷移先の JSP**: モジュールのフォルダ、web ルートの順に探す（同じ名前の JSP がほかのフォルダにあっても取り違えない）。
- **Spring が作る Action**: `type` が `DelegatingActionProxy` の action と、`controller` が `DelegatingRequestProcessor` の設定ファイルの action は、URL のパス（モジュールの接頭辞付き）と同じ名前の Spring の bean を Action とする（`parent` もたどる）。
- **画面の部品**: Tiles の `extends` と `put`、JSP の `<%@ include %>`・`<jsp:include>`・`<c:import>`・`<tiles:insert>`。

`gaps` に出る「ワイルドカード」「ソースが見つかりません」「parameter があるが標準の DispatchAction ではない」「Spring の bean が見つからない」「実行時に決まる include」は、**人に聞くべき質問**として G2 に回す。

### 1 つの action が複数の機能になる場合

`DispatchAction` 系では、1 つの `path` が `parameter` の値によって複数の操作に分かれる。例: `/order.do?method=cancel` と `?method=confirm`。**利用者の目的が異なれば別の機能**として数える。`path` 単位で数えると機能数を少なく見積もり、シナリオも不足する。

| 種類 | 分岐の仕組み | 注意点 |
|---|---|---|
| `DispatchAction` | リクエストパラメータ（`parameter` 属性で指定した名前）の値がメソッド名になる | public メソッドがすべて操作とは限らない。画面から実際に呼ばれるものだけを機能にする |
| `LookupDispatchAction` | 値は**ボタンの表示名のリソースキー**。`getKeyMethodMap()` でメソッドを逆引きする | 表示言語を変えると送信される値も変わる。シナリオの `headers` で `Accept-Language` を固定する |
| `MappingDispatchAction` | action ごとにメソッドが固定（`parameter` がメソッド名） | action の数だけ操作がある |
| 独自の基底クラス | 実装次第 | `execute` の中身を読む。`detect.py` は `gaps` に出す |

`unspecified()`（パラメータがないときに呼ばれる）と `cancelled()` も、利用者が到達できる操作である。

### 機能のまとめ方

- 一連の画面遷移（一覧 → 入力 → 確認 → 完了）は、利用者の目的が 1 つなら 1 つの機能にする。`forward` / `input` の依存関係を手がかりに、目的ごとにまとめる。
- 「検索」と「検索結果のダウンロード」のように、**独立して検証できる目的は分ける**。
- ログイン、ログアウト、言語切り替え、メニューのような共通の入口は、独立した機能にするか、ほかの機能から使われる共有モジュールとして扱うかを決める（それ自体で利用者に成果を返すなら機能にする）。

### 設定に隠れた挙動（見落とすとベースラインに入らない）

| 設定箇所 | 隠れている挙動 |
|---|---|
| `action` の `scope`（**既定は session**） | ActionForm がリクエストをまたいで残る。前回の入力値が次の画面に表示される、複数タブで値が混ざる |
| `action` の `validate`（既定は true）と `input` | 入力エラー時にどこへ戻るか。`validate="false"` の action では入力チェックが行われない |
| `action` の `roles` | コンテナ認証（`isUserInRole`）による制御。アプリ側のログイン判定とは別物 |
| `global-forwards` / `global-exceptions` | action に書かれていない遷移とエラー画面 |
| `plug-in`（Validator、Tiles、独自のもの） | 起動時の初期化やデータ読み込み |
| `controller`・`message-resources` | 文字コード、ロケール、メッセージリソース |
| `validation.xml` / `validator-rules.xml` | 入力チェックの内容（`depends`、`page`、`indexedListProperty`）。サーバー側とクライアント側（`html:javascript`）の両方がある |
| Tiles の `definition`（`extends`） | 画面レイアウトの継承と、部品ごとの JSP |

### 機能一覧の証拠レベル

資料（機能一覧・画面一覧）、コード（`detect.py` が見つけた入口）、実際の動作（旧システムを巡回して得たメニューとリンク）の 3 つを照合する。**「コードにはあるが、実際の動作では到達できない」action は廃止済みの可能性が高い**ため、G2 で確認する。逆に、実際の動作では到達できるのに `detect.py` が見つけていない URL があれば、ワイルドカードや動的なマッピングを疑う。
