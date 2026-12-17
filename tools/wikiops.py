#!/usr/bin/env python3
"""更新系ツールの共有部品（next_id / new_record / apply_update / append_log / sync_relations / new_project）。

LLM が手で行うと揺れる「決まった値をどこにどう書くか」を1か所に集める:
プロジェクト解決・接頭辞・frontmatter の書き換え・表への行追記・log.md への追記・
複数ファイルの一括書き込み（検証がすべて通ってから書く＝途中で失敗しても半端な状態を残さない）。
値そのもの（確信度をいくつにするか・仮説文・学び）は決めない。それは LLM と人間の仕事。
"""
import datetime
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hwlint import Project, _floor_for  # noqa: E402
from ontology import (  # noqa: E402
    CONFIDENCE_MAX, CONFIDENCE_MIN, EVIDENCE_LADDER, EVIDENCE_RANK, EVIDENCE_TAGS, FICTIONAL_CAP,
    FICTIONAL_MARKERS, LOG_TYPES, STATUS_BOUNDS, STATUSES,
)


class ToolError(Exception):
    """入力が規約に反するときに投げる。CLI は先頭行に「エラー:」を付けて exit 2 で終える。"""


# ---- プロジェクト解決 ----

def current_slug(repo: Path):
    current = repo / "projects" / "current.md"
    if not current.exists():
        return None
    m = re.search(r"current-project:\s*(\S+)", current.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def resolve_slug(repo: Path, slug) -> str:
    slug = slug or current_slug(repo)
    if not slug or not (repo / "projects" / slug / "wiki").is_dir():
        raise ToolError(f"プロジェクトが見つからない: {slug!r}")
    return slug


def project_table(repo: Path) -> list:
    """projects/current.md の「プロジェクト一覧」表を [(slug, prefix, 説明)] で返す。"""
    current = repo / "projects" / "current.md"
    rows = []
    if not current.exists():
        return rows
    for line in current.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and line.lstrip().startswith("|") and re.fullmatch(r"[A-Z0-9]+", cells[1]):
            rows.append((cells[0], cells[1], cells[2] if len(cells) > 2 else ""))
    return rows


def project_prefix(repo: Path, slug: str, project: Project) -> str:
    """接頭辞は projects/current.md の「プロジェクト一覧」表を正とし、無ければ既存レコードから推定する。"""
    for s, prefix, _ in project_table(repo):
        if s == slug:
            return prefix
    if project.records:
        return project.prefix
    raise ToolError(f"接頭辞が決まらない: projects/current.md の一覧に {slug!r} の行が無い")


def open_project(repo: Path, slug=None):
    """(slug, Project, prefix) を返す。"""
    slug = resolve_slug(repo, slug)
    project = Project(repo / "projects" / slug)
    return slug, project, project_prefix(repo, slug, project)


def today() -> str:
    return datetime.date.today().isoformat()


def check_date(value: str) -> str:
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        raise ToolError(f"日付は YYYY-MM-DD で書く: {value!r}")
    return value


# ---- 確信度・ステータスの検査（書く前に止める） ----

def is_fictional_text(text: str) -> bool:
    return "〈架空〉" in text or any(m in text for m in FICTIONAL_MARKERS)


def check_confidence(conf, status: str, reason: str, *, prev_conf=None, fictional=False) -> int:
    """CLAUDE.md「確信度とステータス」の機械判定できる部分を検査し、確信度(int)を返す。

    - 範囲（1-10）・ステータス語彙・status×確信度の許容域（ontology.yaml status-bounds）
    - 根拠の証拠種別タグ: 変更行（prev_conf あり）と、確信度3以上の初期値には必須
    - 架空/シミュレーション由来（fictional=True か根拠に 〈架空〉 等）は上限 fictional-cap
    - 引き上げ（初期値を含む）は、この行の根拠タグの最強段が証拠の階梯の要求段（evidence-floor）以上
    引き下げ・据え置きには階梯の要求をかけない（根拠不足で下げるのは常に許す）。"""
    try:
        conf = int(conf)
    except (TypeError, ValueError):
        raise ToolError(f"確信度は整数で書く: {conf!r}")
    if not CONFIDENCE_MIN <= conf <= CONFIDENCE_MAX:
        raise ToolError(f"確信度 {conf} は {CONFIDENCE_MIN}-{CONFIDENCE_MAX} の範囲外")
    if status not in STATUSES:
        raise ToolError(f"ステータス '{status}' は規約外（{' / '.join(sorted(STATUSES))}）")
    b = STATUS_BOUNDS.get(status, {})
    if ("min" in b and conf < b["min"]) or ("max" in b and conf > b["max"]):
        rng = f"{b.get('min', CONFIDENCE_MIN)}-{b.get('max', CONFIDENCE_MAX)}"
        raise ToolError(f"ステータス {status} と確信度 {conf} が矛盾する（{status} は確信度 {rng}）")
    tags = [t for t in EVIDENCE_TAGS if t in reason]
    if not tags and (prev_conf is not None or conf >= 3):
        raise ToolError("根拠に証拠種別タグが無い（" + "".join(EVIDENCE_TAGS) + " のいずれかを先頭に付ける）")
    if (fictional or is_fictional_text(reason)) and conf > FICTIONAL_CAP:
        raise ToolError(f"架空/シミュレーション由来の確信度は上限 {FICTIONAL_CAP}（9-10 は実観測に限る）")
    if prev_conf is None or conf > prev_conf:
        floor = _floor_for(conf)
        ranks = [EVIDENCE_RANK[name] for name in EVIDENCE_LADDER if f"〈{name}〉" in reason]
        if floor and (not ranks or max(ranks) < EVIDENCE_RANK[floor]):
            have = f"〈{EVIDENCE_LADDER[max(ranks)]}〉" if ranks else "階梯タグなし"
            raise ToolError(f"確信度 {conf} への引き上げには〈{floor}〉以上の証拠が要る（この根拠は {have}）。"
                            "〈発言〉だけで上げない（interest ≠ intent）")
    return conf


# ---- frontmatter ----

FM_RE = re.compile(r"^---\n(.*?)\n---\n", re.DOTALL)


def set_fm(text: str, key: str, value: str) -> str:
    """frontmatter の `key:` 行の値を差し替える（行末コメントは落とす）。無ければ末尾に足す。"""
    m = FM_RE.match(text)
    if not m:
        raise ToolError("frontmatter が無い")
    lines = m.group(1).split("\n")
    new_line = f"{key}: {value}".rstrip()
    for i, line in enumerate(lines):
        if re.match(rf"^{re.escape(key)}\s*:", line):
            lines[i] = new_line
            break
    else:
        lines.append(new_line)
    return f"---\n{chr(10).join(lines)}\n---\n" + text[m.end():]


def id_array(ids) -> str:
    return "[" + ", ".join(ids) + "]" if ids else ""


# ---- 本文の表 ----

def append_table_row(text: str, heading: str, row: str, placeholder=None) -> str:
    """見出し `heading`（行全体が一致）の節にある最初の表の末尾へ row を足す。

    placeholder（正規表現）に一致する雛形行（例 `| [[H-NNN]] | — | … |`）があれば取り除く。"""
    lines = text.split("\n")
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip() == heading)
    except StopIteration:
        raise ToolError(f"見出し「{heading}」が見つからない")
    level = len(heading) - len(heading.lstrip("#"))
    end = len(lines)
    for i in range(start + 1, len(lines)):
        m = re.match(r"^(#+)\s", lines[i])
        if m and len(m.group(1)) <= level:
            end = i
            break
    table = [i for i in range(start + 1, end) if lines[i].lstrip().startswith("|")]
    if len(table) < 2:
        raise ToolError(f"「{heading}」の節に表（見出し行と区切り行）が無い")
    # 最初の連続した表だけを対象にする
    first = [table[0]]
    for i in table[1:]:
        if i != first[-1] + 1:
            break
        first.append(i)
    if placeholder:
        for i in reversed(first[2:]):
            if re.search(placeholder, lines[i]):
                del lines[i]
                first.remove(i)
    lines.insert(first[-1] + 1, row)
    return "\n".join(lines)


def table_cell(value: str) -> str:
    """表のセルに入れる文字列（| と改行を潰す）。"""
    return " ".join(str(value).replace("|", "／").split())


# ---- log.md ----

def log_line(date: str, log_type: str, rid: str, summary: str, effect: str) -> str:
    if log_type not in LOG_TYPES:
        raise ToolError(f"log の type '{log_type}' は規約外（{' / '.join(LOG_TYPES)}）")
    for label, v in (("要約", summary), ("影響", effect)):
        if not v.strip() or "\n" in v:
            raise ToolError(f"log の{label}は1行の空でない文字列にする")
    return f"## [{check_date(date)}] {log_type} | {rid} {summary.strip()} → {effect.strip()}"


def log_id_numbers(log_text: str, prefix: str, kind: str) -> set:
    """log に現れた kind（H/ACT/DEC）の番号の集合。接頭辞つき（SELF-H-011）と短い形（H-011）の両方を拾う。

    `\\b` は使わない（Python の Unicode 正規表現では日本語も \\w なので「SELF-H-011を取り下げ」に
    境界が無く取りこぼす）。前は英数字とハイフン以外、後ろは数字以外であることだけを見る。
    log はプロジェクトごとなので、短い形もこのプロジェクトの ID とみなす。"""
    pat = re.compile(rf"(?<![A-Za-z0-9-])(?:{re.escape(prefix)}-)?{kind}-(\d+)(?!\d)")
    return {int(n) for n in pat.findall(log_text)}


def append_log_text(log_text: str, line: str) -> str:
    """log.md の本文に1行追記した結果を返す（過去行は触らない）。日付が変わるときは空行で区切る。"""
    text = log_text if log_text.endswith("\n") or not log_text else log_text + "\n"
    last = next((ln for ln in reversed(text.splitlines()) if ln.strip()), "")
    lm, nm = re.match(r"## \[(\d{4}-\d{2}-\d{2})\]", last), re.match(r"## \[(\d{4}-\d{2}-\d{2})\]", line)
    if lm and nm and lm.group(1) != nm.group(1) and not text.endswith("\n\n"):
        text += "\n"
    return text + line + "\n"


# ---- 一括書き込み ----

class Changes:
    """書き込み予定のファイル内容を貯め、最後に commit() で一度に書く。"""

    def __init__(self):
        self.files = {}

    def read(self, path: Path) -> str:
        if path in self.files:
            return self.files[path]
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def write(self, path: Path, text: str):
        self.files[path] = text

    def commit(self, dry_run=False) -> list:
        changed = []
        for path, text in self.files.items():
            old = path.read_text(encoding="utf-8") if path.exists() else None
            if old == text:
                continue
            changed.append(path)
            if not dry_run:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
        return changed


def refresh_index(project_root: Path) -> bool:
    """index.md の生成ブロックを再生成する（マーカーが無いプロジェクトでは何もしない）。"""
    from gen_views import INDEX_BLOCK_RE, write_index
    index = project_root / "wiki" / "index.md"
    if not index.exists() or not INDEX_BLOCK_RE.search(index.read_text(encoding="utf-8")):
        return False
    return write_index(Project(project_root))


def run(main_fn) -> int:
    """CLI の共通ラッパ: ToolError は「エラー: …」を出して exit 2。"""
    try:
        return main_fn() or 0
    except ToolError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 2
