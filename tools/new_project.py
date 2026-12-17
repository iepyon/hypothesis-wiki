#!/usr/bin/env python3
"""新しいプロジェクト（案件）を templates/project/ から作り、projects/current.md に登録する。

slug・接頭辞の規約と一意性を検査し、雛形のコピー・stage.md の日付埋め・一覧表への行追加・
current-project の切り替えまでを1回で行う。既存プロジェクトは上書きしない。

    python3 tools/new_project.py acme-app ACME "ACME社向け業務アプリ"
    python3 tools/new_project.py acme-app ACME "…" --no-switch     # current-project は切り替えない
"""
import argparse
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wikiops import ToolError, check_date, project_table, refresh_index, run, today  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="新しいプロジェクトを雛形から作る")
    ap.add_argument("slug", help="ディレクトリ名（小文字英数字とハイフン。例 acme-app）")
    ap.add_argument("prefix", help="ID 接頭辞（大文字英数字。例 ACME）")
    ap.add_argument("description", help="プロジェクト一覧に載せる説明（1行）")
    ap.add_argument("--no-switch", action="store_true", help="current-project を切り替えない")
    ap.add_argument("--date", help="開始日（省略時は今日）")
    ap.add_argument("--repo", default=".", help="リポジトリルート")
    a = ap.parse_args()

    repo = Path(a.repo).resolve()
    date = check_date(a.date) if a.date else today()
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", a.slug):
        raise ToolError(f"slug '{a.slug}' は小文字英数字とハイフンで書く（例 acme-app）")
    if not re.fullmatch(r"[A-Z][A-Z0-9]*", a.prefix):
        raise ToolError(f"接頭辞 '{a.prefix}' は大文字英数字で書く（例 ACME）")
    if "\n" in a.description or "|" in a.description or not a.description.strip():
        raise ToolError("説明は | を含まない1行の空でない文字列にする")
    dest = repo / "projects" / a.slug
    if dest.exists():
        raise ToolError(f"{dest} は既にある（上書きしない）")
    table = project_table(repo)
    if any(s == a.slug for s, _, _ in table):
        raise ToolError(f"slug '{a.slug}' は projects/current.md の一覧に既にある")
    # 接頭辞の一意性: 一覧表と、既存レコードのファイル名の両方で確かめる（vault 全体でファイル名を一意にするため）
    used = {p for _, p, _ in table}
    used |= {m.group(1) for f in (repo / "projects").glob("*/wiki/*/*.md")
             if (m := re.match(r"^([A-Z0-9]+)-(?:H|ACT|DEC)-\d+", f.name))}
    if a.prefix in used:
        raise ToolError(f"接頭辞 '{a.prefix}' は既に使われている（使用中: {' '.join(sorted(used))}）")
    template = repo / "templates" / "project"
    current = repo / "projects" / "current.md"
    if not template.is_dir() or not current.exists():
        raise ToolError("templates/project/ か projects/current.md が無い")

    text = current.read_text(encoding="utf-8")
    lines = text.split("\n")
    rows = [i for i, ln in enumerate(lines) if ln.lstrip().startswith("|")]
    if not rows:
        raise ToolError("projects/current.md に「プロジェクト一覧」表が無い")
    lines.insert(rows[-1] + 1, f"| {a.slug} | {a.prefix} | {a.description.strip()} |")
    text = "\n".join(lines)
    if not a.no_switch:
        text, n = re.subn(r"current-project:\s*\S+", f"current-project: {a.slug}", text, count=1)
        if not n:
            raise ToolError("projects/current.md に current-project: 行が無い")

    shutil.copytree(template, dest)
    stage = dest / "wiki" / "stage.md"
    stage.write_text(stage.read_text(encoding="utf-8").replace("YYYY-MM-DD", date), encoding="utf-8")
    current.write_text(text, encoding="utf-8")
    refresh_index(dest)   # 空の表（「まだない」行）を生成ブロックに入れる
    print(f"作成: {dest}")
    print(f"登録: {current}（{a.slug} | {a.prefix}）" + ("" if a.no_switch else f"・current-project: {a.slug}"))
    return 0


if __name__ == "__main__":
    sys.exit(run(main))
