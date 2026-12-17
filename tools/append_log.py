#!/usr/bin/env python3
"""wiki/log.md に1行追記する（追記専用・過去行は触らない）。

形式 `## [YYYY-MM-DD] <type> | <ID> <要約> → <影響>` を組み立て、type を ontology.yaml の
log.types で検査する。確信度・ステータスの変更は apply_update.py が、起票は new_record.py が
自分で log を書くので、ここを使うのはそれ以外（意思決定・取り下げ・lint・プロトタイプ生成など）。

    python3 tools/append_log.py decision SELF-DEC-003 "CPF 継続（persevere）" "ステージ CPF のまま"
    python3 tools/append_log.py hypothesis SELF-H-011 "取り下げ（ユーザー判断）" "レコード削除。反証ではない。ID SELF-H-011 は欠番として再利用しない"
    python3 tools/append_log.py lint - "健全性チェック実施（hwlint: error 0/warning 3）" "内訳…"

ID に `-` を渡すと ID なしの行になる（lint など）。ID は実在レコードか、log に既出のID（取り下げ）であること。
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ontology import ID_RE, LOG_TYPES  # noqa: E402
from wikiops import (  # noqa: E402
    ToolError, append_log_text, check_date, log_id_numbers, log_line, open_project, run, today,
)


def main() -> int:
    ap = argparse.ArgumentParser(description="wiki/log.md に1行追記する")
    ap.add_argument("type", choices=LOG_TYPES)
    ap.add_argument("id", help="レコードID（ID なしの行は -）")
    ap.add_argument("summary", help="要約（1行）")
    ap.add_argument("effect", help="→ の後ろに書く影響（仮説と確信度変化・ステージ変化など。1行）")
    ap.add_argument("--date", help="日付（省略時は今日）")
    ap.add_argument("--project", help="対象プロジェクト slug（省略時は projects/current.md）")
    ap.add_argument("--repo", default=".", help="リポジトリルート")
    a = ap.parse_args()

    _, project, prefix = open_project(Path(a.repo).resolve(), a.project)
    date = check_date(a.date) if a.date else today()
    if a.id == "-":
        line = log_line(date, a.type, "", a.summary, a.effect).replace(" |  ", " | ", 1)
    else:
        if not ID_RE.match(a.id) or not a.id.startswith(prefix + "-"):
            raise ToolError(f"ID '{a.id}' が規約外（{prefix}-H/ACT/DEC-NNN）")
        kind, num = a.id[len(prefix) + 1:].rsplit("-", 1)
        if a.id not in project.records and int(num) not in log_id_numbers(project.log, prefix, kind):
            raise ToolError(f"{a.id} のレコードが無く、log にも記録が無い")
        line = log_line(date, a.type, a.id, a.summary, a.effect)
    path = project.wiki / "log.md"
    path.write_text(append_log_text(project.log, line), encoding="utf-8")
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(run(main))
