#!/usr/bin/env python3
"""レコード（H / ACT / DEC）を templates/ の雛形から作る。採番からリンク・index・log までを1回で行う。

LLM が手で行うと揺れる部分（採番・ID＝ファイル名＝frontmatter id の三者一致・日付・ステージ・
関係の二重表現・.gitkeep の削除・index 再生成・起票ログ）を引き受ける。
本文の中身（仮説文・前提・テストカード・判断理由など）は作成後に LLM が書く。

    # 仮説（/formulate・/desk-research・/ingest の創発仮説）
    python3 tools/new_record.py H --title "…" --type 課題仮説 [--confidence 3 --reason "〈二次〉…"]
        [--source SELF-ACT-006] [--derived-from SELF-H-003] [--leads-to SELF-H-009] [--led-from SELF-H-004]
    # 活動（/plan・/prototype・/desk-research・/chabudai・/ingest の事後作成）
    python3 tools/new_record.py ACT --title "…" --type interview --hypotheses SELF-H-004,SELF-H-006
        [--riskiest-assumption "…"]
    # 意思決定（/decide）。確信度スナップショット表は全仮説から機械生成する
    python3 tools/new_record.py DEC --title "…" --type stage-transition --based-on SELF-ACT-006

出力の1行目は作成したID、2行目はパス。--dry-run なら書かずに内容を表示する。
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_views import importance, read_stage  # noqa: E402
from hwlint import entity_of, parse_frontmatter, parse_id_array, strip_comments  # noqa: E402
from next_id import next_id  # noqa: E402
from ontology import ACT_TYPES, DEC_TYPES, H_TYPES, STAGES, is_fictional_activity  # noqa: E402
from sync_relations import sync_text  # noqa: E402
from text_ledger import require_initial_limit  # noqa: E402
from wikiops import (  # noqa: E402
    Changes, ToolError, append_log_text, check_confidence, check_date, id_array,
    log_line, open_project, refresh_index, run, set_fm, table_cell, today,
)

DIRS = {"H": "hypotheses", "ACT": "activities", "DEC": "decisions"}
TEMPLATES = {"H": "hypothesis.md", "ACT": "activity.md", "DEC": "decision.md"}


def split_ids(value) -> list:
    """カンマ/空白区切りの ID 列（重複は最初の1つだけ残す）。"""
    return list(dict.fromkeys(x.strip() for x in re.split(r"[,\s]+", value or "") if x.strip()))


def leads_to_cycle(project, leads, led_from) -> list:
    """新仮説 N に N→leads と led_from→N の leads-to を張ったとき閉じる循環の (先, 上流) を返す。
    N は新規なので、循環は「leads のどれかから既存の leads-to を辿って led_from のどれかに届く」ときだけ。"""
    graph = {s: parse_id_array(fm.get("leads-to", "")) for s, (_, fm, _) in project.records.items()}
    hits = []
    for start in leads:
        seen, stack = set(), [start]
        while stack:
            n = stack.pop()
            if n in seen:
                continue
            seen.add(n)
            stack.extend(graph.get(n, []))
        hits += [(start, up) for up in led_from if up in seen]
    return hits


def require(project, ids, kind, flag) -> list:
    for rid in ids:
        if rid not in project.records:
            raise ToolError(f"{flag} の {rid} のレコードが無い")
        if entity_of(rid) != kind:
            raise ToolError(f"{flag} の {rid} は {kind} ではない")
    return ids


def fill_common(text: str, rid: str, title: str) -> str:
    text = set_fm(text, "id", rid)
    text = set_fm(text, "title", title)
    return re.sub(r"^# 短いタイトル$", f"# {title}", text, count=1, flags=re.MULTILINE)


def build_h(project, rid, a, stage, date, ch) -> str:
    if a.type not in H_TYPES:
        raise ToolError(f"仮説の --type は {' / '.join(sorted(H_TYPES))} のいずれか")
    if a.stage not in STAGES:
        raise ToolError(f"--stage は {' / '.join(sorted(STAGES))} のいずれか")
    source = a.source
    if source:
        require(project, [source], "ACT", "--source")
    fictional = bool(source) and is_fictional_activity(project.records[source][1], project.records[source][2])
    reason = a.reason or "初期作成（勘・思いつき）"
    conf = check_confidence(a.confidence, a.status, reason, fictional=fictional)
    if source:
        require_initial_limit(project, source, conf)
    derived = require(project, split_ids(a.derived_from), "H", "--derived-from")
    if len(derived) > 1:
        raise ToolError("--derived-from は1件だけ（cardinality one）")
    leads = require(project, split_ids(a.leads_to), "H", "--leads-to")
    addresses = require(project, split_ids(a.addresses), "H", "--addresses")
    led_from = require(project, split_ids(a.led_from), "H", "--led-from")
    cycle = leads_to_cycle(project, leads, led_from)
    if cycle:
        start, up = cycle[0]
        raise ToolError(f"leads-to が循環する（新仮説→{start}→…→{up}→新仮説）。"
                        "--leads-to と --led-from の向きを見直す")

    text = fill_common(a.template_text, rid, a.title)
    for key, value in (("short-title", a.short_title or ""), ("type", a.type), ("status", a.status),
                       ("confidence", str(conf)), ("stage", a.stage), ("importance", a.importance),
                       ("derived-from", derived[0] if derived else ""), ("leads-to", id_array(leads)),
                       ("addresses", id_array(addresses)), ("core", "true" if a.core else "")):
        text = set_fm(text, key, value)
    text = re.sub(r"^- 派生元: \[\[H-NNN\]\].*$", "- 派生元: なし", text, count=1, flags=re.MULTILINE)
    text = re.sub(r"^\| YYYY-MM-DD \| .*$",
                  f"| {date} | {conf} | {a.status} | {table_cell(reason)} | {f'[[{source}]]' if source else '—'} |",
                  text, count=1, flags=re.MULTILINE)
    text, _ = sync_text(rid, text)

    # 上流仮説の leads-to に新仮説を足す（因果の二重表現は上流側の本文にも張る）
    for up in led_from:
        path, fm, up_text = project.records[up]
        ids = parse_id_array(fm.get("leads-to", ""))
        if rid not in ids:
            up_text = set_fm(ch.read(path) or up_text, "leads-to", id_array(ids + [rid]))
            ch.write(path, sync_text(up, up_text)[0])
    # 紐づける ACT の hypotheses に新仮説を足す
    if source:
        path, fm, act_text = project.records[source]
        ids = parse_id_array(fm.get("hypotheses", ""))
        if rid not in ids:
            act_text = set_fm(ch.read(path) or act_text, "hypotheses", id_array(ids + [rid]))
            ch.write(path, sync_text(source, act_text)[0])
    a.log_entry = ("hypothesis", f"{a.title}", f"新規作成 確信度{conf}/{a.status}"
                   + (f"（{source} で創発）" if source else ""))
    return text


def build_act(project, rid, a, stage, date, ch) -> str:
    if a.type not in ACT_TYPES:
        raise ToolError(f"活動の --type は {' / '.join(sorted(ACT_TYPES))} のいずれか")
    if a.stage not in STAGES:
        raise ToolError(f"--stage は {' / '.join(sorted(STAGES))} のいずれか")
    hyps = require(project, split_ids(a.hypotheses), "H", "--hypotheses")
    if not hyps and a.type != "desk-research":
        raise ToolError("活動には --hypotheses（検証対象の仮説ID）が要る"
                        "（desk-research だけは省略可。起票する仮説を new_record.py H --source で後から紐づける）")
    text = fill_common(a.template_text, rid, a.title)
    text = set_fm(text, "type", a.type)
    text = set_fm(text, "date", date)
    text = set_fm(text, "stage", a.stage)
    text = set_fm(text, "hypotheses", id_array(hyps))
    # 省略時は空にする（雛形の説明文を値として残さない。board は空なら表示しない）
    text = set_fm(text, "riskiest-assumption", (a.riskiest_assumption or "").strip())
    text = set_fm(text, "outcome", "")
    links = " ".join(f"[[{h}]]" for h in hyps)
    text = re.sub(r"^対象仮説: \[\[H-NNN\]\]$", lambda _: f"対象仮説: {links}", text, count=1, flags=re.MULTILINE)
    # 学習カードの「確信度の更新」表の雛形行は、apply_update.py が実際の行で置き換える
    text = text.replace("| [[H-NNN]] | — | — | — | — |", "| — | — | — | — | — |")
    text, _ = sync_text(rid, text)
    target = f"（対象 {' '.join(hyps)}）" if hyps else ""
    a.log_entry = (a.type, f"{a.title} テストカード作成{target}", "検証計画")
    return text


def snapshot_table(project, stage) -> str:
    rows = ["| 仮説 | 確信度 | ステータス | 重要度 |", "|---|---|---|---|"]
    hyps = sorted(project.hyp_records(),
                  key=lambda r: (-importance(r[1], stage), int(r[1].get("confidence", "0") or 0), r[0]))
    for stem, fm, _, _ in hyps:
        rows.append(f"| [[{stem}]] {fm.get('title', '')} | {fm.get('confidence', '')} | "
                    f"{fm.get('status', '')} | {importance(fm, stage)} |")
    return "\n".join(rows) if len(rows) > 2 else "\n".join(rows + ["| — | — | — | — |"])


def build_dec(project, rid, a, stage, date, ch) -> str:
    if a.type not in DEC_TYPES:
        raise ToolError(f"意思決定の --type は {' / '.join(sorted(DEC_TYPES))} のいずれか")
    based = require(project, split_ids(a.based_on), "ACT", "--based-on")
    if not based:
        raise ToolError("意思決定には --based-on（根拠となった活動ID）が要る")
    text = fill_common(a.template_text, rid, a.title)
    text = set_fm(text, "date", date)
    text = set_fm(text, "type", a.type)
    text = set_fm(text, "based-on", id_array(based))
    links = " ".join(f"[[{b}]]" for b in based)
    text = re.sub(r"^根拠となった活動: \[\[ACT-NNN\]\]$", lambda _: f"根拠となった活動: {links}", text, count=1,
                  flags=re.MULTILINE)
    text = re.sub(r"\| 仮説 \| 確信度 \| ステータス \| 重要度 \|\n\|---\|---\|---\|---\|\n\| \[\[H-NNN\]\] \| — \| — \| — \|",
                  lambda _: snapshot_table(project, stage), text, count=1)
    text = text.replace("（[[ACT-NNN]]）", f"（{links}）")
    text = text.replace("（[[H-NNN]] など）", "（戻す仮説を wikilink で書く）")
    text, _ = sync_text(rid, text)
    a.log_entry = None   # 意思決定のログは判断を書き終えてから append_log.py で足す
    return text


BUILDERS = {"H": build_h, "ACT": build_act, "DEC": build_dec}


def main() -> int:
    ap = argparse.ArgumentParser(description="レコードを雛形から作る（採番・リンク・index・log まで）")
    ap.add_argument("kind", choices=list(BUILDERS))
    ap.add_argument("--title", required=True)
    ap.add_argument("--type", required=True, help="H: 仮説タイプ / ACT: 活動タイプ / DEC: 意思決定タイプ")
    ap.add_argument("--stage", help="H/ACT のステージ（省略時は wiki/stage.md の現在ステージ）")
    ap.add_argument("--date", help="ACT/DEC の日付・H の初期履歴の日付（省略時は今日）")
    # H
    ap.add_argument("--confidence", default="1", help="H の初期確信度（既定 1）")
    ap.add_argument("--status", default="未検証", help="H の初期ステータス（既定 未検証）")
    ap.add_argument("--reason", help="H の初期履歴の根拠（確信度3以上は証拠種別タグ必須）")
    ap.add_argument("--source", help="H を創発・起票した活動ID（初期履歴の活動列と、その ACT の hypotheses に入る）")
    ap.add_argument("--short-title", help="H の短ラベル")
    ap.add_argument("--importance", default="auto")
    ap.add_argument("--derived-from", help="派生元の仮説ID（1件）")
    ap.add_argument("--leads-to", help="因果先の仮説ID（カンマ区切り）")
    ap.add_argument("--addresses", help="対応課題の仮説ID（ソリューション仮説・カンマ区切り）")
    ap.add_argument("--led-from", help="この新仮説を leads-to に足す上流の仮説ID（カンマ区切り）")
    ap.add_argument("--core", action="store_true", help="核心仮説にする")
    # ACT
    ap.add_argument("--hypotheses", help="ACT の検証対象の仮説ID（カンマ区切り。desk-research のみ省略可）")
    ap.add_argument("--riskiest-assumption", help="ACT の最もリスクの高い前提（一文）")
    # DEC
    ap.add_argument("--based-on", help="DEC の根拠となった活動ID（カンマ区切り）")
    # 共通
    ap.add_argument("--no-log", action="store_true", help="log.md に起票の行を足さない")
    ap.add_argument("--dry-run", action="store_true", help="書き込まずに作成内容を表示する")
    ap.add_argument("--project", help="対象プロジェクト slug（省略時は projects/current.md）")
    ap.add_argument("--repo", default=".", help="リポジトリルート")
    a = ap.parse_args()

    repo = Path(a.repo).resolve()
    slug, project, prefix = open_project(repo, a.project)
    stage = read_stage(project)
    a.stage = a.stage or stage
    date = check_date(a.date) if a.date else today()
    template = repo / "templates" / TEMPLATES[a.kind]
    if not template.exists():
        raise ToolError(f"雛形が無い: {template}")
    a.template_text = template.read_text(encoding="utf-8")
    if "\n" in a.title or not a.title.strip():
        raise ToolError("--title は1行の空でない文字列にする")

    rid = next_id(project, prefix, a.kind)
    ch = Changes()
    text = BUILDERS[a.kind](project, rid, a, stage, date, ch)
    if parse_frontmatter(text).get("id") != rid:
        raise ToolError("内部エラー: frontmatter id が設定できなかった")
    left = re.findall(r"\[\[(?:H|ACT|DEC)-NNN\]\]", strip_comments(text))
    if left:
        raise ToolError(f"内部エラー: 雛形の仮リンク {left[0]} が残った（templates/ と new_record.py の対応を確認する）")
    d = project.wiki / DIRS[a.kind]
    path = d / f"{rid}.md"
    ch.write(path, text)
    if a.log_entry and not a.no_log:
        log_type, summary, effect = a.log_entry
        log_path = project.wiki / "log.md"
        ch.write(log_path, append_log_text(ch.read(log_path), log_line(date, log_type, rid, summary, effect)))

    if a.dry_run:
        print(rid)
        print(path)
        for p, t in ch.files.items():
            print(f"\n----- {p} -----\n{t if p == path else '（更新）'}")
        return 0
    ch.commit()
    gitkeep = d / ".gitkeep"
    if gitkeep.exists():
        gitkeep.unlink()
    refresh_index(project.root)
    print(rid)
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(run(main))
