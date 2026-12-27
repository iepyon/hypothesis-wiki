#!/usr/bin/env python3
"""/text-research の台帳（CSV）を作る・検査する・数える。

台帳は projects/<slug>/wiki/studies/<ACT-ID>/ に置く。

    texts.csv    読む文章の一覧。1行1件。選ぶ順番・選び方・取得の根拠・除外の理由を持つ
    scenes.csv   場面の記録。1行1場面。引用・解釈・推測を別の列に分ける
    themes.csv   束ねた結果。1行1テーマ。根拠・反証例・判定を持つ
    second.csv   二度読みの印（任意の一部だけでよい）。場面ID と 印 だけ
    texts/<文章ID>.txt   本文の控え。引用の照合に使う。git には入れない（.gitignore）

使い方:
    python3 tools/text_ledger.py peek                       # 読む前に、件数・最後の日付・架空かどうかだけを見る
    python3 tools/text_ledger.py init  <ACT-ID>             # 雛形から台帳一式を作る
    python3 tools/text_ledger.py order <ACT-ID> --seed 7    # 選ぶ順番をくじ引きで決める（決めた順番は変えない）
    python3 tools/text_ledger.py check <ACT-ID> [--strict]  # 引用の照合と、次へ進む条件の検査
    python3 tools/text_ledger.py count <ACT-ID> --by 印 [--group 区分]
    python3 tools/text_ledger.py agree <ACT-ID>             # 二度読みの一致

check は「誤り」（台帳が決まりに反する。exit 1）と「残り」（まだ済んでいない工程）を分けて出す。
--strict を付けると「残り」があっても exit 1 にする。解釈の良し悪しは判定しない。それは LLM と人間の仕事。
"""
import argparse
import csv
import random
import re
import shutil
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hwlint import parse_history  # noqa: E402
from ontology import EVIDENCE_FLOOR, EVIDENCE_LADDER, EVIDENCE_RANK, H_TYPES  # noqa: E402
from wikiops import ToolError, open_project, run  # noqa: E402

COLUMNS = {
    "texts": ["文章ID", "素材", "題名", "URL", "書き手", "所属", "日付", "区分", "取得の根拠", "順番", "選び方", "状態", "除外の理由"],
    "scenes": ["場面ID", "文章ID", "対象者", "場面", "主体", "行動（引用）", "もう一方の主体", "もう一方の行動（引用）",
               "理由（引用）", "困りごと（引用）", "解釈", "理由（推測）", "暗黙の前提（推測）", "推測が外れる条件", "印", "証拠種別",
               "人の判定", "直したい点"],
    "themes": ["テーマID", "仮説タイプ", "種別", "テーマ", "根拠", "反証例", "別の説明", "三角測量", "判定", "仮説ID"],
}
QUOTES = [c for c in COLUMNS["scenes"] if c.endswith("（引用）")]
GUESSES = [c for c in COLUMNS["scenes"] if c.endswith("（推測）")]
PRIMARY = "一次情報"      # 仮説を検証するために、本人から直接得た記録（インタビュー・デモ・アンケート・利用記録など）
SOURCES = (PRIMARY, "二次情報")  # 二次情報 = 公開の記事・報告書・レビューなど
SECONDARY = "二次"
ASKER = re.compile(r"^\W*(?:聞き手|インタビュアー|質問者)\W*[:：].*$", re.M)  # 聞き手の発言は証拠にしない
DATE = re.compile(r"(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})")
FICTIONAL = re.compile("架空|シミュレーション")
SAMPLING = ("固定", "追加")
STATES = ("未読", "読了", "除外")
KINDS = ("観測", "推測", "提言")  # 観測 = 引用に直接書かれている。推測 = 書かれていないことをこちらで推した
VERDICTS = ("残す", "保留", "外す")
HUMAN = ("妥当", "直す", "外す")
MIN_TEXTS = 3            # テーマを「残す」にする文章の数。支持・反証と言うのに要る人数も同じ
COUNTED_FROM = "自認"    # 一次情報では、この段より弱い証拠を人数に数えない
NO_COUNTER = "探したが無し"
TEXT_MAX = 4             # 二次情報だけを根拠にした確信度の上限（〈二次〉と同じ扱い）
GUESS_MAX = 2            # 推測と提言（どちらも未検証）の上限
NOT_INDEPENDENT = "独立した点検ではない"  # 自分で点検したとき review.md に書く。check が残りとして出す
LEANING_MAX = 5          # 判断保留でも、支持のほうが多く、MIN_TEXTS 人が LEANING_FLOOR 以上のときの上限
LEANING_FLOOR = "実コスト"
PRIMARY_MAX = 8          # 一次情報の上限。9 以上は、反証を試みる検証か実際の観測で決める


def split_list(value: str) -> list:
    return [x for x in re.split(r"[\s,、]+", value or "") if x]


def normalize(text: str) -> str:
    """照合用に、意味を変えない違い（空白・全角半角・Markdown の記号とリンク先）だけをならす。"""
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"!?\[([^\]]*)\](?:\([^)]*\)|\[[^\]]*\])", r"\1", text)
    text = text.translate(str.maketrans("“”‘’", "\"\"''"))
    return re.sub(r"[\s*_`]+", "", text)


class Study:
    def __init__(self, project, act: str):
        self.project = project
        if "-ACT-" not in act or act not in self.project.records:
            raise ToolError(f"活動 {act} のレコードが無い（先に new_record.py ACT で作る）")
        self.act = act
        self.dir = self.project.wiki / "studies" / act

    def path(self, name: str) -> Path:
        return self.dir / f"{name}.csv"

    def read(self, name: str) -> list:
        path = self.path(name)
        if not path.exists():
            raise ToolError(f"{path} が無い（text_ledger.py init {self.act} で作る）")
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            missing = [c for c in COLUMNS[name] if c not in (reader.fieldnames or [])]
            if missing:
                raise ToolError(f"{path.name} に列が無い: {'・'.join(missing)}")
            rows = []
            for n, row in enumerate(reader, 2):
                if None in row or None in row.values():
                    raise ToolError(f"{path.name} の {n} 行目の列の数が見出しと合わない（カンマを含む値は引用符で囲む）")
                rows.append({k: v.strip() for k, v in row.items()})
        return [r for r in rows if any(r.values())]

    def write(self, name: str, rows: list) -> None:
        fields = list(rows[0]) if rows else COLUMNS[name]
        with self.path(name).open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)


def cmd_peek(sources: Path) -> int:
    """テストカードを書く前に見てよいことだけを出す。中身は出さない（読んでから線を引くのを防ぐ）。"""
    files = sorted(p for p in sources.rglob("*.md") if p.name != "README.md")
    dates, fictional = [], 0
    for p in files:
        text = p.read_text(encoding="utf-8")
        dates += ["-".join((y, m.zfill(2), d.zfill(2))) for y, m, d in DATE.findall(text)]
        fictional += bool(FICTIONAL.search(text))
    for p in files:
        print(p.relative_to(sources))
    print(f"{len(files)} 件。出てくる最後の日付 {max(dates, default='なし')}。架空・シミュレーションと書かれたもの {fictional} 件")
    return 0


def cmd_init(study: Study, repo: Path) -> int:
    if study.dir.exists():
        raise ToolError(f"{study.dir} は既にある（上書きしない）")
    (study.dir / "texts").mkdir(parents=True)
    for name, cols in COLUMNS.items():
        study.path(name).write_text(",".join(cols) + "\n", encoding="utf-8")
    for part in ("plan", "report"):
        # Obsidian の wikilink が一意に解決するよう、ファイル名に活動IDを付ける
        shutil.copy(repo / "templates" / "text-research" / f"{part}.md", study.dir / f"{study.act}-{part}.md")
    print(study.dir)
    return 0


def cmd_order(study: Study, seed: int) -> int:
    rows = study.read("texts")
    if not rows:
        raise ToolError("texts.csv に候補が無い")
    done = [r for r in rows if r["順番"]]
    new = [r for r in rows if not r["順番"]]
    if not new:
        print("すべての候補に順番がある。変更なし")
        return 0
    # くじ引きは候補の並び順に左右されないよう、ID 順にそろえてから行う
    new.sort(key=lambda r: r["文章ID"])
    random.Random(seed).shuffle(new)
    start = max((int(r["順番"]) for r in done), default=0)
    for i, row in enumerate(new, start + 1):
        row["順番"] = str(i)
        row["選び方"] = row["選び方"] or ("追加" if done else "固定")
        row["状態"] = row["状態"] or "未読"
    study.write("texts", sorted(rows, key=lambda r: int(r["順番"])))
    print(f"{len(new)} 件に順番を付けた（seed={seed}、{'追加' if done else '固定'}）。seed は計画に書き残す")
    return 0


def body_path(study: Study, text: dict) -> Path:
    """本文の置き場。URL が sources/ で始まれば、そこにある生データをそのまま読む（控えを作らない）。"""
    if text["URL"].startswith("sources/"):
        return study.project.wiki.parent / text["URL"]
    return study.dir / "texts" / f"{text['文章ID']}.txt"


def duplicates(rows: list, key: str) -> list:
    return [k for k, n in Counter(r[key] for r in rows).items() if n > 1 or not k]


def check_texts(texts: list) -> tuple:
    errors, todo = [], []
    for k in duplicates(texts, "文章ID"):
        errors.append(f"texts.csv: 文章ID が空か重複: {k!r}")
    for t in texts:
        tid = t["文章ID"]
        if t["状態"] not in STATES:
            errors.append(f"{tid}: 状態 '{t['状態']}' は {' / '.join(STATES)} のどれか")
        if t["素材"] not in SOURCES:
            errors.append(f"{tid}: 素材 '{t['素材']}' は {' / '.join(SOURCES)} のどれか")
        if t["状態"] == "読了" and t["素材"] == PRIMARY and not t["書き手"]:
            errors.append(f"{tid}: 書き手が空（一次情報は対象者を仮名で書く。人数を数えるのに使う）")
        if t["選び方"] not in SAMPLING:
            errors.append(f"{tid}: 選び方 '{t['選び方']}' は {' / '.join(SAMPLING)} のどれか")
        if t["状態"] == "除外" and not t["除外の理由"]:
            errors.append(f"{tid}: 除外の理由が無い")
        if t["状態"] == "読了" and not t["取得の根拠"]:
            errors.append(f"{tid}: 取得の根拠が無い（サイトの決まり・ライセンス・本人の同意のどれによるか）")
        if not t["順番"].isdigit():
            errors.append(f"{tid}: 順番が無い（text_ledger.py order で決める）")
    fixed = [t for t in texts if t["選び方"] == "固定" and t["順番"].isdigit()]
    last = max((int(t["順番"]) for t in fixed if t["状態"] == "読了"), default=0)
    skipped = [t["文章ID"] for t in fixed if t["状態"] == "未読" and int(t["順番"]) < last]
    if skipped:
        errors.append(f"固定した順番を飛ばしている: {' '.join(skipped)}（読むか、理由を書いて除外する）")
    if not any(t["状態"] == "読了" for t in texts):
        todo.append("読み終えた文章がまだ無い")
    return errors, todo


def check_scenes(study: Study, texts: list, scenes: list) -> tuple:
    errors, todo = [], []
    for k in duplicates(scenes, "場面ID"):
        errors.append(f"scenes.csv: 場面ID が空か重複: {k!r}")
    by_text = {t["文章ID"]: t for t in texts}
    state = {k: t["状態"] for k, t in by_text.items()}
    bodies, unverified, verified = {}, 0, 0
    for s in scenes:
        sid, tid = s["場面ID"], s["文章ID"]
        if state.get(tid) != "読了":
            errors.append(f"{sid}: 文章 {tid!r} が texts.csv で「読了」になっていない")
        for need in ("場面", "主体", "解釈"):
            if not s[need]:
                errors.append(f"{sid}: {need} が空")
        if not s["印"]:
            errors.append(f"{sid}: 印 が空（当てはまる印が無ければ「なし」と書く）")
        if not any(s[c] for c in QUOTES):
            errors.append(f"{sid}: 引用が一つも無い")
        if bool(s["もう一方の主体"]) != bool(s["もう一方の行動（引用）"]):
            errors.append(f"{sid}: もう一方の主体と行動は、両方書くか両方空ける")
        if any(s[c] for c in GUESSES) and not s["推測が外れる条件"]:
            errors.append(f"{sid}: 推測が外れる条件が無い")
        if s["人の判定"] and s["人の判定"] not in HUMAN:
            errors.append(f"{sid}: 人の判定 '{s['人の判定']}' は {' / '.join(HUMAN)} のどれか")
        if tid not in by_text:
            continue
        primary = by_text[tid]["素材"] == PRIMARY
        allowed = EVIDENCE_LADDER if primary else [SECONDARY]
        if s["証拠種別"] not in allowed:
            errors.append(f"{sid}: 証拠種別 '{s['証拠種別']}' は {' / '.join(allowed)} のどれか（素材は「{by_text[tid]['素材']}」）")
        if tid not in bodies:
            p = body_path(study, by_text[tid])
            raw = p.read_text(encoding="utf-8") if p.is_file() else None
            bodies[tid] = None if raw is None else normalize(ASKER.sub("", raw) if primary else raw)
        for col in QUOTES:
            if not s[col]:
                continue
            if bodies[tid] is None:
                unverified += 1
            elif normalize(s[col]) in bodies[tid]:
                verified += 1
            else:
                errors.append(f"{sid}: {col} が{'対象者の言葉' if primary else '本文'}に無い: {s[col][:50]}")
    print(f"引用 {verified} か所が本文と一致")
    if unverified:
        todo.append(f"本文の控えが無く、引用 {unverified} か所を照合できていない")
    silent = [t for t, st in state.items() if st == "読了" and t not in {s["文章ID"] for s in scenes}]
    if silent:
        todo.append(f"場面が1つも無い読了の文章: {' '.join(silent)}（場面が無ければ理由を書いて除外する）")
    judged = sum(1 for s in scenes if s["人の判定"])
    if judged < min(10, len(scenes)) or not scenes:
        todo.append(f"人の判定が {judged} 件（目安は{min(10, len(scenes)) or 10}件。済むまで報告書に「人の確認はまだ」と書く）")
    fix = [s["場面ID"] for s in scenes if s["人の判定"] in ("直す", "外す")]
    if fix:
        todo.append(f"人が「直す・外す」とした場面が残っている: {' '.join(fix)}（直したら判定を空に戻して見てもらう）")
    return errors, todo


def people(rows: list, by_text: dict, unit: str, primary_only=False) -> dict:
    """場面の持ち主ごとに、証拠の階梯での最も強い段を返す（二次情報は 0）。

    持ち主は、場面の「対象者」（空なら文章の「書き手」）。同じ人は何度出ても1人。unit が「所属」なら所属で数える。
    一次情報の〈発言〉は数えない（interest ≠ intent）。"""
    best = {}
    for s in rows:
        t = by_text.get(s["文章ID"])
        if t is None or (primary_only and t["素材"] != PRIMARY):
            continue
        rank = EVIDENCE_RANK.get(s["証拠種別"], 0) if t["素材"] == PRIMARY else 0
        if t["素材"] == PRIMARY and rank < EVIDENCE_RANK[COUNTED_FROM]:
            continue
        name = (t["所属"] if unit == "所属" else "") or s["対象者"] or t["書き手"] or t["文章ID"]
        best[name] = max(best.get(name, 0), rank)
    return best


class Weight:
    """観測テーマ1件の重み。支持と反証例の人数、判定の目安、提案してよい確信度の上限。"""

    def __init__(self, theme: dict, by_scene: dict, by_text: dict):
        self.unit = "所属" if theme["仮説タイプ"] == "市場スケール仮説" else "人"
        pick = lambda col: [by_scene[r] for r in split_list(theme[col]) if r in by_scene]
        rows, against = pick("根拠"), pick("反証例")
        # 一次情報が1件でもあれば一次情報の人だけで判定し、記事の書き手を足さない
        mixed = any(by_text.get(s["文章ID"], {}).get("素材") == PRIMARY for s in rows + against)
        yes, no = people(rows, by_text, self.unit, mixed), people(against, by_text, self.unit, mixed)
        self.articles = len({s["文章ID"] for s in rows + against if s["証拠種別"] == SECONDARY}) if mixed else 0
        self.both = sorted(set(yes) & set(no))  # 両方の面を語った人は、どちらにも数えない
        self.yes, self.no = len(set(yes) - set(no)), len(set(no) - set(yes))
        # 判定の目安: 3人以上かつ相手の2倍以上。どちらでもなければ判断保留
        if self.yes >= MIN_TEXTS and self.yes >= 2 * self.no:
            self.verdict = "支持"
        elif self.no >= MIN_TEXTS and self.no >= 2 * self.yes:
            self.verdict = "反証"
        else:
            self.verdict = "判断保留"
        first = people(rows, by_text, self.unit, primary_only=True)
        self.limit, self.why = self.ceiling([r for who, r in first.items() if who not in no])

    def advice(self) -> str:
        """判定ごとの、値の決め方の目安。決めるのは人とLLM。"""
        if self.verdict == "支持":
            step = 2 if self.no else 0 if self.yes >= 5 and self.limit < PRIMARY_MAX else 1
            return f"上げるなら {self.limit - step} が目安"
        if self.verdict == "反証":
            return "3 へ下げる（今が 3 以下なら 2）のが目安"
        return "据え置くのが目安" + (f"（対話で承認を得れば {self.limit} まで）" if self.limit > TEXT_MAX else "")

    def ceiling(self, ranks: list) -> tuple:
        """二次情報だけなら TEXT_MAX。一次情報は、MIN_TEXTS 人が証拠の階梯の要求段（ontology の evidence-floor）
        以上なら、その帯の上まで。支持と言えない間は TEXT_MAX（強い証拠が寄っていれば LEANING_MAX）まで。"""
        if self.verdict != "支持":
            strong = sum(rank >= EVIDENCE_RANK[LEANING_FLOOR] for rank in ranks)
            if self.yes > self.no and strong >= MIN_TEXTS:
                return LEANING_MAX, f"判定の目安は{self.verdict}だが、{strong} {self.unit}が〈{LEANING_FLOOR}〉以上"
            return TEXT_MAX, f"判定の目安が{self.verdict}"
        top = PRIMARY_MAX
        for min_conf, floor in EVIDENCE_FLOOR:  # 強い順
            n = sum(rank >= EVIDENCE_RANK[floor] for rank in ranks)
            if n >= MIN_TEXTS:
                return top, f"{n} {self.unit}が〈{floor}〉以上"
            top = min_conf - 1
        return TEXT_MAX, f"一次情報の支持は {len(ranks)} {self.unit}" if ranks else "二次情報だけ"

    def __str__(self) -> str:
        both = f"・両方 {len(self.both)}（{'・'.join(self.both)}）" if self.both else ""
        articles = f"。二次情報 {self.articles} 件は人数に入れていない" if self.articles else ""
        return f"支持 {self.yes}・反証例 {self.no}{both}（{self.unit}{articles}）→ 目安は{self.verdict}"


def theme_limit(theme: dict, by_scene: dict, by_text: dict) -> tuple:
    """テーマ1件を根拠に提案してよい確信度の上限と、その理由。保留・外すのテーマでは上げられない。"""
    if theme["判定"] != "残す":
        return 0, f"テーマが「{theme['判定']}」"
    if theme["種別"] == "提言":
        return GUESS_MAX, "提言の効果は未検証"
    if theme["種別"] == "推測":
        return GUESS_MAX, "書かれていない推測"
    w = Weight(theme, by_scene, by_text)
    return w.limit, w.why


def linked_limits(texts: list, scenes: list, themes: list) -> dict:
    """{仮説ID: (上限, テーマID, 理由)}。複数のテーマが支える仮説は、いちばん強いテーマで見る。"""
    by_scene, by_text = {s["場面ID"]: s for s in scenes}, {t["文章ID"]: t for t in texts}
    out = {}
    for t in themes:
        if t["仮説ID"]:
            limit, why = theme_limit(t, by_scene, by_text)
            out[t["仮説ID"]] = max(out.get(t["仮説ID"], (-1,)), (limit, t["テーマID"], why))
    return out


def initial_limit(limit: int) -> int:
    """この調査を読んで作った仮説の、初めの確信度の上限。保留のテーマからでも、思いつき（1-2）としては残せる。"""
    return min(TEXT_MAX, max(limit, GUESS_MAX))


def require_initial_limit(project, act: str, conf: int) -> None:
    """台帳のある活動から起票する仮説の、初めの確信度を検査する（new_record.py が呼ぶ）。"""
    if (project.wiki / "studies" / act).is_dir() and conf > TEXT_MAX:
        raise ToolError(f"{act} で読んだ後に作る仮説の初めの確信度は {TEXT_MAX} まで（同じ材料では検証したことにならない）")


def require_within_limit(project, act: str, hid: str, conf: int) -> None:
    """台帳のある活動を根拠にした引き上げを、書く前に検査する（apply_update.py が呼ぶ）。"""
    if not (project.wiki / "studies" / act).is_dir():
        return
    study = Study(project, act)
    limits = linked_limits(*(study.read(n) for n in ("texts", "scenes", "themes")))
    if hid not in limits:
        raise ToolError(f"{hid} が {act} の themes.csv の「仮説ID」に無い（根拠にするテーマに書いてから上げる）")
    limit, tid, why = limits[hid]
    if conf > limit:
        raise ToolError(f"{hid}: 確信度 {conf} には上げられない（{tid} で上げてよいのは {limit} まで。{why}）")


def independent(refs: list, by_scene: dict, by_text: dict) -> int:
    """場面の、独立した例の数。文章の数と人の数の少ないほう（同じ人の2回の話も、1人の記者の3店の話も、3件とは言えない）。"""
    rows = [by_scene[r] for r in refs if r in by_scene]
    texts = {s["文章ID"] for s in rows}
    who = {s["対象者"] or by_text.get(s["文章ID"], {}).get("書き手") or s["文章ID"] for s in rows}
    return min(len(texts), len(who))


def theme_line(theme: dict, by_scene: dict, by_text: dict, tested: bool) -> str:
    """観測テーマ1件の、人数・判定の目安・確信度の上限を1行にする。tested = 前からある仮説を検証したテーマ。"""
    w, (limit, why) = Weight(theme, by_scene, by_text), theme_limit(theme, by_scene, by_text)
    name = f"{theme['テーマID']} {theme['仮説ID']}".strip()
    if not tested:
        return f"{name}: {w}。起票するなら初めの確信度は {initial_limit(limit)} まで（{why}）"
    if theme["判定"] != "残す":
        then = w.advice() if w.verdict == "反証" else "据え置く・下げるのはよい"
        return f"{name}: {w}。{why}なので確信度は上げられない（{then}）"
    return f"{name}: {w}。{w.advice()}。確信度の上限 {limit}（{why}）"


def born_here(study: Study, hid: str) -> bool:
    """この調査を読んで起票した仮説か（初めの履歴行がこの活動を指す）。"""
    if hid not in study.project.records:
        return False
    rows = parse_history(study.project.records[hid][2])
    return bool(rows) and f"[[{study.act}]]" in rows[0]["activity"]


def check_themes(study: Study, texts: list, scenes: list, themes: list) -> tuple:
    errors, todo = [], []
    by_text = {t["文章ID"]: t for t in texts}
    for k in duplicates(themes, "テーマID"):
        errors.append(f"themes.csv: テーマID が空か重複: {k!r}")
    by_scene = {s["場面ID"]: s for s in scenes}
    by_theme = {t["テーマID"]: t for t in themes}
    for t in themes:
        tid, refs = t["テーマID"], split_list(t["根拠"])
        if t["種別"] not in KINDS:
            errors.append(f"{tid}: 種別 '{t['種別']}' は {' / '.join(KINDS)} のどれか")
        if t["仮説タイプ"] not in H_TYPES:
            errors.append(f"{tid}: 仮説タイプ '{t['仮説タイプ']}' は {' / '.join(sorted(H_TYPES))} のどれか")
        if t["判定"] not in VERDICTS:
            errors.append(f"{tid}: 判定 '{t['判定']}' は {' / '.join(VERDICTS)} のどれか")
        if t["種別"] == "提言":
            # 提言の根拠はテーマ。保留・外すにしたテーマの上に提言を立てない
            for r in refs:
                if r not in by_theme or by_theme[r]["種別"] == "提言":
                    errors.append(f"{tid}: 提言の根拠 {r} は、提言以外のテーマIDで書く")
                elif by_theme[r]["判定"] != "残す" and t["判定"] == "残す":
                    errors.append(f"{tid}: 根拠のテーマ {r} が「{by_theme[r]['判定']}」なのに提言を残している")
            if not refs:
                errors.append(f"{tid}: 提言の根拠が無い")
        else:
            for r in refs:
                if r not in by_scene:
                    errors.append(f"{tid}: 根拠 {r} が scenes.csv に無い")
            # 反証された仮説のテーマは、反証例の側で3件そろえばよい
            n = max(independent(side, by_scene, by_text) for side in (refs, split_list(t["反証例"])))
            if t["判定"] == "残す" and n < MIN_TEXTS:
                errors.append(f"{tid}: 別々の人が書いた・話した文章が {n} 件（{MIN_TEXTS} 件に足りないので「保留」にする）")
            if not t["反証例"]:
                errors.append(f"{tid}: 反証例が空（探して無ければ「{NO_COUNTER}」と書く）")
            elif t["反証例"] != NO_COUNTER:
                for r in split_list(t["反証例"]):
                    if r not in by_scene:
                        errors.append(f"{tid}: 反証例 {r} が scenes.csv に無い（場面ID だけを書く。説明は「別の説明」へ）")
            for r in sorted(set(refs) & set(split_list(t["反証例"]))):
                errors.append(f"{tid}: {r} が根拠と反証例の両方にある")
            if t["種別"] == "観測" and t["判定"] != "外す":
                print(theme_line(t, by_scene, by_text, bool(t["仮説ID"]) and not born_here(study, t["仮説ID"])))
            if t["仮説タイプ"] == "市場スケール仮説":
                blank = sorted({by_scene[r]["文章ID"] for r in refs + split_list(t["反証例"])
                                if r in by_scene and not by_text.get(by_scene[r]["文章ID"], {}).get("所属")})
                if blank:
                    errors.append(f"{tid}: 所属が空: {' '.join(blank)}（市場は所属で数える。分からなければ「不明」と書く）")
        if t["仮説ID"] and t["判定"] == "外す":
            errors.append(f"{tid}: 判定が「外す」なのに仮説 {t['仮説ID']} に結び付いている")
    for hid, (limit, tid, why) in linked_limits(texts, scenes, themes).items():
        errors += check_hypothesis(study, hid, limit, tid, why)
    if not themes:
        todo.append("テーマがまだ無い")
    return errors, todo


def check_hypothesis(study: Study, hid: str, limit: int, tid: str, why: str) -> list:
    if hid not in study.project.records:
        return [f"{tid}: 仮説 {hid} のレコードが無い"]
    errors = []
    previous = 0
    for row in parse_history(study.project.records[hid][2]):
        if not row["confidence"].isdigit():
            continue
        conf = int(row["confidence"])
        # 見るのは、この調査による引き上げ（初めの値を含む）だけ。下げる・据え置くのは常に許す
        mine = f"[[{study.act}]]" in row["activity"]
        if mine and not previous and conf > initial_limit(limit):
            errors.append(f"{hid}: この調査で起票した仮説の、初めの確信度が {conf}（{tid} からは {initial_limit(limit)} まで。{why}）")
        elif mine and previous and conf > max(previous, limit):
            errors.append(f"{hid}: この調査を根拠に確信度 {conf} へ上げている（{tid} で上げてよいのは {limit} まで。{why}）")
        previous = conf
    return errors


def cmd_check(study: Study, strict: bool) -> int:
    texts, scenes, themes = (study.read(n) for n in ("texts", "scenes", "themes"))
    errors, todo = [], []
    for e, r in (check_texts(texts), check_scenes(study, texts, scenes), check_themes(study, texts, scenes, themes)):
        errors += e
        todo += r
    if not study.path("second").exists():
        todo.append("二度読み（second.csv）がまだ")
    review = study.dir / f"{study.act}-review.md"
    if not review.exists():
        todo.append(f"別の目での点検（{review.name}）がまだ")
    elif NOT_INDEPENDENT in review.read_text(encoding="utf-8"):
        todo.append(f"別の目での点検がまだ（{review.name} は自己点検）")
    for e in errors:
        print(f"  [誤り] {e}")
    for r in todo:
        print(f"  [残り] {r}")
    print(f"文章 {sum(t['状態'] == '読了' for t in texts)} 件・場面 {len(scenes)}・テーマ {len(themes)}: "
          f"誤り {len(errors)}・残り {len(todo)}")
    return 1 if errors or (strict and todo) else 0


def cmd_count(study: Study, by: str, group) -> int:
    """印などの値ごとに、文章の数を数える。固定した順番で選んだ分と、選び足した分は混ぜない。"""
    texts = {t["文章ID"]: t for t in study.read("texts") if t["状態"] == "読了"}
    scenes = study.read("scenes")
    if by not in COLUMNS["scenes"]:
        raise ToolError(f"--by '{by}' は scenes.csv の列でない")
    if group and group not in COLUMNS["texts"]:
        raise ToolError(f"--group '{group}' は texts.csv の列でない")
    key = lambda t: (t["選び方"], t[group] if group else "全体")
    totals = Counter(key(t) for t in texts.values())
    hits = defaultdict(set)
    for s in scenes:
        if s["文章ID"] in texts:
            for value in split_list(s[by]) or ["（空）"]:
                hits[(*key(texts[s["文章ID"]]), value)].add(s["文章ID"])
    print(f"| 選び方 | {group or '範囲'} | {by} | 文章 | 読んだ数 |\n|---|---|---|---|---|")
    for (how, g, value), ids in sorted(hits.items(), key=lambda x: (x[0][:2], -len(x[1]), x[0][2])):
        print(f"| {how} | {g} | {value} | {len(ids)} | {totals[(how, g)]} |")
    print("\n件数は見つかった例の数。世の中の割合ではない。「固定」と「追加」は足し合わせない。")
    return 0


def cmd_agree(study: Study) -> int:
    path = study.path("second")
    if not path.exists():
        raise ToolError(f"{path} が無い（場面ID,印 の2列で作る）")
    with path.open(encoding="utf-8-sig", newline="") as f:
        second = {r["場面ID"].strip(): set(split_list(r["印"])) for r in csv.DictReader(f)}
    first = {s["場面ID"]: set(split_list(s["印"])) for s in study.read("scenes")}
    unknown = [k for k in second if k not in first]
    if unknown:
        raise ToolError(f"second.csv の場面ID が scenes.csv に無い: {' '.join(unknown)}")
    if not second:
        raise ToolError("second.csv に行が無い")
    same = [k for k in second if first[k] == second[k]]
    print(f"二度読み {len(second)} 場面のうち、印がすべて一致したのは {len(same)} 場面")
    for k in second:
        if k not in same:
            print(f"  {k}: 1回目 {'・'.join(sorted(first[k]))} / 2回目 {'・'.join(sorted(second[k]))}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="/text-research の台帳を作る・検査する・数える")
    ap.add_argument("command", choices=["peek", "init", "order", "check", "count", "agree"])
    ap.add_argument("act", nargs="?", help="調査の活動ID（例 SELF-ACT-006）。peek では要らない")
    ap.add_argument("--seed", type=int, help="order: くじ引きの種")
    ap.add_argument("--strict", action="store_true", help="check: 残りがあっても exit 1")
    ap.add_argument("--by", default="印", help="count: scenes.csv の列（既定 印）")
    ap.add_argument("--group", help="count: texts.csv の列（例 区分）")
    ap.add_argument("--project", help="対象プロジェクト slug（省略時は projects/current.md）")
    ap.add_argument("--repo", default=".", help="リポジトリルート")
    a = ap.parse_args()

    repo = Path(a.repo).resolve()
    _, project, _ = open_project(repo, a.project)
    if a.command == "peek":
        return cmd_peek(project.wiki.parent / "sources")
    if not a.act:
        raise ToolError(f"{a.command} には活動ID が要る")
    study = Study(project, a.act)
    if a.command == "init":
        return cmd_init(study, repo)
    if a.command == "order":
        if a.seed is None:
            raise ToolError("order には --seed が要る（後から同じ順番を再現するため）")
        return cmd_order(study, a.seed)
    if a.command == "check":
        return cmd_check(study, a.strict)
    if a.command == "count":
        return cmd_count(study, a.by, a.group)
    return cmd_agree(study)


if __name__ == "__main__":
    sys.exit(run(main))
