---
name: pack-struts1
description: Apache Struts 1 (ActionServlet, struts-config.xml, *.do, ActionForm, DispatchAction, Validator, Tiles) で作られた旧システムを機能単位で移行するときの知識。機能一覧づくり、旧システムの基準の取り方、新側への置き換え、新旧比較の落とし穴、強化の観点を段階ごとに持つ。Struts 1 のコードや struts-config.xml を見つけたとき、「Struts から移行したい」「*.do の画面を作り直したい」と言われたときは、modernize 系の作業の前に必ず使う。Struts 2（struts.xml、OGNL）には使わない。
---

# Struts 1 パック

Struts 1 は 2013 年にサポートが終わった。ただ、画面の挙動の多くが**設定ファイルとフレームワークの既定動作**に隠れているため、コードを読むだけでは旧システムの振る舞いを取りこぼす。このパックはその「見えない挙動」を先に洗い出すためのもの。

## 使い方

`cm guide <段階>` が、このパックの該当ファイルを自動で出力する。直接読むなら:

| 段階 | ファイル | 一言で |
|---|---|---|
| discover | `references/discover.md` | 入口と機能のくくりを、設定から確実に拾う |
| baseline | `references/baseline.md` | 旧システムで必ず押さえる場面（戻る・再送・検証エラー・権限…） |
| migrate | `references/migrate.md` | Struts の仕組みを新側の何に置き換えるか |
| verify | `references/verify.md` | 比較で誤判定しやすい点と、見落としやすい差異 |
| harden | `references/harden.md` | 既知の脆弱性の系統と、強化の観点 |

## 自動で分かること

`scripts/detect.py` が `web.xml` と `struts-config*.xml`、`validation.xml`、Tiles 定義、Java、JSP から、入口（アクションのパス。DispatchAction は操作メソッドごと）と、Action・フォーム・検証・遷移先 JSP への依存辺を取り出す。ワイルドカード、独自の処理、特定できない遷移先は `gaps` に出る。**`gaps` は人が答える質問であり、推測で埋めない。**
