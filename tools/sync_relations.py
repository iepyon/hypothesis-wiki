#!/usr/bin/env python3
"""関係の二重表現を揃える: frontmatter を正として、本文に無い wikilink を補う。

ontology.yaml で must-wikilink: true の関係（derived-from / leads-to / hypotheses / based-on）について、
frontmatter に書いた参照が本文 wikilink に無ければ、関係ごとに宣言した位置へ足す:
  - H   : body-section の節（## 系譜）に「- <label>: [[ID]]」の箇条を足す
          （「- <label>: なし…」の行があればそれを置き換える。節が無ければ ## 確信度履歴 の前に作る）
  - ACT/DEC: body-line の行（対象仮説: / 根拠となった活動:）の末尾に「 [[ID]]」を足す
          （行が無ければ H1 の直後に作る）
既にある wikilink や説明文には触らない（足すだけ。消さない）。

    python3 tools/sync_relations.py                 # 現在プロジェクトの全レコードを補完
    python3 tools/sync_relations.py SELF-H-004      # 指定レコードだけ
    python3 tools/sync_relations.py --check         # 書き換えずに不足を報告（不足があれば exit 1）
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hwlint import WIKILINK_RE, entity_of, parse_frontmatter, parse_id_array, strip_comments, strip_frontmatter  # noqa: E402
from ontology import RELATIONS  # noqa: E402
from wikiops import ToolError, open_project, run  # noqa: E402


def body_links(text: str) -> set:
    return {t.strip() for t in WIKILINK_RE.findall(strip_comments(strip_frontmatter(text)))}


def missing_links(stem: str, text: str) -> list:
    """[(relation, ID)] — frontmatter にあって本文 wikilink に無いもの。"""
    fm, links, ent = parse_frontmatter(text), body_links(text), entity_of(stem)
    out = []
    for rel in RELATIONS:
        if rel.domain != ent or not rel.must_wikilink:
            continue
        out += [(rel, rid) for rid in parse_id_array(fm.get(rel.field, "")) if rid not in links]
    return out


def _add_to_section(lines: list, section: str, label: str, rid: str) -> list:
    heading = f"## {section}"
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip() == heading)
    except StopIteration:
        at = next((i for i, ln in enumerate(lines) if ln.strip() == "## 確信度履歴"), len(lines))
        return lines[:at] + [heading, "", f"- {label}: [[{rid}]]", ""] + lines[at:]
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^#{1,2}\s", lines[i])), len(lines))
    for i in range(start + 1, end):
        if re.match(rf"^-\s*{re.escape(label)}\s*[:：]\s*なし", lines[i]):
            lines[i] = f"- {label}: [[{rid}]]"
            return lines
    last = max((i for i in range(start + 1, end) if lines[i].strip()), default=start)
    if last == start:
        return lines[:start + 1] + ["", f"- {label}: [[{rid}]]"] + lines[start + 1:]
    return lines[:last + 1] + [f"- {label}: [[{rid}]]"] + lines[last + 1:]


def _add_to_line(lines: list, prefix: str, rid: str) -> list:
    for i, ln in enumerate(lines):
        if re.match(rf"^{re.escape(prefix)}\s*[:：]", ln):
            lines[i] = ln.rstrip() + f" [[{rid}]]"
            return lines
    h1 = next((i for i, ln in enumerate(lines) if ln.startswith("# ")), None)
    if h1 is None:
        raise ToolError(f"本文に H1 が無く「{prefix}:」行を置く場所が決まらない")
    return lines[:h1 + 1] + ["", f"{prefix}: [[{rid}]]"] + lines[h1 + 1:]


def sync_text(stem: str, text: str):
    """(新しい本文, 足した [(関係ラベル, ID)]) を返す。"""
    added = []
    for rel, rid in missing_links(stem, text):
        lines = text.split("\n")
        if rel.body_section:
            lines = _add_to_section(lines, rel.body_section, rel.label, rid)
        elif rel.body_line:
            lines = _add_to_line(lines, rel.body_line, rid)
        else:
            raise ToolError(f"関係 {rel.name} に body-section / body-line が宣言されていない（ontology.yaml）")
        text = "\n".join(lines)
        added.append((rel.label, rid))
    return text, added


def main() -> int:
    ap = argparse.ArgumentParser(description="frontmatter の関係を本文 wikilink に補完する")
    ap.add_argument("ids", nargs="*", help="対象レコードID（省略時は全レコード）")
    ap.add_argument("--check", action="store_true", help="書き換えずに不足を報告する")
    ap.add_argument("--project", help="対象プロジェクト slug（省略時は projects/current.md）")
    ap.add_argument("--repo", default=".", help="リポジトリルート")
    args = ap.parse_args()
    _, project, _ = open_project(Path(args.repo).resolve(), args.project)
    targets = args.ids or sorted(project.records)
    unknown = [t for t in targets if t not in project.records]
    if unknown:
        raise ToolError(f"レコードが無い: {' '.join(unknown)}")
    total = 0
    for stem in targets:
        path, _, text = project.records[stem]
        new, added = sync_text(stem, text)
        for label, rid in added:
            print(f"{'不足' if args.check else '追記'}: {stem} 本文に {label} [[{rid}]]")
        total += len(added)
        if added and not args.check:
            path.write_text(new, encoding="utf-8")
    if not total:
        print("不足なし")
    return 1 if (args.check and total) else 0


if __name__ == "__main__":
    sys.exit(run(main))
