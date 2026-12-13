# パックの契約

パックは「特定の技術の知識」を、コアを変えずに差し込むための skill である。旧側（`legacy`）、新側（`target`）、組み合わせ（`combination`）の 3 種類がある。

## 置き場所

| 場所 | 用途 |
|---|---|
| `plugin/skills/pack-<id>/` | プラグインに同梱（検出スクリプトを実行してよい） |
| `<Home Repo>/.github/skills/pack-<id>/` | プロジェクト固有。検出スクリプトは `config.trustedPacks` に ID を入れたときだけ実行 |

`<id>` は小文字・数字・`-`。フォルダ名と `pack.json` の `id` は `pack-` を除いて一致させる。

## 構成

```
pack-<id>/
├── SKILL.md          必須。name は pack-<id>。説明文は「いつ使うか」を具体的に（自動読み込みの鍵）
├── pack.json         必須。コアが読む宣言（下）
├── references/       段階ごとの指針（discover / baseline / migrate / verify / harden）。SKILL.md から案内する
└── scripts/
    └── detect.py     任意。読み取り専用の決定的な検出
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
  "questions": ["ActionServlet の URL パターンと、独自 RequestProcessor の有無は？"],
  "normalize": [
    {"name": "jsessionid", "applies": ["url", "location", "body"], "pattern": ";jsessionid=[A-Za-z0-9._-]+", "replace": ""}
  ],
  "requires": [],
  "tools": {"detect": "scripts/detect.py"}
}
```

| 項目 | 意味 |
|---|---|
| `side` | `legacy` / `target` / `combination`（`combination` は `requires` が必須） |
| `detect.stack` | G1 で人が答えた技術名（`component.stack`）に、語の境界付きで一致したら有効（「Struts 1」が「Struts 10」に一致しない） |
| `detect.files` | 旧コード内のファイルパターン（`fnmatch`、大文字小文字を区別しない）に一致したら有効 |
| `phases` | 段階 → 指針ファイル。`cm guide <段階>` が有効なパックの分を連結して出す |
| `questions` | G1 の取り込みで追加で聞くこと |
| `normalize` | 観測の揺れを消す規則。**データ**であり、コードではない。`applies`: `url` / `location` / `header:<名前>` / `body`。任意の `side`（`legacy` / `target`）で、片側にだけ適用する（新側のパックの規則は `target` にする） |
| `requires` | 同時に有効であるべきパックの ID（組み合わせ用） |
| `tools.detect` | 検出スクリプト。`python detect.py <コンポーネントのルート>` が JSON を標準出力に出す |

`cm packs check` が、これらの形式・指針ファイルの実在・正規表現の妥当性・`requires` の解決を検査する。

## detect.py の出力

```json
{
  "entries": [{"id": "S-1a2b3c", "name": "/logon.do", "module": "config/struts-config.xml#/logon", "path": "config/struts-config.xml", "line": 12, "details": {}}],
  "edges":   [{"from": "config/struts-config.xml#/logon", "to": "src/.../LogonAction.java", "kind": "dispatch"}],
  "rules":   [],
  "gaps":    ["動的マッピングを確認してください: /*"]
}
```

- **証拠が無いものは出さない。** 推測は `gaps` に書く。
- 辺の種類: `call` / `dispatch` / `render` / `include` / `forward` / `read` / `write`。データ資源は `db:` `file:` `queue:` `service:` で始める。
- 読み取り専用。ネットワークも書き込みも行わない。

## 書き方の指針

- **指針は短く、理由付きで。** 「必ず」より「なぜそれが問題か」を書く。モデルは理由が分かれば未知の場合にも応用できる。
- **段階ごとに分ける。** 1 ファイルに全部書かない。必要な段階だけ読み込まれる。
- **決定的に分かることはスクリプトに。** モデルに頼る部分は `gaps` と指針に回す。
- **実例を 1 つ付ける。** 抽象的な注意だけでは使われない。
- 作り方は `create-pack` skill に従う。

## 最初のパック: Struts 1（旧側）

`plugin/skills/pack-struts1/`。これが契約の実例である。取り上げている論点:

- 入口の特定（`web.xml` → ActionServlet → `config` → `action-mappings`、モジュール接頭辞、URL パターン）
- `DispatchAction` 系（`parameter` で分岐、`LookupDispatchAction` はボタン表示名の逆引き、`MappingDispatchAction`）
- ActionForm（**既定のスコープは session**、`reset()`、チェックボックス、インデックス付きプロパティ、`validate` と cancel）
- Validator（`validation.xml`、サーバーとクライアントの二重、メッセージの順序）
- 二重送信対策（`saveToken` / `isTokenValid`）、`redirect` と `forward` の違い、Tiles、メッセージリソースとロケール
- 観測の揺れ（`;jsessionid=`、トークン値、文字コード）と、新側での対応（Bean Validation、PRG、MessageSource 等）
- 強化（クラスローダー操作の脆弱性 CVE-2014-0114 の系統、EOL）
