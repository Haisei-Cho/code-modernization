# パックの仕様

パックは「特定の技術に関する知識」を、コアを変更せずに追加するための skill である。旧側（`legacy`）、新側（`target`）、特定の組み合わせ用（`combination`）の 3 種類がある。

## 配置場所

| 場所 | 用途 |
|---|---|
| `plugin/skills/pack-<id>/` | プラグインに同梱するパック（検出スクリプトを実行してよい） |
| `<作業フォルダ>/.github/skills/pack-<id>/` | プロジェクト固有のパック。検出スクリプトは、`config.trustedPacks` に ID を入れた場合だけ実行する |

`<id>` には小文字・数字・`-` だけを使う。フォルダ名から `pack-` を除いた部分と、`pack.json` の `id` を一致させる。

## 構成

```
pack-<id>/
├── SKILL.md          必須。name は pack-<id>。説明文には「いつ使うか」を具体的に書く（自動読み込みの決め手になる）
├── pack.json         必須。コアが読み込む宣言（後述）
├── references/       段階ごとのガイド（discover / baseline / migrate / verify / harden）。SKILL.md から案内する
└── scripts/
    └── detect.py     任意。読み取り専用で、決定的な結果を返す検出スクリプト
```

## pack.json

```json
{
  "schema": 1,
  "id": "struts1",
  "version": "1.0.0",
  "side": "legacy",
  "title": "Apache Struts 1",
  "detect": {
    "stack": ["struts 1", "struts v1"],
    "files": ["*/struts-config.xml", "*/struts-config-*.xml"]
  },
  "phases": {
    "discover": "references/discover.md",
    "baseline": "references/baseline.md",
    "migrate":  "references/migrate.md",
    "verify":   "references/verify.md",
    "harden":   "references/harden.md"
  },
  "questions": ["ActionServlet の URL パターンと、独自の RequestProcessor の有無を教えてください。"],
  "normalize": [
    {"name": "jsessionid", "applies": ["url", "location", "body"], "pattern": ";jsessionid=[A-Za-z0-9._-]+", "replace": ""}
  ],
  "requires": [],
  "tools": {"detect": "scripts/detect.py"}
}
```

| 項目 | 意味 |
|---|---|
| `side` | `legacy` / `target` / `combination`（`combination` の場合は `requires` が必須） |
| `detect.stack` | G1 で人が答えた技術名（`component.stack`）に語の境界付きで一致すれば、パックが有効になる（「Struts 1」は「Struts 10」には一致しない） |
| `detect.files` | 旧コード内のファイルがこのパターン（`fnmatch`、大文字・小文字を区別しない）に一致すれば、パックが有効になる |
| `phases` | 段階 → ガイドファイル。`cm guide <段階>` が、有効なパックの該当ファイルを連結して出力する |
| `questions` | G1 の初期設定で追加で聞く質問 |
| `normalize` | 観測結果の揺れを取り除くルール。**データ**であり、コードではない。`applies` には `url` / `location` / `header:<名前>` / `body` を指定する。`side`（`legacy` / `target`）は任意で、指定すると片側にだけ適用される（新側のパックのルールは `target` にする） |
| `canary` | 新側のみ。`cm verify` が canary（実装を 1 行ずつ一時的に変え、テストが失敗するかを確かめる）に使う規則。`rules` は `{"find": 正規表現, "replace": 置き換え}` の配列で、1 行の最初の一致だけを置き換える。`files` / `exclude` はコンポーネントからの相対パスの glob（`exclude` の例: `src/test/**`）、`skip` は変えない行の正規表現（`import` など）。省略すると、言語に依存しない規則（比較・論理演算子・`true` / `false` の反転）を使う。テスト用のフォルダ（`test` / `tests` / `spec` など）とコメント行は、常に対象外 |
| `requires` | 同時に有効になっている必要があるパックの ID（組み合わせ用） |
| `tools.detect` | 検出スクリプト。`python detect.py <コンポーネントのルート>` を実行すると、JSON を標準出力に出力する |
| `tools.detectTimeout` | 検出スクリプトの制限時間（秒）。既定は 180 秒。コンパイルのように時間がかかる場合に延ばす |
| `tools.check` | 事前チェックのスクリプト（任意）。パックが使うツールがこのマシンにあるかを調べ、`[{"level": "ok" または "warn", "id", "text"}]` を出力する。`cm doctor` が表示する。`fail` にはならない（使えないツールの影響は、検出の `gaps` に出る） |

`cm packs check` が、これらの形式、ガイドファイルの存在、正規表現（`normalize` と `canary`）の妥当性、`requires` の解決を検査する。

## detect.py の出力

```json
{
  "entries": [{"id": "S-1a2b3c", "name": "/logon.do", "module": "config/struts-config.xml#/logon", "path": "config/struts-config.xml", "line": 12,
               "group": "/logon.do", "details": {}}],
  "edges":   [{"from": "config/struts-config.xml#/logon", "to": "src/.../LogonAction.java", "kind": "dispatch"}],
  "rules":   [],
  "interceptors": [{"id": "I-9f8e7d", "name": "フィルター auth", "module": "src/.../AuthFilter.java#doFilter", "path": "WEB-INF/web.xml", "line": 8,
                    "urls": ["/*"]}],
  "explained": [],
  "views":   [{"module": "pages/order.jsp", "path": "pages/order.jsp", "line": 1, "namedIn": "WEB-INF/struts-config.xml"}],
  "opens":   [{"module": "pages/order.jsp", "url": "/pages/customer.jsp?id=", "path": "pages/order.jsp", "line": 41}],
  "labels":  [{"module": "pages/order.jsp", "text": "受注登録", "kind": "title", "path": "pages/order.jsp", "line": 3},
              {"url": "/order.do?method=save", "text": "登録", "kind": "button", "path": "pages/order.jsp", "line": 20}],
  "gaps":    ["動的マッピングを確認してください: /*"],
  "stats":   {}
}
```

- **根拠のないものは出力しない。** 推測は `gaps` に書く。
- `group`（入口、任意）: 同じまとまり（1 つの画面、1 つのリソース、1 つのサービス）に属する入口に同じ文字列を付ける。`cm features derive` は、まとまりごとに 1 つの機能の案を作る（名前はまとまりの文字列。資料や巡回は、まとまりのどれかの入口と結び付けば、その案の出典になる）。付けない入口は、入口ごとに 1 つの案になる。URL で始まる文字列にすると、資料の URL とも照合される。
- `interceptors`（任意）: URL のパターンに合うすべてのリクエストの前後で動く処理（フィルター、リスナーなど）。`urls` は `/*`、`/admin/*`、`*.html`、`/login` の形のパターンの配列。`cm` は、URL がパターンに合うすべての入口から、その `module` へ `call` の依存関係をつなぐ。`scope`（任意。入口にも付けられる）は、その処理や入口が属するアプリケーションのフォルダ（例: WEB-INF のあるフォルダ）。scope のある処理は、同じ scope の入口と、アプリケーションが分からない入口（scope がなく、根拠のファイルもどの scope にも入らない）にだけつなぐ（1 つのコンポーネントに複数のアプリケーションがある場合に、別のアプリケーションの入口へつながないため）。
- `explained`（任意。主に agent の報告）: どの入口からも届かないコードの説明。`module`（または `folder`）、`kind`（`unused`: 本番で動かない / `indirect`: 動くが地図でたどれない）、`reason`、根拠の `path` と `line`。`cm features roots` の起点から外れる（ADR 0014）。
- `views`（任意）: 直接開ける（URL で要求できる）が、ほかのコードや設定に名前が出てくるため、処理の結果として表示されるもの・画面の部品とみなして入口にしなかったもの。`module`、根拠の `path` と `line`、名前を挙げたファイル（`namedIn`、任意）。どの入口からも届かない view は、依存関係が少なくても `cm features roots` が起点として示す（漏れた画面か、使われていないページ。ADR 0016）。表示や取り込みの依存関係がなく、`opens` に URL がある view は、コアが入口にする（ADR 0023）。
- 依存関係の種類: `call` / `dispatch` / `render` / `include` / `forward` / `inherit` / `read` / `write`。データリソースは `db:` `file:` `queue:` `service:` のいずれかで始める。`read` / `write` の先はデータリソース、それ以外はモジュールからモジュールへの依存関係とする。`forward` は処理をほかの処理へ渡すことを表す。先がほかの入口であれば、`cm` は遷移として記録し、その先を機能のモジュールに含めない（ADR 0015）。処理の途中で呼び出して結果を使う場合は `call` にする。`inherit` は、クラスが継承したコードを表す ID（`Sub.java#method`）から、そのコード（`Base.java#method`）への依存関係である。地図は `call` と同じようにたどるが、`cm features roots` は、`inherit` を持つ ID をそれ自体のコードとして数えない（ADR 0019）。
- **モジュールの ID** は「コンポーネント内のパス（拡張子まで）」か「パス#シンボル」とする。シンボルの書き方はパックが決める（Struts 1 なら action の path、Java ならメソッド名。Java の書き方は「Java（旧側）」の節）。依存関係はこの文字列が一致したところでつながるため、パックの検出結果と agent の報告で書き方をそろえる。
- agent の報告の依存関係は、呼び出し元（`from`）のファイルに、呼び出し先の名前が書かれているものだけを受け付ける。名前は、シンボルならその名前（`Line.total` なら `total`）、ファイル全体ならファイル名か拡張子を除いた名前、データリソースならその名前（大文字と小文字は区別しない）。パックの検出スクリプトの依存関係には求めない（スクリプトが計算したものであり、設定で結び付くつながりもあるため）。依存関係には出典（`pack:<ID>` か agent の名前）が残り、`cm features show` は、agent の報告だけでつながるモジュール（`agentOnly`）を機能ごとに示す。
- `cm` は、モジュールの ID が実在するファイルを指しているかを確認する。意味が 1 つに決まる書き間違い（拡張子の省略、`\` 区切り、コンポーネントのフォルダの重複）は直す。確認できない入口・業務ルールがあれば結果全体を受け付けず、確認できない依存関係はその 1 件だけを除外して、理由を `rejected` に残す。
- 機能のモジュールを求めるとき、`パス#シンボル` は同じファイルの `パス` 全体の依存関係も引き継ぐ。逆に、ファイル全体に届いた場合は、そのファイルのシンボルすべてに届いたものとする。同じファイルのほかのシンボルには広げない（大きなクラスの一部を使う機能どうしが、すべてつながってしまうのを防ぐ）。
- `labels`（任意）: 人が読む文字。`kind` は `title`（画面のタイトル）、`link` / `button`（リンクとボタンの文字）、`field`（入力項目）、`comment`（コメント）、`guard`（コードや設定が確かめる権限の名前）、`menu`（メニューのリンクが並ぶ見出し。`url` にリンク先を書く）。`module`（その文字が付くモジュール。`comment` だけはデータリソースにも付けられる）か `url`（その文字のリンクやボタンが要求する URL。`/` で始める。`guard` では `*` を含む URL パターンも書ける）のどちらかと、根拠の `path` と `line` を書く。`guard` と `menu` は、機能を業務（大分類）と中分類に分ける手がかりになる（ADR 0022）。文字は 200 字までにする。`cm features derive` は、これを入口に結び付けて、案の名前と機能一覧の行との手がかりにする。ライブ画面とブックは、案ごとに画面・操作・テーブルの名前として表示する（ADR 0021）。agent の報告の `labels` は、`summary`（何をする機能か）、`name`（名前の提案）、`question`（人に聞くこと）だけを受け付け、入口の `module` に付ける。
- `opens`（任意）: コードが開く URL。`module`（URL を書いているファイル。メニューのように URL をテーブルの行に持つ場合は `db:<テーブル>`）、`url`（`/` で始める）、根拠の `path` と `line` を書く。テーブルの行に名前があれば `text` に書く。リンクの文字がなくても、スクリプト・フォーム・プログラムの中のものもすべて出す。値をつないで作る名前は `*` にし（`/order/*.jsp`）、値を渡すパラメーターは `?id=` のように空で残す（データについての画面か、単独で使える画面かを分けるため）。エラーページの指定と、取り込む部品は含めない。`cm features derive` は、だれがどの画面や操作を開くかから、入口を機能にまとめ、使われていない画面の候補を示す（ADR 0023）。
- `caller`（入口、任意）: 人の画面からではなく、ほかのシステムが呼ぶ入口（Web サービスなど）に `"system"` を付ける。画面の一部にまとめず、未使用の候補にもしない。URL のない入口（ジョブなど）は、付けなくても同じに扱う。
- `read` / `write` の依存関係には、SQL の動詞を `ops`（任意。`select` / `insert` / `update` / `delete` / `merge` / `truncate` / `call` の配列）で付けられる。画面とブックは、これを CRUD（C 登録・R 照会・U 更新・D 削除・X 実行）で示す。付けない `write` は W（種類が分からない書き込み）になる。
- `stats`（任意）には、何をどの方法で読んだかを書く。`cm detect` が表示するだけで、判定には使わない。
- 旧コードは変更しない。ネットワークは使わない（例外は次の項目の、uv による Python のパッケージの導入だけ）。書き込めるのは、`cm` が環境変数 `CM_CACHE` で渡すキャッシュフォルダだけとする（実行のたびに同じフォルダが渡されるので、コンパイル結果などを再利用できる）。
- 外部のツール（JDK など）を使ってよい。ない環境でも止まらず、分からなかった範囲を `gaps` に書く（ADR 0006）。
- Python のパッケージが要る処理は、別のスクリプトに分け、先頭に PEP 723 の形式（`# /// script`）で依存関係を宣言する。`cm` を動かしている Python にパッケージがあれば import して使い、なければ `uv run --script` で実行する。どちらもなければ `gaps` に書く（ADR 0007）。検出スクリプト本体は標準ライブラリだけで書く。
- コンポーネントの `artifacts`（ビルド成果物とライブラリ）は、環境変数 `CM_ARTIFACTS` に絶対パスの JSON 配列で渡される。

## ガイドの書き方

- **短く、理由を添えて書く。** 「必ず〜する」よりも「なぜそれが問題になるか」を書く。理由が分かれば、モデルは想定外のケースにも応用できる。
- **段階ごとにファイルを分ける。** 1 つのファイルにすべてを書かない。必要な段階のファイルだけが読み込まれる。
- **決定的に分かることはスクリプトに任せる。** モデルに頼る部分は、`gaps` とガイドに回す。
- **具体例を 1 つ載せる。** 抽象的な注意書きだけでは活用されない。
- 作り方は `create-pack` skill に従う。

## 最初のパック: Struts 1（旧側）

`plugin/skills/pack-struts1/` が、この仕様の実例である。扱っている論点は次のとおり。

- 入口の特定（`web.xml` → ActionServlet → `config` → `action-mappings`、モジュールの接頭辞、URL パターン）
- action の `<description>` / `<display-name>`、または直前の XML のコメントを、入口の `labels`（`comment`）にする。action の `roles` は `guard` にする
- 遷移先の解決（入れ子のパスやモジュールをまたぐ action、DispatchAction のメソッド指定、web ルートからの JSP）、Spring が作る Action（`DelegatingActionProxy` / `DelegatingRequestProcessor`）、Tiles の継承、JSP の include
- `DispatchAction` 系（`parameter` による分岐、`LookupDispatchAction` のボタン表示名からの逆引き、`MappingDispatchAction`）
- ActionForm（**既定のスコープは session**、`reset()`、チェックボックス、インデックス付きプロパティ、`validate` とキャンセル）
- Validator（`validation.xml`、サーバー側とクライアント側の二重チェック、メッセージの表示順）
- 二重送信対策（`saveToken` / `isTokenValid`）、`redirect` と `forward` の違い、Tiles、メッセージリソースとロケール
- 観測結果の揺れ（`;jsessionid=`、トークンの値、文字コード）と、新側での対応（Bean Validation、PRG、MessageSource など）
- セキュリティ強化（ClassLoader 操作の脆弱性 CVE-2014-0114 系、サポート終了）

## Java（旧側）

`plugin/skills/pack-java/` は、入口の先をつなぐパックである。入口は作らず、Java のメソッドどうしの呼び出しと、SQL が読み書きするテーブルを依存関係にする。Struts 1 のパックと同時に有効になり、Struts のパックが入口から Action のメソッドへ、このパックがその先へつなぐ。

- ソースファイルごとに、次の順で読む。(1) javac でコンパイルしたクラスファイル、(2) 旧コードの中と `artifacts` にあるクラスファイル（ソースと一致する場合だけ）、(3) ソースの構文（tree-sitter）。クラスファイルの読み取りは標準ライブラリで書いている。理由は ADR 0006、tree-sitter の導入は ADR 0007。
- 構文から読む場合は、型を推定する（import、フィールド、ローカル変数、キャスト、自システムのメソッドの戻り値）。ライブラリのパッケージをまとめて import したファイルでは、自システムにない名前をライブラリのクラスとし、ライブラリのメソッドの戻り値もライブラリのものとする。コレクションが返すもの（`List<Order>` の `get` など）は、宣言の型引数とする。受け手の型が分からない呼び出しはつながず、件数を `gaps` に出す。オーバーロードは引数の数で区別する。
- ID: メソッドは `File.java#method`、入れ子のクラスは `File.java#Inner.method`、コンストラクターは `File.java#クラス名`、static 初期化子は `File.java#static`。オーバーロードは 1 つにまとめる。
- 継承したメソッドは、サブクラスのファイルの ID（`Sub.java#method`）も持つ。基底クラスのコードを、そのサブクラスのオブジェクトで実行した場合を表し、`this` への呼び出しはサブクラスで解決し直す。その ID から基底クラスのコードへの依存関係は `inherit` にする（サブクラスが同じ名前のメソッドも書いていれば、ID を共有するので `call`）。これにより、基底クラスの `execute()` から各サブクラスの `doExecute()` へ、サブクラスごとに別々につながる。
- サブクラスの型の変数を通して継承したメソッドを呼ぶと、サブクラスの ID につなぐ（`orderDao.find()` は `OrderDao.java#find` へ、その先が `AbstractDao.java#find`）。サブクラスのファイル（コンストラクターなど）にも届く。基底クラスの型の変数を通した呼び出しは、これまでどおり基底クラスにつなぐ。理由は ADR 0018。
- インターフェースなどを通した呼び出しは、実装が 5 個までならすべてにつなぎ、それを超えると宣言にだけつないで `gaps` に出す。
- テーブルは `db:<テーブル名>`（小文字、スキーマなし）。ストアドプロシージャの呼び出しは、その名前への `write` とする。SQL の動詞を `ops` に付ける（プロシージャは `call`）。SQL の形をしていない文字列（`update` で始まる文章、引数の形のない `call`）は読まず、別名と `?` の後の名前、別名で始まる `a.b` は除く。JPQL / HQL のエンティティ名は、`@Entity(name=)` / `@Table(name=)`、`*.hbm.xml`、`orm.xml` でテーブル名に置き換える（名前の指定がなければエンティティ名を小文字にする）。
- labels: クラスとメソッドの Javadoc・コメント（先頭の文。`機能名:` や `概要:` のような見出しがあればその値。ライセンス、コメントにしたコード、アクセサー、コンストラクターは除く）と、DDL のテーブルのコメント（`COMMENT ON TABLE`、`COMMENT=`）。権限を確かめる呼び出し（`hasPrivilege`、`isUserInRole`、`hasRole`、`checkPermission` など）の最初の文字列を、そのファイルの `guard` にする（コメントの中は除く。1 ファイル 20 個まで）。
- テストのコード（`src/test/java` のフォルダと、JUnit・TestNG を import するソース）は、本番で動かないものとして `explained`（`unused`）に書く。`cm features roots` に聞かれなくなる。
- JSP（`.jsp`、`.jspf`）も Java として読む。ページごとに、JSP のコンテナが作るのと同じ形のクラスに書き直し（スクリプトレット、式、宣言、静的な include、`jsp:useBean`、コンポーネントの TLD にあるタグのハンドラー）、構文から読む。ページのコードの ID はページのパスそのもの、宣言したメソッドは `page.jsp#method`。EL、JSP ドキュメント（`.jspx`）、タグファイルは読まない。理由は ADR 0017。
- `artifacts` にフォルダを登録すると、その中の jar と、war / ear の `WEB-INF/lib` も javac のクラスパスに加える。

## Java EE（旧側）

`plugin/skills/pack-javaee/` は、画面のフレームワーク以外の入口を作るパックである。web.xml があれば Struts 1 のパックと同時に有効になる（ActionServlet の入口は Struts 1 のパックに任せる）。

- 入口: プログラムのサーブレット、Web ルートで直接開く JSP（設定・Java・include のどれにもパスが出てこないもの）、メッセージ駆動 Bean、EJB のタイマーと `@Schedule` などの定期実行、JAX-RS（インターフェースに付いた `@Path` は実装クラスの入口）、JAX-WS、Axis 1 の wsdd、Quartz のジョブ、`TimerTask`、シェルなどに完全な名前が書かれた `main`、jboss-service.xml の MBean。
- interceptors: web.xml のフィルター（`servlet-name` での割り当ては、そのサーブレットの URL に置き換える）とリスナー（`/*`）、`@WebFilter` / `@WebListener`。
- 依存関係: EJB のリモート・ローカル・ビジネスインターフェースのメソッドから Bean クラスの同名のメソッドへ、ホームの `create*` / `find*` から `ejbCreate*` / `ejbFind*` へ（EJB 2 の Bean はインターフェースを実装しないので、Java パックだけではつながらない）。JNDI の名前の文字列はたどらない。
- ID は Java パックと同じ書き方にする。サーブレットの入口は `web.xml#<servlet-name>`（そこから `doGet` などへ dispatch）、アノテーションのサーブレットは `File.java#@WebServlet`。
- labels: JSP と HTML の画面の文字。タイトル（多くのページで同じタイトルなら見出し）、リンクとボタンの文字と行き先（`onclick` の中のパス、フォームの `action`、`rel` と `data-*` のパス）、入力項目（直前の短い文字か name）、先頭のコメント。メッセージリソースのキーは `.properties` の文字に置き換える（日本語のファイルを優先）。リンクが 8 個以上、見出しが 2 個以上あるページでは、見出しの下のリンクに `menu`（見出しの文字）を付ける。権限を確かめるタグ（`objectName` などの属性）は `guard` にする。web.xml の `security-constraint` は、URL パターンごとの `guard`（ロール名）にする。
- views: パスが出てくるため入口にしなかった JSP。パスは、include ならそのページのフォルダ（先頭が `/` なら Web ルート）から、設定と Java の文字列なら Web ルートかその下のフォルダ（Struts のモジュール）から照合する。ファイル名だけならどこでも照合する。ビルドの設定やツールの報告にあるプロジェクト内の場所（`src/main/webapp/x.jsp`）は照合しない（ADR 0016）。
- opens: JSP・HTML・JavaScript・Java の文字列と属性の中のパス（拡張子が `.jsp`・`.do` など、または web.xml が割り当てる拡張子のもの）と、フォームのタグの `action`。コメントは除く。先頭の式（`<%=request.getContextPath()%>`、`${ctx}`）はアプリケーションの場所とみなす。JavaScript の相対パスは、そのファイルを読み込むページから解決し、URL を開く JavaScript はそのページの部品（`include`）にする。`INSERT` の行にある URL は、そのテーブルが開くものとする。値をつないだ名前の `<jsp:include>` と、`<script src>` で読み込む JSP は、そのページの部品にする（ほかのファイルが名前で開くページは除く）。
