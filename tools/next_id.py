#!/usr/bin/env python3
"""次に採番すべきレコードIDを出力する（不変ルール5: 種別×プロジェクトごとに既存最大+1・再利用禁止）。

「既存最大」は、レコードファイルだけでなく log.md に一度でも現れたIDも含めて数える。
取り下げでファイルを削除した番号（最大番号だった場合も含む）を再利用しないため。

    python3 tools/next_id.py H            # 現在プロジェクトの次の仮説ID（例 SELF-H-012）
    python3 tools/next_id.py ACT --project acme-app

レコードを作るときは tools/new_record.py が内部でこれを使うので、通常は直接呼ばなくてよい。
並行作業（別ブランチ・別セッション）での衝突までは防げない。マージ時は hwlint の重複 error で検出する。
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hwlint import Project  # noqa: E402
from wikiops import log_id_numbers, open_project, run  # noqa: E402

KINDS = ("H", "ACT", "DEC")


def used_numbers(project: Project, prefix: str, kind: str) -> set:
    pat = re.compile(rf"{re.escape(prefix)}-{kind}-(\d+)")
    nums = set()
    for rid in project.records:
        m = pat.fullmatch(rid)
        if m:
            nums.add(int(m.group(1)))
    nums.update(log_id_numbers(project.log, prefix, kind))
    return nums


def next_id(project: Project, prefix: str, kind: str) -> str:
    nums = used_numbers(project, prefix, kind)
    return f"{prefix}-{kind}-{(max(nums) if nums else 0) + 1:03d}"


def main() -> int:
    ap = argparse.ArgumentParser(description="次に採番すべきレコードIDを出力する")
    ap.add_argument("kind", choices=KINDS, help="H（仮説）/ ACT（活動）/ DEC（意思決定）")
    ap.add_argument("--project", help="対象プロジェクト slug（省略時は projects/current.md の current-project）")
    ap.add_argument("--repo", default=".", help="リポジトリルート")
    args = ap.parse_args()
    _, project, prefix = open_project(Path(args.repo).resolve(), args.project)
    print(next_id(project, prefix, args.kind))
    return 0


if __name__ == "__main__":
    sys.exit(run(main))
