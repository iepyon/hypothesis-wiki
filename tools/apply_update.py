#!/usr/bin/env python3
"""確信度・ステータスの変更を、承認済みの内容どおりに一括で反映する（不変ルール1・2）。

1回の実行で次を揃えて書く（どれかの検査に落ちたら何も書かない）:
  1. 仮説レコードの frontmatter `confidence` / `status`
  2. 仮説レコードの確信度履歴テーブルに1行（根拠セル・活動列 [[<根拠ACT/DEC>]]）
  3. 根拠が ACT なら、その学習カード「### 確信度の更新」表に1行（と、指定があれば frontmatter `outcome`）
  4. wiki/log.md に1行（`## [日付] <type> | <根拠ID> <要約> → <仮説> 確信度X→Y/ステータス, …`）
  5. wiki/index.md の生成ブロックを再生成

書く前に CLAUDE.md の機械判定できる規律を検査する（wikiops.check_confidence）:
範囲・語彙・status×確信度の矛盾・根拠の証拠種別タグ・架空データの上限・引き上げ時の証拠の階梯。
文章調査の台帳（wiki/studies/<ACT-ID>/）がある活動なら、台帳から決まる上限も見る（text_ledger.py）。
値（いくつに上げ下げするか）は決めない。提案 → ユーザー承認のあとで、承認された値を渡して実行する。

    python3 tools/apply_update.py --source SELF-ACT-006 --summary "問題インタビュー5名" --outcome 支持 \\
        --update SELF-H-004 7 検証済み "〈実コスト〉5名中3名が週2時間を記録の再構成に使っている" \\
        --update SELF-H-006 6 検証中 "〈自認〉2名が好意的反応を購買意向と取り違えた経験を語った"
    python3 tools/apply_update.py --source SELF-ACT-007 --summary "LP提示" --outcome 判断保留   # 変更なし
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hwlint import HISTORY_HEADER, entity_of, parse_id_array  # noqa: E402
from ontology import ACT_OUTCOMES, is_fictional_activity  # noqa: E402
from text_ledger import require_within_limit  # noqa: E402
from wikiops import (  # noqa: E402
    Changes, ToolError, append_log_text, append_table_row, check_confidence, check_date,
    log_line, open_project, refresh_index, run, set_fm, table_cell, today,
)

ACT_UPDATE_HEADER = "### 確信度の更新"
# 雛形の空行（`| [[H-NNN]] | — | … |` または new_record.py が置く `| — | — | … |`）
ACT_PLACEHOLDER = r"^\|\s*(?:—|\[\[H-NNN\]\])\s*\|\s*—\s*\|"


def plan_updates(project, source: str, updates: list, fictional: bool, lower_only=False,
                 targets=None) -> list:
    """[(H-ID, 旧確信度, 新確信度, 旧ステータス, 新ステータス, 根拠)] を検査して返す。

    targets: 根拠が ACT のとき、その hypotheses（検証対象）。ここに無い仮説は動かさない
    （履歴が ACT を引くのに ACT 側から仮説へのリンクが無い片側リンクを作らないため）。"""
    seen, out = set(), []
    for rid, conf, status, reason in updates:
        if rid in seen:
            raise ToolError(f"{rid} が --update に2回ある")
        seen.add(rid)
        if rid not in project.records or entity_of(rid) != "H":
            raise ToolError(f"仮説 {rid} のレコードが無い")
        if targets is not None and rid not in targets:
            raise ToolError(f"{rid} は {source} の hypotheses（検証対象）に無い。"
                            f"検証対象なら先に {source} の hypotheses と本文「対象仮説:」に足す")
        fm = project.records[rid][1]
        prev = int(fm.get("confidence", "0") or 0)
        if not reason.strip():
            raise ToolError(f"{rid} の根拠が空")
        try:
            new = check_confidence(conf, status, reason, prev_conf=prev, fictional=fictional)
        except ToolError as e:
            raise ToolError(f"{rid}: {e}")
        if lower_only and new > prev:
            raise ToolError(f"{rid}: --lower-only なので確信度を上げられない（{prev}→{new}）。"
                            "机上監査では下げる／据え置くのみ")
        if new > prev:
            require_within_limit(project, source, rid, new)
        out.append((rid, prev, new, fm.get("status", ""), status, reason))
    return out


def effect_text(rows: list) -> str:
    if not rows:
        return "確信度変更なし"
    parts = []
    for rid, prev, new, ps, ns, _ in rows:
        change = f"確信度{prev}→{new}" if prev != new else f"確信度{new}据え置き"
        parts.append(f"{rid} {change}/{ns}" + (f"（{ps}→{ns}）" if ps != ns else ""))
    return ", ".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser(description="承認済みの確信度・ステータス変更を一括反映する")
    ap.add_argument("--source", required=True, help="根拠となる活動(ACT)または意思決定(DEC)のID")
    ap.add_argument("--summary", required=True, help="log.md に書く要約（1行）")
    ap.add_argument("--update", nargs=4, action="append", default=[],
                    metavar=("H-ID", "確信度", "ステータス", "根拠"),
                    help="変更1件。根拠は証拠種別タグ（〈自認〉等）から書く。複数可")
    ap.add_argument("--outcome", help=f"根拠 ACT の判定（{' / '.join(ACT_OUTCOMES)}）を frontmatter に書く")
    ap.add_argument("--log-type", help="log の type（省略時は ACT の type、DEC なら decision）")
    ap.add_argument("--effect", help="log の → の後ろを置き換える（省略時は変更内容から自動生成）")
    ap.add_argument("--lower-only", action="store_true",
                    help="確信度の引き上げを拒否する（/chabudai の机上監査用。下げる／据え置くのみ）")
    ap.add_argument("--date", help="日付（省略時は今日）")
    ap.add_argument("--dry-run", action="store_true", help="書き込まずに結果を表示する")
    ap.add_argument("--project", help="対象プロジェクト slug（省略時は projects/current.md）")
    ap.add_argument("--repo", default=".", help="リポジトリルート")
    a = ap.parse_args()

    _, project, _ = open_project(Path(a.repo).resolve(), a.project)
    date = check_date(a.date) if a.date else today()
    src = a.source
    kind = entity_of(src)
    if src not in project.records or kind not in ("ACT", "DEC"):
        raise ToolError(f"根拠 {src} は実在する ACT か DEC でなければならない（不変ルール1）")
    src_path, src_fm, src_text = project.records[src]
    if a.outcome and kind != "ACT":
        raise ToolError("--outcome は根拠が ACT のときだけ指定できる")
    if a.outcome and a.outcome not in ACT_OUTCOMES:
        raise ToolError(f"--outcome は {' / '.join(ACT_OUTCOMES)} のいずれか")
    if not a.update and not a.outcome:
        raise ToolError("--update も --outcome も無い（変えるものが無い）")

    fictional = kind == "ACT" and is_fictional_activity(src_fm, src_text)
    targets = parse_id_array(src_fm.get("hypotheses", "")) if kind == "ACT" else None
    rows = plan_updates(project, src, [tuple(u) for u in a.update], fictional, a.lower_only, targets)
    log_type = a.log_type or (src_fm.get("type", "") if kind == "ACT" else "decision")
    line = log_line(date, log_type, src, a.summary, a.effect or effect_text(rows))

    ch = Changes()
    for rid, prev, new, _, status, reason in rows:
        path, _, text = project.records[rid]
        text = set_fm(text, "confidence", str(new))
        text = set_fm(text, "status", status)
        text = append_table_row(text, HISTORY_HEADER,
                                f"| {date} | {new} | {status} | {table_cell(reason)} | [[{src}]] |")
        ch.write(path, text)
    if kind == "ACT":
        text = src_text
        if a.outcome:
            text = set_fm(text, "outcome", a.outcome)
        if rows and re.search(rf"^{re.escape(ACT_UPDATE_HEADER)}\s*$", text, re.MULTILINE):
            for rid, prev, new, _, status, reason in rows:
                text = append_table_row(text, ACT_UPDATE_HEADER,
                                        f"| [[{rid}]] | {prev} | {new} | {status} | {table_cell(reason)} |",
                                        placeholder=ACT_PLACEHOLDER)
        ch.write(src_path, text)
    log_path = project.wiki / "log.md"
    ch.write(log_path, append_log_text(ch.read(log_path), line))

    if a.dry_run:
        print("（dry-run: 書き込まない）")
        for p in ch.files:
            print(f"更新予定: {p}")
        print(line)
        return 0
    for p in ch.commit():
        print(f"更新: {p}")
    if refresh_index(project.root):
        print(f"更新: {project.wiki / 'index.md'}")
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(run(main))
