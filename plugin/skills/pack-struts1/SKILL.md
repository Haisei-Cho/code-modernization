---
name: pack-struts1
description: Apache Struts 1（ActionServlet、struts-config.xml、*.do、ActionForm、DispatchAction、Validator、Tiles）で作られた旧システムを、機能単位で移行するための知識。機能一覧の作り方、旧システムのベースラインの取り方、新側への置き換え方、新旧比較で間違えやすい点、セキュリティ強化の観点を段階ごとにまとめている。Struts 1 のコードや struts-config.xml を見つけたとき、「Struts から移行したい」「*.do の画面を作り直したい」と言われたときは、modernize 系の作業の前に必ず使う。Struts 2（struts.xml、OGNL）には使わない。
---

# Struts 1 パック

Struts 1 は 2013 年にサポートが終了している。画面の挙動の多くが**設定ファイルとフレームワークの既定動作**に隠れているため、コードを読むだけでは旧システムの振る舞いを取りこぼす。このパックは、そうした「コードから見えない挙動」を先に洗い出すためのものである。

## 使い方

`cm guide <段階>` を実行すると、このパックの該当ファイルが自動で出力される。直接読む場合は次のとおり。

| 段階 | ファイル | 概要 |
|---|---|---|
| discover | `references/discover.md` | 入口と機能のまとまりを、設定ファイルから漏れなく拾う |
| baseline | `references/baseline.md` | 旧システムで必ず押さえる場面（戻る操作・再送信・入力エラー・権限など） |
| migrate | `references/migrate.md` | Struts の各仕組みを、新側の何に置き換えるか |
| verify | `references/verify.md` | 比較で誤判定しやすい点と、見落としやすい差異 |
| harden | `references/harden.md` | 既知の脆弱性の傾向と、セキュリティ強化の観点 |

## 自動で分かること

`scripts/detect.py` は、`web.xml`、`struts-config*.xml`、`validation.xml`、Tiles の定義、Spring の bean 定義、Java、JSP から、入口（アクションのパス。DispatchAction の場合は操作メソッドごと）と、Action・フォーム・入力チェック・遷移先（JSP、Tiles、別の action）・JSP の include への依存関係を抽出する。ワイルドカード、独自の処理、特定できない遷移先は `gaps` に出力される。**`gaps` は人が答えるべき質問であり、推測で埋めない。**
