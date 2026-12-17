---
name: new-project
description: 新しい仮説検証プロジェクト（案件）を projects/<slug>/ に雛形から作成し、現在のプロジェクトに設定する。ユーザーが「新しいプロジェクトを作りたい」「別案件を始めたい」「new-project」「プロジェクトを追加」と言ったときに使う。
---

# /new-project — 新しいプロジェクト（案件）の作成

`templates/project/` の雛形から `projects/<slug>/` を作り、現在のプロジェクトに設定する。

## 手順

1. **slug と接頭辞を決める** — ユーザーに確認する（`AskUserQuestion` 可）:
   - `<slug>`: ディレクトリ名（小文字・ハイフン。例 `acme-app`）。既存の `projects/` と重複しないこと。
   - `<PREFIX>`: ID接頭辞（大文字。例 `ACME`）。他プロジェクトと重複しないこと（Obsidianのリンク一意性のため）。`projects/current.md` の一覧と照合する。

2. **作成・登録する（ツール）** — `python3 tools/new_project.py <slug> <PREFIX> "<説明>"` を実行する。ツールが slug・接頭辞の形式と一意性（`projects/current.md` の一覧と既存レコードのファイル名）を検査し、`templates/project/` を `projects/<slug>/` に複製、`stage.md` の日付を埋め、一覧表に行を足し、`current-project` を切り替え、index の空の表を生成する。既存プロジェクトがあれば何も書かずに止まる（止まったらユーザーに確認する）。現在プロジェクトを切り替えたくなければ `--no-switch` を付ける。

3. **確認して終了** — 作成したパスと、以後 `/formulate` などが `projects/<slug>/` を対象に動くことを伝える。最初の仮説起票は `/formulate` へ誘導する。

## 守ること

- 接頭辞は**全プロジェクトで一意**にする（ファイル名がvault全体で衝突しないため。ツールが検査する）。
- 雛形（`templates/project/`）自体は編集しない（スキーマ層）。コピー先だけを編集する。
- このスキルはレコード（H/ACT/DEC）を作らない。器を用意するだけ。中身は `/formulate` 以降で作る。
- 雛形の空ディレクトリ（`hypotheses/` `activities/` `decisions/`）の `.gitkeep` は、最初のレコードを作成した後は削除してよい（`tools/new_record.py` が最初のレコード作成時に削除する）。
