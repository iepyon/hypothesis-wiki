#!/usr/bin/env python3
"""Wiki の機械的な読み出し（並べ替え・集計）。/plan と /chabudai が判断の前に読む材料を決定論的に出す。

    python3 tools/query.py next      # /plan: アサンプションマッピング（重要度×確信度の4象限）と優先順
    python3 tools/query.py risks     # /chabudai: 揺さぶる標的の候補（危険象限・背骨・孤立・未カバー課題・架空依存）
    python3 tools/query.py next --json

並べ替えと象限の判定だけを行い、どれを検証する／揺さぶるかは決めない（それは LLM とユーザーの判断）。
閾値は ontology.yaml（importance-weights.focus・assumption-map.high-confidence-min）が正本。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_views import importance, read_stage, relation_edges  # noqa: E402
from hwlint import EVIDENCE_RE, entity_of  # noqa: E402
from ontology import (  # noqa: E402
    FICTIONAL_MARKERS, HIGH_CONFIDENCE_MIN, is_fictional_activity, IMPORTANCE_FOCUS, PROBLEM_TYPES, SOLUTION_TYPES,
)
from wikiops import open_project, run  # noqa: E402

OPEN_STATUSES = {"未検証", "検証中"}
QUADRANTS = {  # (重要度高?, 確信度高?) → ラベル
    (True, False): "重要×証拠なし",
    (True, True): "重要×証拠あり",
    (False, False): "低重要×証拠なし",
    (False, True): "低重要×証拠あり",
}


def conf_of(fm) -> int:
    return int(fm.get("confidence", "0") or 0)


def next_rows(project) -> list:
    stage = read_stage(project)
    rows = []
    for stem, fm, _, _ in project.hyp_records():
        imp, conf = importance(fm, stage), conf_of(fm)
        key = (imp >= IMPORTANCE_FOCUS, conf >= HIGH_CONFIDENCE_MIN)
        rows.append({
            "id": stem, "title": fm.get("title", ""), "type": fm.get("type", ""),
            "confidence": conf, "status": fm.get("status", ""), "importance": imp,
            "quadrant": QUADRANTS[key],
            "candidate": key == (True, False) and fm.get("status") in OPEN_STATUSES,
        })
    # 候補（重要×証拠なし×未検証/検証中）を先頭に、各群の中は 重要度降順 → 確信度昇順 → ID
    rows.sort(key=lambda r: (not r["candidate"], -r["importance"], r["confidence"], r["id"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


def risk_rows(project) -> list:
    stage = read_stage(project)
    edges = relation_edges(project)
    incoming, downstream_graph = {}, {}
    for rel, s, t in edges:
        incoming.setdefault(t, []).append(s)
        # 下流 = この仮説に依存する仮説（因果先 leads-to と、ここから派生した derived-from）
        if rel.field == "leads-to":
            downstream_graph.setdefault(s, set()).add(t)
        elif rel.field == "derived-from":
            downstream_graph.setdefault(t, set()).add(s)

    def downstream(stem):
        seen, stack = set(), [stem]
        while stack:
            for n in downstream_graph.get(stack.pop(), ()):
                if n not in seen and n != stem:
                    seen.add(n)
                    stack.append(n)
        return sorted(seen)

    fictional_acts = {s for s, (_, fm, body) in project.records.items()
                      if entity_of(s) == "ACT" and is_fictional_activity(fm, body)}
    addressed_by = {}
    for rel, s, t in edges:
        if rel.field == "addresses":
            addressed_by.setdefault(t, []).append(s)

    rows = []
    for stem, fm, _, hist in project.hyp_records():
        imp, conf = importance(fm, stage), conf_of(fm)
        # 現在の確信度まで最後に引き上げた行の根拠が架空/シミュレーションか
        raise_row = None
        for prev, row in zip(hist, hist[1:]):
            if row["confidence"].isdigit() and prev["confidence"].isdigit() \
                    and int(row["confidence"]) > int(prev["confidence"]):
                raise_row = row
        fictional = bool(raise_row) and (
            "〈架空〉" in raise_row["reason"]
            or any(m in raise_row["reason"] for m in FICTIONAL_MARKERS)
            or any(a in fictional_acts for a in EVIDENCE_RE.findall(raise_row["activity"])))
        down = downstream(stem)
        refs = sorted(set(incoming.get(stem, [])))
        flags = []
        if imp >= IMPORTANCE_FOCUS and conf >= HIGH_CONFIDENCE_MIN:
            flags.append("危険象限")
        if len(down) >= 2:
            flags.append("背骨")
        if not refs and conf >= 5:
            flags.append("孤立")
        if fm.get("type") in PROBLEM_TYPES and imp >= IMPORTANCE_FOCUS and not [
                v for v in addressed_by.get(stem, []) if project.records[v][1].get("status") != "反証"]:
            if any(project.records[s][1].get("type") in SOLUTION_TYPES for s in project.records):
                flags.append("未カバー課題")
        if fictional and conf >= 5:
            flags.append("架空依存")
        rows.append({
            "id": stem, "title": fm.get("title", ""), "type": fm.get("type", ""),
            "confidence": conf, "status": fm.get("status", ""), "importance": imp,
            "downstream": down, "referenced_by": refs, "flags": flags,
        })
    rows.sort(key=lambda r: ("危険象限" not in r["flags"], -len(r["flags"]), -len(r["downstream"]),
                             -r["confidence"], r["id"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


def print_next(rows):
    print(f"重要=重要度{IMPORTANCE_FOCUS}以上 ／ 証拠あり=確信度{HIGH_CONFIDENCE_MIN}以上。"
          "★=検証候補（重要×証拠なし×未検証/検証中）\n")
    print("| 順 | 候補 | 仮説 | タイプ | 確信度 | ステータス | 重要度 | 象限 |")
    print("|---|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['rank']} | {'★' if r['candidate'] else ''} | {r['id']} {r['title']} | {r['type']} | "
              f"{r['confidence']} | {r['status']} | {r['importance']} | {r['quadrant']} |")


def print_risks(rows):
    print("危険象限=重要×確信度高 ／ 背骨=下流（因果先・派生先）2件以上 ／ 孤立=被参照ゼロで確信度5以上 ／ "
          "未カバー課題=反証されていない対応ソリューションが無い重要課題 ／ 架空依存=最後の引き上げが架空データ由来\n")
    print("| 順 | 仮説 | 確信度 | ステータス | 重要度 | 下流 | 被参照 | 標的の理由 |")
    print("|---|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['rank']} | {r['id']} {r['title']} | {r['confidence']} | {r['status']} | {r['importance']} | "
              f"{len(r['downstream'])} | {len(r['referenced_by'])} | {'・'.join(r['flags']) or '—'} |")


def main() -> int:
    ap = argparse.ArgumentParser(description="Wiki の機械的な読み出し（/plan・/chabudai の材料）")
    ap.add_argument("query", choices=["next", "risks"])
    ap.add_argument("--json", action="store_true", help="JSON で出力する")
    ap.add_argument("--project", help="対象プロジェクト slug（省略時は projects/current.md）")
    ap.add_argument("--repo", default=".", help="リポジトリルート")
    a = ap.parse_args()
    _, project, _ = open_project(Path(a.repo).resolve(), a.project)
    rows = next_rows(project) if a.query == "next" else risk_rows(project)
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        (print_next if a.query == "next" else print_risks)(rows)
    return 0


if __name__ == "__main__":
    sys.exit(run(main))
