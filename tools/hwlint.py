#!/usr/bin/env python3
"""仮説検証Wiki の決定論的 lint。

CLAUDE.md の不変ルールのうち機械検証可能なものだけをチェックする。
意味的チェック（矛盾する仮説・長期放置など）は /lint スキル（LLM）が担い、両者で併用する。
"""
import argparse
import re
import sys
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# 語彙(enum)・型・関係・状態機械の定義は ontology.yaml が唯一の正本。ここには再定義しない。
from ontology import (  # noqa: E402
    STATUSES, STAGES, H_TYPES, ACT_TYPES, DEC_TYPES, ID_RE,
    CONFIDENCE_MIN, CONFIDENCE_MAX, FICTIONAL_CAP, FICTIONAL_MARKERS, is_fictional_activity,
    EVIDENCE_TAGS, EVIDENCE_LADDER, EVIDENCE_RANK, EVIDENCE_FLOOR,
    STATUS_BOUNDS, RELATIONS, ACT_OUTCOMES,
)


@dataclass
class Problem:
    level: str    # "error" | "warning"
    where: str    # レコードID または パス
    check: str    # チェック名（kebab-case）
    message: str


def parse_frontmatter(text: str) -> dict:
    m = re.match(r"^---\n(.*?)\n---(?:\n|$)", text, re.DOTALL)
    if not m:
        return {}
    fm = {}
    for line in m.group(1).splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fm[key.strip()] = re.sub(r"\s+#.*$", "", value).strip()
    return fm


def parse_id_array(value: str) -> list:
    return [x.strip() for x in value.strip("[]").split(",") if x.strip()]


def entity_of(stem: str) -> str:
    """レコード stem からエンティティ種別（H/ACT/DEC）を返す。該当なしは空。"""
    for infix in ("H", "ACT", "DEC"):
        if f"-{infix}-" in stem:
            return infix
    return ""


def strip_frontmatter(text: str) -> str:
    return re.sub(r"^---\n.*?\n---\n", "", text, count=1, flags=re.DOTALL)


def strip_comments(text: str) -> str:
    """HTMLコメント（<!-- ... -->）を除去する。コメント内の例示 wikilink は
    Obsidian でもグラフ辺を作らないため、リンク検査の対象から外す。"""
    return re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)


HISTORY_HEADER = "## 確信度履歴"


def parse_history(body: str) -> list:
    rows, in_section = [], False
    for line in body.splitlines():
        if line.startswith("## "):
            in_section = line.strip() == HISTORY_HEADER
            continue
        if in_section and line.lstrip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 5 and re.match(r"\d{4}-\d{2}-\d{2}$", cells[0]):
                rows.append({"date": cells[0], "confidence": cells[1],
                             "status": cells[2], "reason": cells[3], "activity": cells[4]})
    return rows


class Project:
    def __init__(self, root: Path):
        self.root = root
        self.slug = root.name
        self.wiki = root / "wiki"
        self.records = {}
        self.history = {}   # H レコードの確信度履歴を読込時に1回だけパースしてキャッシュ
        self.stray = []
        for sub in ("hypotheses", "activities", "decisions"):
            d = self.wiki / sub
            if not d.is_dir():
                continue
            for p in sorted(d.glob("*.md")):
                if not ID_RE.match(p.stem):
                    if not p.stem.endswith("-script"):
                        self.stray.append(p)
                    continue
                text = p.read_text(encoding="utf-8")
                self.records[p.stem] = (p, parse_frontmatter(text), text)
                if "-H-" in p.stem:
                    self.history[p.stem] = parse_history(text)
        log_path = self.wiki / "log.md"
        self.log = log_path.read_text(encoding="utf-8") if log_path.exists() else ""

    @cached_property
    def prefix(self) -> str:
        for rid in self.records:
            m = re.match(r"^([A-Z0-9]+)-", rid)
            if m:
                return m.group(1)
        return self.slug.upper()

    def hyp_records(self):
        """仮説レコードを (stem, fm, body, history) で列挙する。history はキャッシュ済み。"""
        for stem, (_, fm, body) in self.records.items():
            if "-H-" in stem:
                yield stem, fm, body, self.history[stem]


def check_id_matches_filename(project) -> list:
    """frontmatter id はファイル名と完全一致（接頭辞つき）。規約外ファイル名も報告。"""
    problems = []
    for stem, (path, fm, _) in project.records.items():
        fid = fm.get("id", "")
        if fid != stem:
            problems.append(Problem("error", stem, "id-filename",
                                    f"frontmatter id '{fid}' がファイル名 '{stem}' と一致しない"))
    for p in project.stray:
        problems.append(Problem("warning", str(p), "id-filename",
                                "レコード名が ID 規約（<PREFIX>-H/ACT/DEC-NNN）に合わない"))
    return problems


def check_vocabulary(project) -> list:
    """status・type・stage・confidence の語彙/範囲を規約に照らして検証する。"""
    problems = []
    for stem, (_, fm, _) in project.records.items():
        if "-H-" in stem:
            if fm.get("status") not in STATUSES:
                problems.append(Problem("error", stem, "vocab", f"status '{fm.get('status')}' は規約外"))
            c = fm.get("confidence", "")
            if not (c.isdigit() and CONFIDENCE_MIN <= int(c) <= CONFIDENCE_MAX):
                problems.append(Problem("error", stem, "vocab",
                    f"confidence '{c}' は {CONFIDENCE_MIN}-{CONFIDENCE_MAX} の整数でない"))
            if fm.get("type") not in H_TYPES:
                problems.append(Problem("error", stem, "vocab", f"type '{fm.get('type')}' は規約外"))
            imp = fm.get("importance", "auto")
            if imp != "auto" and not (imp.isdigit() and CONFIDENCE_MIN <= int(imp) <= CONFIDENCE_MAX):
                problems.append(Problem("error", stem, "vocab",
                    f"importance '{imp}' は auto か {CONFIDENCE_MIN}-{CONFIDENCE_MAX}"))
        if "-ACT-" in stem and fm.get("type") not in ACT_TYPES:
            problems.append(Problem("error", stem, "vocab", f"type '{fm.get('type')}' は規約外"))
        if "-ACT-" in stem and fm.get("outcome", "") and fm.get("outcome") not in ACT_OUTCOMES:
            problems.append(Problem("error", stem, "vocab",
                f"outcome '{fm.get('outcome')}' は規約外（{' / '.join(ACT_OUTCOMES)}、未実施は空）"))
        if "-DEC-" in stem and fm.get("type") not in DEC_TYPES:
            problems.append(Problem("error", stem, "vocab", f"type '{fm.get('type')}' は規約外"))
        if ("-H-" in stem or "-ACT-" in stem) and fm.get("stage") not in STAGES:
            problems.append(Problem("error", stem, "vocab", f"stage '{fm.get('stage')}' は規約外"))
    return problems


EVIDENCE_RE = re.compile(r"\[\[([A-Z0-9]+-(?:ACT|DEC)-\d+)\]\]")


def check_history_consistency(project) -> list:
    """不変ルール2: frontmatter の confidence/status は確信度履歴テーブルの最終行と一致する。"""
    problems = []
    for stem, fm, _, rows in project.hyp_records():
        if not rows:
            problems.append(Problem("error", stem, "history", "確信度履歴テーブルが無い/パースできない"))
            continue
        last = rows[-1]
        if last["confidence"] != fm.get("confidence"):
            problems.append(Problem("error", stem, "history",
                f"frontmatter confidence={fm.get('confidence')} と履歴最終行 {last['confidence']} が不一致"))
        if last["status"] != fm.get("status"):
            problems.append(Problem("error", stem, "history",
                f"frontmatter status={fm.get('status')} と履歴最終行 {last['status']} が不一致"))
    return problems


def check_evidence_links(project) -> list:
    """不変ルール1: 初期行以降の確信度・ステータス変更は必ず実在する ACT/DEC に紐づく。"""
    problems = []
    for stem, _, _, rows in project.hyp_records():
        for i, row in enumerate(rows):
            if i == 0:
                continue  # 初期作成行のみ根拠レコード免除（desk-research を書くのは任意）
            ids = EVIDENCE_RE.findall(row["activity"])
            if not ids:
                problems.append(Problem("error", stem, "evidence",
                    f"履歴 {row['date']} 行（確信度{row['confidence']}）に [[ACT/DEC]] の証拠リンクが無い"))
            for rid in ids:
                if rid not in project.records:
                    problems.append(Problem("error", stem, "evidence",
                        f"履歴の証拠 [[{rid}]] のレコードが存在しない"))
    return problems


WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")


def check_frontmatter_refs(project) -> list:
    """frontmatter の関係リンクを ontology.yaml の宣言で検証する。

    各関係（derived-from / leads-to / addresses / hypotheses / based-on）について、
    その関係の domain 種別を持つレコードの frontmatter 参照を、接頭辞つき・実在・
    range 種別・（サブタイプ制約があればサブタイプ）・（単一関係の）cardinality で検証する。
    """
    problems = []
    prefix = project.prefix
    for stem, (_, fm, _) in project.records.items():
        ent = entity_of(stem)
        for rel in RELATIONS:
            if rel.domain != ent:
                continue
            ids = parse_id_array(fm.get(rel.field, ""))
            if not ids:
                continue
            # domain サブタイプ制約（例: addresses はソリューション仮説だけが持てる）
            if rel.domain_subtypes and fm.get("type") not in rel.domain_subtypes:
                problems.append(Problem("error", stem, "refs",
                    f"frontmatter {rel.field} は {'・'.join(sorted(rel.domain_subtypes))} だけが持てる"
                    f"（この仮説は '{fm.get('type')}'）"))
            # cardinality（単一関係に複数）
            if rel.is_single and len(ids) > 1:
                problems.append(Problem("error", stem, "refs",
                    f"frontmatter {rel.field} は単一参照（cardinality one）だが {len(ids)} 件ある"))
            for rid in ids:
                if not rid.startswith(prefix + "-"):
                    problems.append(Problem("error", stem, "refs",
                        f"frontmatter {rel.field} '{rid}' が接頭辞つきでない（{prefix}-… に統一する）"))
                    continue
                if rid not in project.records:
                    problems.append(Problem("error", stem, "refs",
                        f"frontmatter {rel.field} '{rid}' のレコードが存在しない"))
                    continue
                # range 種別（例: hypotheses は H を、based-on は ACT を指す）
                target_fm = project.records[rid][1]
                if entity_of(rid) != rel.range:
                    problems.append(Problem("error", stem, "refs",
                        f"frontmatter {rel.field} '{rid}' は {rel.range} を指すべき"
                        f"（{entity_of(rid)} を指している）"))
                elif rel.range_subtypes and target_fm.get("type") not in rel.range_subtypes:
                    problems.append(Problem("error", stem, "refs",
                        f"frontmatter {rel.field} '{rid}' は {'・'.join(sorted(rel.range_subtypes))} を指すべき"
                        f"（'{target_fm.get('type')}' を指している）"))
    return problems


def check_relation_wikilinks(project) -> list:
    """二重表現規約: must-wikilink な関係は frontmatter 参照が本文 wikilink にも現れる。

    frontmatter 配列だけでは Obsidian グラフに辺が出ないため、本文に [[…]] を張る規約。
    新規約のため warning 運用（検出のみ）。"""
    problems = []
    prefix = project.prefix
    for stem, (_, fm, body) in project.records.items():
        ent = entity_of(stem)
        body_links = {t.strip() for t in WIKILINK_RE.findall(strip_comments(strip_frontmatter(body)))}
        for rel in RELATIONS:
            if rel.domain != ent or not rel.must_wikilink:
                continue
            for rid in parse_id_array(fm.get(rel.field, "")):
                if rid.startswith(prefix + "-") and rid in project.records and rid not in body_links:
                    problems.append(Problem("warning", stem, "relation-wikilink",
                        f"frontmatter {rel.field}（{rel.label}）'{rid}' が本文 wikilink [[{rid}]] に無い"
                        f"（二重表現規約: Obsidian グラフに辺を出すため本文にも張る）"))
    return problems


def check_wikilinks(project) -> list:
    """本文の wikilink が vault 内で解決すること。schema層（/入り）への wikilink は規約違反。"""
    problems = []
    all_names = {p.stem for p in project.root.parent.glob("*/wiki/**/*.md")}
    for stem, (_, _, body) in project.records.items():
        for target in WIKILINK_RE.findall(strip_comments(strip_frontmatter(body))):
            target = target.strip()
            if "/" in target:
                problems.append(Problem("error", stem, "wikilink",
                    f"[[{target}]] — schema層への参照は wikilink でなく相対mdリンクで書く規約"))
            elif target not in all_names:
                problems.append(Problem("error", stem, "wikilink", f"[[{target}]] が解決しない（リンク切れ）"))
    return problems


MDLINK_RE = re.compile(r"\[[^\]\n]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def check_relative_links(project) -> list:
    """相対mdリンク（schema層・ファイルへの参照）のリンク先が実在する。

    `../` の深さは参照元の位置で変わる（wiki/ 直下は ../../../、wiki/<種別>/ 配下は ../../../../）。
    深さを誤るとリンク切れになるので、レコード・wiki 直下・views のリンクを実在確認する。
    URL・ページ内アンカー・HTMLコメント内の例示は対象外。"""
    problems = []
    files = [p for p, _, _ in project.records.values()]
    files += sorted(project.wiki.glob("*.md")) + sorted((project.wiki / "views").glob("*.md"))
    for path in files:
        text = strip_comments(path.read_text(encoding="utf-8"))
        # インラインコード内の例示（`[x](y)`）は除く
        text = re.sub(r"`[^`\n]*`", "", text)
        for target in MDLINK_RE.findall(text):
            if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("#"):
                continue
            rel = target.split("#", 1)[0]
            if rel and not (path.parent / rel).exists():
                where = path.stem if path.stem in project.records else str(path.relative_to(project.root))
                problems.append(Problem("error", where, "relative-link",
                    f"相対リンク ({target}) のリンク先が無い（../ の深さを参照元の位置で確認する）"))
    return problems


def check_id_sequence(project) -> list:
    """不変ルール5: ID 重複禁止。欠番は log.md の取り下げ記録があれば正常、なければ warning。"""
    problems = []
    prefix = project.prefix
    seen = {}
    for stem, (_, fm, _) in project.records.items():
        fid = fm.get("id", stem)
        if fid in seen:
            problems.append(Problem("error", stem, "id-seq", f"id '{fid}' が {seen[fid]} と重複"))
        seen[fid] = stem
    log_lines = project.log.splitlines()
    for kind in ("H", "ACT", "DEC"):
        pat = re.compile(rf"^{re.escape(prefix)}-{kind}-(\d+)$")
        nums = sorted(int(m.group(1)) for rid in project.records if (m := pat.match(rid)))
        if not nums:
            continue
        for missing in sorted(set(range(1, max(nums) + 1)) - set(nums)):
            mid = f"{prefix}-{kind}-{missing:03d}"
            if not any(mid in line and "取り下げ" in line for line in log_lines):
                problems.append(Problem("warning", mid, "id-seq",
                                        "欠番だが log.md に取り下げ記録が見当たらない"))
    # 取り下げ済みIDが再び使われていないか（最大番号を取り下げた後に「既存最大+1」で数えると再利用される）
    withdrawn = re.compile(rf"\|\s*({re.escape(prefix)}-(?:H|ACT|DEC)-\d+)\s+取り下げ")
    for line in log_lines:
        m = withdrawn.search(line)
        if m and m.group(1) in project.records:
            problems.append(Problem("error", m.group(1), "id-seq",
                                    "log.md で取り下げ済みのIDが再利用されている（tools/next_id.py で採番する）"))
    return problems


def check_log_sync(project) -> list:
    """不変ルール2: 履歴テーブルへの追記（2行目以降）は log.md にも記録される。

    log.md は接頭辞つき ID（SELF-H-001）でも短縮 ID（H-001）でも書かれうる。
    確信度変更は `確信度X→Y` でも短縮 `4→6` でも記録されうるので、両方を許容する。
    """
    problems = []
    log_lines = project.log.splitlines()
    for stem, _, _, rows in project.hyp_records():
        m = re.search(r"(H-\d+)$", stem)
        short = m.group(1) if m else stem
        for row in rows[1:]:
            conf = row["confidence"]
            pattern = rf"(?:→\s*|確信度[^|]*?){re.escape(conf)}(?!\d)"
            if not any((stem in line or short in line) and re.search(pattern, line)
                       for line in log_lines):
                problems.append(Problem("warning", stem, "log-sync",
                    f"履歴 {row['date']} 行（確信度{conf}）に対応する log.md 記録が見当たらない"))
    return problems


def check_index_sync(project) -> list:
    """index.md の表は gen_views.py index の生成ブロック。レコードと食い違えば古い（再生成漏れ）。"""
    from gen_views import index_block_problem   # gen_views は hwlint を import するので遅延 import
    found = index_block_problem(project)
    return [Problem(found[0], "index.md", "index-sync", found[1])] if found else []


def check_fictional_cap(project) -> list:
    """架空/シミュレーションデータ由来の確信度は上限 FICTIONAL_CAP（それ超は実観測に限る）。

    履歴の**全行**を走査する（最終行だけでなく、確信度を上限超へ押し上げた中間行の
    架空根拠も取りこぼさない）。行の根拠が架空と判定されるのは、(a) 紐づく ACT が
    架空由来（title か `生データ:` 行にマーカー。ontology.is_fictional_activity）、(b) 根拠セルに 〈架空〉タグ、(c) 根拠セルに架空マーカー、のいずれか。"""
    problems = []
    fictional_acts = {stem for stem, (_, fm, body) in project.records.items()
                      if "-ACT-" in stem and is_fictional_activity(fm, body)}
    for stem, _, _, rows in project.hyp_records():
        for row in rows:
            rc = row["confidence"]
            if not rc.isdigit() or int(rc) <= FICTIONAL_CAP:
                continue
            hit = [rid for rid in EVIDENCE_RE.findall(row["activity"]) if rid in fictional_acts]
            tagged = "〈架空〉" in row["reason"] or any(m in row["reason"] for m in FICTIONAL_MARKERS)
            if hit or tagged:
                src = "・".join(hit) if hit else "〈架空〉タグ"
                problems.append(Problem("error", stem, "fictional-cap",
                    f"履歴 {row['date']} 行 confidence={rc} だが根拠が架空/シミュレーション"
                    f"（{src}）。上限{FICTIONAL_CAP}"))
    return problems


def check_evidence_tags(project) -> list:
    """証拠の階梯: 履歴2行目以降の根拠セルには証拠種別タグを付ける（新規約のため warning 運用）。"""
    problems = []
    for stem, _, _, rows in project.hyp_records():
        for row in rows[1:]:
            if not any(tag in row["reason"] for tag in EVIDENCE_TAGS):
                problems.append(Problem("warning", stem, "evidence-tag",
                    f"履歴 {row['date']} 行の根拠に証拠種別タグ（〈自認〉〈実コスト〉等）が無い"))
    return problems


def check_status_confidence(project) -> list:
    """status × confidence の矛盾検出（2軸の食い違い）。ontology.yaml の status-bounds に照らす。"""
    problems = []
    for stem, fm, _, _ in project.hyp_records():
        status, c = fm.get("status"), fm.get("confidence", "")
        if not c.isdigit() or status not in STATUS_BOUNDS:
            continue
        conf, b = int(c), STATUS_BOUNDS[status]
        if "min" in b and conf < b["min"]:
            problems.append(Problem("warning", stem, "status-confidence",
                f"status={status} なのに confidence={conf}（{b['min']} 以上が自然）"))
        if "max" in b and conf > b["max"]:
            problems.append(Problem("warning", stem, "status-confidence",
                f"status={status} なのに confidence={conf}（{b['max']} 以下が自然）"))
    return problems


def _floor_for(conf: int):
    """確信度 conf に要求される証拠の階梯の最低段名を返す（無ければ None）。"""
    for min_conf, name in EVIDENCE_FLOOR:   # min-confidence の降順
        if conf >= min_conf:
            return name
    return None


def check_evidence_floor(project) -> list:
    """確信度の帯に対して証拠の階梯が弱すぎないか（例: confidence 7 を〈発言〉だけで支えていないか）。

    根拠タグに階梯タグが1つも無い場合は evidence-tag / fictional-cap の担当なので二重報告しない。
    階梯タグが在るのにその最強が要求段未満のときだけ warning にする。"""
    problems = []
    for stem, fm, _, rows in project.hyp_records():
        c = fm.get("confidence", "")
        if not c.isdigit():
            continue
        floor = _floor_for(int(c))
        if floor is None:
            continue
        ranks = [EVIDENCE_RANK[name] for name in EVIDENCE_RANK
                 for row in rows if f"〈{name}〉" in row["reason"]]
        if not ranks:
            continue
        if max(ranks) < EVIDENCE_RANK[floor]:
            problems.append(Problem("warning", stem, "evidence-floor",
                f"confidence={c} には〈{floor}〉以上の証拠が要るが、根拠タグの最強は"
                f"〈{EVIDENCE_LADDER[max(ranks)]}〉止まり（証拠の階梯に対し確信度が高い）"))
    return problems


def check_dec_based_on(project) -> list:
    """DEC は根拠となる活動（based-on）に紐づく。根拠なき意思決定を検出する（warning）。"""
    problems = []
    for stem, (_, fm, _) in project.records.items():
        if "-DEC-" not in stem:
            continue
        if not parse_id_array(fm.get("based-on", "")):
            problems.append(Problem("warning", stem, "dec-based-on",
                "DEC に based-on（根拠活動）が無い（意思決定は活動 [[ACT-NNN]] に紐づける）"))
    return problems


def check_relation_cycles(project) -> list:
    """H→H 関係（derived-from / leads-to）の自己参照・循環を検出する（error）。"""
    problems = []
    for rel in RELATIONS:
        if not (rel.domain == "H" and rel.range == "H"):
            continue
        graph = {}
        for stem, (_, fm, _) in project.records.items():
            if entity_of(stem) != "H":
                continue
            graph[stem] = [r for r in parse_id_array(fm.get(rel.field, "")) if r in project.records]
        for node, outs in graph.items():
            if node in outs:
                problems.append(Problem("error", node, "relation-cycle",
                    f"{rel.field}（{rel.label}）が自己参照している"))
        # DFS で閉路検出（自己参照は上で報告済みなので除く）
        WHITE, GRAY, BLACK = 0, 1, 2
        color = {n: WHITE for n in graph}
        reported = set()

        def visit(n, path):
            color[n] = GRAY
            for m in graph.get(n, []):
                if m == n:
                    continue
                if color.get(m) == GRAY and m in path:
                    cyc = path[path.index(m):] + [m]
                    key = frozenset(cyc)
                    if key not in reported:
                        reported.add(key)
                        problems.append(Problem("error", n, "relation-cycle",
                            f"{rel.field}（{rel.label}）に循環: {' → '.join(cyc)}"))
                elif color.get(m) == WHITE:
                    visit(m, path + [m])
            color[n] = BLACK

        for n in graph:
            if color[n] == WHITE:
                visit(n, [n])
    return problems


CHECKS = [check_id_matches_filename, check_vocabulary, check_history_consistency, check_evidence_links,
          check_frontmatter_refs, check_wikilinks, check_relation_wikilinks,
          check_id_sequence, check_log_sync, check_index_sync, check_fictional_cap,
          check_evidence_tags, check_status_confidence, check_evidence_floor,
          check_dec_based_on, check_relation_cycles, check_relative_links]


def lint_project(root: Path) -> list:
    project = Project(root)
    problems = []
    for check in CHECKS:
        problems.extend(check(project))
    return problems


def resolve_targets(repo: Path, args) -> list:
    projects_dir = repo / "projects"
    if args.all:
        return [d for d in sorted(projects_dir.iterdir()) if (d / "wiki").is_dir()]
    slug = args.project
    if not slug:
        current = (projects_dir / "current.md").read_text(encoding="utf-8")
        m = re.search(r"current-project:\s*(\S+)", current)
        slug = m.group(1) if m else None
    if not slug or not (projects_dir / slug / "wiki").is_dir():
        sys.exit(f"プロジェクトが見つからない: {slug!r}")
    return [projects_dir / slug]


def main() -> int:
    ap = argparse.ArgumentParser(description="仮説検証Wiki の決定論的 lint")
    ap.add_argument("--project", help="対象プロジェクト slug（省略時は projects/current.md の current-project）")
    ap.add_argument("--all", action="store_true", help="全プロジェクトを対象にする")
    ap.add_argument("--repo", default=".", help="リポジトリルート")
    args = ap.parse_args()
    repo = Path(args.repo).resolve()
    exit_code = 0
    for root in resolve_targets(repo, args):
        problems = lint_project(root)
        errors = [p for p in problems if p.level == "error"]
        warnings = [p for p in problems if p.level == "warning"]
        print(f"== {root.name}: error {len(errors)} / warning {len(warnings)}")
        for p in problems:
            print(f"  [{p.level}] {p.check} | {p.where} | {p.message}")
        if errors:
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
