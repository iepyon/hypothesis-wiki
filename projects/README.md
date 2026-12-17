# projects/ — 仮説検証プロジェクト（案件単位）

仮説検証は**案件（プロジェクト）単位**で分ける。各プロジェクトは自分の生データ（`sources/`）と
Wiki（`wiki/`）を1フォルダに持つ。スキーマ層（`ontology.yaml`・`CLAUDE.md`・`AGENTS.md`・
`playbooks/`・`templates/`・`.claude/skills/`）はリポジトリ全体で共有する。

```
projects/
├── current.md            # 現在アクティブなプロジェクト（slug）を指すポインタ
├── <slug>/
│   ├── sources/          # このプロジェクトの生データ（不変層・既存は改変しない／新規追加は可）
│   └── wiki/
│       ├── hypotheses/<PREFIX>-H-NNN.md
│       ├── activities/<PREFIX>-ACT-NNN.md（＋ <PREFIX>-ACT-NNN-script.md）
│       ├── decisions/<PREFIX>-DEC-NNN.md
│       ├── prototypes/<PREFIX>-ACT-NNN/index.html  # /prototype の生成物
│       ├── views/        # 生成物
│       ├── index.md ├── log.md └── stage.md
└── ...
```

## ID は接頭辞つき（Obsidian のリンク一意性のため）

- ファイル名＝ID で、**プロジェクト接頭辞つき**（例 `SELF-H-001.md`、`SELF-ACT-001.md`）。
- Obsidian のwikilinkはファイル名がvault全体で一意でないと解決しないため、接頭辞で衝突を防ぐ。
- 採番は**種別×プロジェクトごと**の既存最大+1（プロジェクトごとに `-H-001` から始まる）。ID再利用禁止。`tools/new_record.py` が採番する（取り下げで log にだけ残った番号も使用済みとして数える）。

## 新しいプロジェクトの作り方

**推奨: `/new-project` スキル**を使う。`templates/project/` の雛形から `projects/<slug>/`
（`sources/` と空の `wiki/` 一式）を作り、`projects/current.md` を切り替えるところまで行う。

スキルを使わない場合も手でコピーせず、同じ処理をするツールを使う:

```bash
python3 tools/new_project.py <slug> <PREFIX> "<説明>"   # 雛形の複製・日付・一覧登録・current-project 切替
```

## 現在のプロジェクト

- **self**（接頭辞 `SELF`）: このツール自体のドッグフーディング実例。詳細は `projects/self/wiki/`。
