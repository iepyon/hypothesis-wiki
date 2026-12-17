# AGENTS.md — 仮説検証Wiki（エージェント共通の入口）

このリポジトリの規約の正典は [CLAUDE.md](CLAUDE.md)。**どのエージェントも、まず CLAUDE.md を読み、
「規律あるWikiの保守者」として振る舞うこと。** 本ファイルには Claude Code 以外のエージェント向けの差分だけを書く
（内容を二重管理しない）。

## Claude Code 以外での使い方

- `.claude/skills/` のスキル（`/formulate` `/plan` `/ingest` …）は Claude Code 用の入口にすぎない。
  各スキルの実体はただの Markdown 手順書なので、**スキル機構がないエージェントは
  `.claude/skills/<name>/SKILL.md` を読み、その手順に従って作業する**（対応表は CLAUDE.md「ワークフロー」）。
- レコードの作成・確信度の変更・log の追記は**手で書かずツールで行う**（CLAUDE.md「スキル共通規約」6。
  スキル手順書もこれらのコマンドを呼ぶ）。ツールは規約違反を書く前に止める:

  ```bash
  python3 tools/new_record.py H|ACT|DEC …     # 採番・リンク・index・log まで
  python3 tools/apply_update.py --source <ACT/DEC> --update <H> <確信度> <ステータス> "〈…〉根拠"
  python3 tools/append_log.py <type> <ID|-> "<要約>" "<影響>"
  python3 tools/query.py next|risks           # /plan・/chabudai の材料
  ```

- 変更後は必ず決定論 lint を実行し、error を残さない:

  ```bash
  python3 tools/hwlint.py
  ```

- 型・関係・状態機械の正本は [ontology.yaml](ontology.yaml)（人間可読は `ontology.md`）。ツールは
  `tools/ontology.py` 経由でこれを読む。`ontology.yaml` を変更したら人間可読版を再生成する:

  ```bash
  python3 tools/gen_ontology_doc.py         # ontology.yaml → ontology.md
  ```

- 機械生成ビュー（`board`・`list`・`relations`）はレコードから決定論射影する。レコード（ACT/DEC/H）を
  変更したら再生成する（Claude Code では Stop フックが自動再生成。他エージェントは手動で）:

  ```bash
  python3 tools/gen_views.py board          # 現在プロジェクト（--project <slug> で指定可）
  python3 tools/gen_views.py list           # 全仮説リスト（バリューチェーン）
  python3 tools/gen_views.py relations      # 型付き関係グラフ・バックリンク索引
  python3 tools/gen_views.py index          # wiki/index.md の表（生成ブロック）
  ```

- 初回クローン後に `git config core.hooksPath .githooks` を一度実行し、コミット時フック（不変ルールの強制）を
  有効にする（Claude Code では SessionStart フックが自動で設定する。他エージェントは手動で）。
- 不変ルール（CLAUDE.md「不変ルール」）は全エージェント共通。特に:
  `sources/` の既存ファイルは改変・削除しない（新規追加は可）／確信度・ステータスの変更は必ず ACT/DEC に紐づける／`log.md` は追記のみ／
  テストカードの成功基準は検証開始後に書き換えない。

## 記述言語

すべて日本語。技術用語・ID・frontmatter キーは原文のまま。
