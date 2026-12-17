"""更新系ツール（new_project / new_record / apply_update / append_log / sync_relations / query / gen_views index）の検査。

実リポジトリの templates/ を一時リポジトリにコピーし、CLI をサブプロセスで実行して、
書き込み結果と hwlint が error 0 のままであることを確かめる。
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TOOLS = REPO / "tools"
sys.path.insert(0, str(TOOLS))
import hwlint  # noqa: E402

CURRENT = """# 現在のプロジェクト

```yaml
current-project: none
```

## プロジェクト一覧

| slug | 接頭辞 | 説明 |
|---|---|---|
"""


class ToolRepo:
    """一時リポジトリ。tool(...) で tools/*.py を実行する。"""

    def __init__(self, tmp: str):
        self.root = Path(tmp)
        shutil.copytree(REPO / "templates", self.root / "templates")
        shutil.copytree(REPO / "playbooks", self.root / "playbooks")   # stage.md の相対リンク先
        (self.root / "projects").mkdir()
        (self.root / "projects" / "current.md").write_text(CURRENT, encoding="utf-8")

    def tool(self, name, *args, check=True):
        r = subprocess.run([sys.executable, str(TOOLS / f"{name}.py"), *args, "--repo", str(self.root)],
                           capture_output=True, text=True)
        if check and r.returncode != 0:
            raise AssertionError(f"{name} {args} → {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def wiki(self, rel=""):
        return self.root / "projects" / "demo" / "wiki" / rel

    def read(self, rel):
        return self.wiki(rel).read_text(encoding="utf-8")

    def lint(self):
        return hwlint.lint_project(self.root / "projects" / "demo")

    def errors(self):
        return [p for p in self.lint() if p.level == "error"]


def demo_repo(tmp) -> ToolRepo:
    t = ToolRepo(tmp)
    t.tool("new_project", "demo", "DEMO", "テスト案件", "--date", "2026-07-01")
    return t


class NewProjectTest(unittest.TestCase):
    def test_creates_and_registers(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            current = (t.root / "projects" / "current.md").read_text(encoding="utf-8")
            self.assertIn("current-project: demo", current)
            self.assertIn("| demo | DEMO | テスト案件 |", current)
            self.assertIn("updated: 2026-07-01", t.read("stage.md"))
            self.assertNotIn("YYYY-MM-DD", t.read("stage.md"))
            self.assertEqual(t.errors(), [])

    def test_rejects_duplicate_prefix_and_bad_slug(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            self.assertEqual(t.tool("new_project", "other", "DEMO", "x", check=False).returncode, 2)
            self.assertEqual(t.tool("new_project", "Bad_Slug", "ZZ", "x", check=False).returncode, 2)
            self.assertEqual(t.tool("new_project", "demo", "ZZ", "x", check=False).returncode, 2)
            self.assertFalse((t.root / "projects" / "other").exists())


class NewRecordTest(unittest.TestCase):
    def test_h_act_dec_roundtrip_is_lint_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            out = t.tool("new_record", "H", "--title", "行動", "--type", "状況・行動仮説").stdout.split()
            self.assertEqual(out[0], "DEMO-H-001")
            t.tool("new_record", "H", "--title", "課題", "--type", "課題仮説", "--led-from", "DEMO-H-001",
                   "--confidence", "3", "--reason", "〈二次〉調査記事")
            t.tool("new_record", "ACT", "--title", "インタビュー", "--type", "interview",
                   "--hypotheses", "DEMO-H-001,DEMO-H-002", "--date", "2026-07-02")
            t.tool("new_record", "DEC", "--title", "継続", "--type", "persevere", "--based-on", "DEMO-ACT-001")
            h1, act, dec = t.read("hypotheses/DEMO-H-001.md"), t.read("activities/DEMO-ACT-001.md"), \
                t.read("decisions/DEMO-DEC-001.md")
            self.assertIn("leads-to: [DEMO-H-002]", h1)
            self.assertIn("- 因果先: [[DEMO-H-002]]", h1)
            self.assertIn("対象仮説: [[DEMO-H-001]] [[DEMO-H-002]]", act)
            self.assertIn("date: 2026-07-02", act)
            self.assertIn("根拠となった活動: [[DEMO-ACT-001]]", dec)
            self.assertIn("| [[DEMO-H-002]] 課題 | 3 | 未検証 | 8 |", dec)   # 確信度スナップショット
            self.assertNotIn("NNN]]", dec)
            self.assertFalse((t.wiki("hypotheses") / ".gitkeep").exists())
            log = t.read("log.md")
            self.assertIn("hypothesis | DEMO-H-002 課題 → 新規作成 確信度3/未検証", log)
            self.assertIn("interview | DEMO-ACT-001 インタビュー テストカード作成", log)
            self.assertIn("| [[DEMO-H-002]] | 課題 | 3 | 未検証 | CPF |", t.read("index.md"))
            self.assertIn("| [[DEMO-DEC-001]] | ", t.read("index.md"))
            self.assertEqual(t.errors(), [])

    def test_source_links_new_hypothesis_to_activity(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "H", "--title", "a", "--type", "課題仮説")
            t.tool("new_record", "ACT", "--title", "i", "--type", "interview", "--hypotheses", "DEMO-H-001")
            t.tool("new_record", "H", "--title", "創発", "--type", "課題仮説", "--source", "DEMO-ACT-001")
            self.assertIn("hypotheses: [DEMO-H-001, DEMO-H-002]", t.read("activities/DEMO-ACT-001.md"))
            self.assertIn("[[DEMO-ACT-001]] |", t.read("hypotheses/DEMO-H-002.md"))
            self.assertEqual(t.errors(), [])

    def test_rejects_bad_input_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            for args in (["H", "--title", "x", "--type", "謎仮説"],
                         ["H", "--title", "x", "--type", "課題仮説", "--confidence", "5", "--reason", "〈二次〉x"],
                         ["H", "--title", "x", "--type", "課題仮説", "--confidence", "3"],
                         ["ACT", "--title", "x", "--type", "interview", "--hypotheses", "DEMO-H-009"],
                         ["DEC", "--title", "x", "--type", "persevere"]):
                self.assertEqual(t.tool("new_record", *args, check=False).returncode, 2, args)
            self.assertEqual(list(t.wiki("hypotheses").glob("*.md")), [])

    def test_withdrawn_number_is_not_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "H", "--title", "a", "--type", "課題仮説")
            t.wiki("hypotheses/DEMO-H-001.md").unlink()
            t.tool("append_log", "hypothesis", "DEMO-H-001", "取り下げ（ユーザー判断）", "レコード削除")
            out = t.tool("new_record", "H", "--title", "b", "--type", "課題仮説").stdout.split()[0]
            self.assertEqual(out, "DEMO-H-002")


class ApplyUpdateTest(unittest.TestCase):
    def setup(self, tmp, fictional=False):
        t = demo_repo(tmp)
        t.tool("new_record", "H", "--title", "a", "--type", "課題仮説", "--date", "2026-07-01")
        t.tool("new_record", "H", "--title", "b", "--type", "課題仮説", "--date", "2026-07-01")
        t.tool("new_record", "ACT", "--title", "i", "--type", "interview", "--hypotheses", "DEMO-H-001,DEMO-H-002",
               "--date", "2026-07-02")
        if fictional:
            p = t.wiki("activities/DEMO-ACT-001.md")
            p.write_text(p.read_text(encoding="utf-8") + "\n> ⚠️ 架空データ（シミュレーション）。\n", encoding="utf-8")
        return t

    def test_writes_all_places_consistently(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = self.setup(tmp)
            t.tool("apply_update", "--source", "DEMO-ACT-001", "--summary", "5名に実施", "--outcome", "支持",
                   "--date", "2026-07-03",
                   "--update", "DEMO-H-001", "7", "検証済み", "〈実コスト〉5名中3名が週2時間",
                   "--update", "DEMO-H-002", "5", "検証中", "〈自認〉2名が自分の言葉で語った")
            h1 = t.read("hypotheses/DEMO-H-001.md")
            self.assertIn("confidence: 7", h1)
            self.assertIn("status: 検証済み", h1)
            self.assertIn("| 2026-07-03 | 7 | 検証済み | 〈実コスト〉5名中3名が週2時間 | [[DEMO-ACT-001]] |", h1)
            act = t.read("activities/DEMO-ACT-001.md")
            self.assertIn("outcome: 支持", act)
            self.assertIn("| [[DEMO-H-001]] | 1 | 7 | 検証済み |", act)
            self.assertNotIn("| — | — | — | — | — |", act)
            self.assertIn("interview | DEMO-ACT-001 5名に実施 → DEMO-H-001 確信度1→7/検証済み（未検証→検証済み）, "
                          "DEMO-H-002 確信度1→5/検証中（未検証→検証中）", t.read("log.md"))
            self.assertIn("| [[DEMO-H-001]] | a | 7 | 検証済み | CPF |", t.read("index.md"))
            self.assertEqual(t.errors(), [])
            self.assertFalse([p for p in t.lint() if p.check in ("log-sync", "evidence-tag", "evidence-floor")])

    def test_refusals_leave_files_untouched(self):
        cases = [
            (["DEMO-H-001", "7", "検証済み", "〈発言〉いいねと言われた"], False),   # 証拠の階梯
            (["DEMO-H-001", "5", "検証中", "5名に聞いた"], False),               # 証拠種別タグなし
            (["DEMO-H-001", "3", "検証済み", "〈自認〉x"], False),               # status×確信度の矛盾
            (["DEMO-H-001", "11", "検証済み", "〈支払い〉x"], False),            # 範囲外
            (["DEMO-H-001", "9", "検証済み", "〈支払い〉x"], True),              # 架空データの上限
            (["DEMO-H-009", "5", "検証中", "〈自認〉x"], False),                 # 実在しない仮説
        ]
        for upd, fictional in cases:
            with tempfile.TemporaryDirectory() as tmp:
                t = self.setup(tmp, fictional)
                before = {p: p.read_text(encoding="utf-8") for p in t.wiki().rglob("*.md")}
                r = t.tool("apply_update", "--source", "DEMO-ACT-001", "--summary", "s",
                           "--update", "DEMO-H-002", "5", "検証中", "〈自認〉ok",   # 1件目は正しい
                           "--update", *upd, check=False)
                self.assertEqual(r.returncode, 2, (upd, r.stdout, r.stderr))
                after = {p: p.read_text(encoding="utf-8") for p in t.wiki().rglob("*.md")}
                self.assertEqual(before, after, upd)

    def test_lowering_needs_no_ladder_and_dec_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = self.setup(tmp)
            t.tool("apply_update", "--source", "DEMO-ACT-001", "--summary", "s",
                   "--update", "DEMO-H-001", "6", "検証中", "〈自認〉x")
            t.tool("new_record", "DEC", "--title", "巻き戻し", "--type", "rollback", "--based-on", "DEMO-ACT-001")
            t.tool("apply_update", "--source", "DEMO-DEC-001", "--summary", "巻き戻し",
                   "--update", "DEMO-H-001", "4", "検証中", "〈二次〉根拠不足で引き下げ")
            self.assertIn("decision | DEMO-DEC-001 巻き戻し → DEMO-H-001 確信度6→4/検証中", t.read("log.md"))
            self.assertEqual(t.errors(), [])
            r = t.tool("apply_update", "--source", "DEMO-DEC-001", "--summary", "s", "--outcome", "支持", check=False)
            self.assertEqual(r.returncode, 2)

    def test_outcome_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = self.setup(tmp)
            t.tool("apply_update", "--source", "DEMO-ACT-001", "--summary", "割れた", "--outcome", "判断保留")
            self.assertIn("outcome: 判断保留", t.read("activities/DEMO-ACT-001.md"))
            self.assertIn("DEMO-ACT-001 割れた → 確信度変更なし", t.read("log.md"))


class FlowOptionsTest(unittest.TestCase):
    def test_desk_research_act_then_sourced_hypotheses(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "ACT", "--title", "調査", "--type", "desk-research", "--no-log")
            self.assertEqual(t.tool("new_record", "ACT", "--title", "x", "--type", "interview",
                                    check=False).returncode, 2)
            t.tool("new_record", "H", "--title", "行動", "--type", "状況・行動仮説", "--source", "DEMO-ACT-001",
                   "--confidence", "4", "--reason", "〈二次〉独立3出典")
            t.tool("new_record", "H", "--title", "課題", "--type", "課題仮説", "--source", "DEMO-ACT-001",
                   "--confidence", "3", "--reason", "〈二次〉単一出典", "--led-from", "DEMO-H-001")
            t.tool("apply_update", "--source", "DEMO-ACT-001", "--outcome", "起票", "--summary", "市場調査",
                   "--effect", "DEMO-H-001..DEMO-H-002 新規起票 確信度3-4/未検証")
            act = t.read("activities/DEMO-ACT-001.md")
            self.assertIn("hypotheses: [DEMO-H-001, DEMO-H-002]", act)
            self.assertIn("対象仮説: [[DEMO-H-001]] [[DEMO-H-002]]", act)
            self.assertIn("outcome: 起票", act)
            self.assertIn("desk-research | DEMO-ACT-001 市場調査 → DEMO-H-001..DEMO-H-002 新規起票", t.read("log.md"))
            self.assertNotIn("テストカード作成", t.read("log.md"))
            self.assertEqual(t.errors(), [])

    def test_lower_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "H", "--title", "a", "--type", "課題仮説")
            t.tool("new_record", "ACT", "--title", "監査", "--type", "self-reflection", "--hypotheses", "DEMO-H-001")
            r = t.tool("apply_update", "--source", "DEMO-ACT-001", "--summary", "s", "--lower-only",
                       "--update", "DEMO-H-001", "2", "未検証", "〈二次〉x", check=False)
            self.assertEqual(r.returncode, 2)
            t.tool("apply_update", "--source", "DEMO-ACT-001", "--summary", "s", "--lower-only", "--outcome", "判断保留",
                   "--update", "DEMO-H-001", "1", "未検証", "〈二次〉反証耐性を確認し据え置き")
            self.assertEqual(t.errors(), [])


class ReviewFixesTest(unittest.TestCase):
    """コードレビュー指摘の回帰テスト。"""

    def test_act_without_riskiest_assumption_is_empty_not_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "H", "--title", "a", "--type", "課題仮説")
            t.tool("new_record", "ACT", "--title", "i", "--type", "interview", "--hypotheses", "DEMO-H-001")
            act = t.read("activities/DEMO-ACT-001.md")
            self.assertRegex(act, r"(?m)^riskiest-assumption: *$")
            self.assertNotIn("最もリスクの高い前提を一文で", act)

    def test_audit_act_talking_about_fiction_is_not_capped(self):
        # /chabudai の監査 ACT は本文で「架空」を論じるが、それ自体は架空データ由来ではない
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "H", "--title", "a", "--type", "課題仮説")
            t.tool("new_record", "ACT", "--title", "実測", "--type", "mvp-test", "--hypotheses", "DEMO-H-001")
            t.tool("apply_update", "--source", "DEMO-ACT-001", "--summary", "s",
                   "--update", "DEMO-H-001", "9", "検証済み", "〈支払い〉10社が前払い")
            t.tool("new_record", "ACT", "--title", "監査", "--type", "self-reflection", "--hypotheses", "DEMO-H-001",
                   "--riskiest-assumption", "架空/現行データでの確信度が証拠の階梯を満たす")
            t.tool("apply_update", "--source", "DEMO-ACT-002", "--summary", "監査", "--lower-only",
                   "--update", "DEMO-H-001", "9", "検証済み", "〈支払い〉実観測の前払いで反証耐性を確認し据え置き")
            self.assertEqual([p for p in t.errors() if p.check == "fictional-cap"], [])

    def test_fictional_act_by_title_is_capped(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "H", "--title", "a", "--type", "課題仮説")
            t.tool("new_record", "ACT", "--title", "面談（シミュレーション）", "--type", "interview",
                   "--hypotheses", "DEMO-H-001")
            r = t.tool("apply_update", "--source", "DEMO-ACT-001", "--summary", "s",
                       "--update", "DEMO-H-001", "9", "検証済み", "〈支払い〉x", check=False)
            self.assertEqual(r.returncode, 2)

    def test_next_id_sees_short_and_japanese_adjacent_ids_in_log(self):
        for line in ("## [2026-07-03] hypothesis | H-003 取り下げ → 欠番",
                     "## [2026-07-03] hypothesis | 仮説DEMO-H-003を取り下げ → 欠番"):
            with tempfile.TemporaryDirectory() as tmp:
                t = demo_repo(tmp)
                t.tool("new_record", "H", "--title", "a", "--type", "課題仮説", "--no-log")
                log = t.wiki("log.md")
                log.write_text(log.read_text(encoding="utf-8") + line + "\n", encoding="utf-8")
                self.assertEqual(t.tool("next_id", "H").stdout.strip(), "DEMO-H-004", line)
                # 短い形でしか log に無い取り下げ ID にも append_log で追記できる
                t.tool("append_log", "hypothesis", "DEMO-H-003", "取り下げ補記", "欠番")
                # ACT-003 のような別種別の番号は H に数えない
                self.assertEqual(t.tool("next_id", "ACT").stdout.strip(), "DEMO-ACT-001")

    def test_update_outside_act_hypotheses_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "H", "--title", "a", "--type", "課題仮説")
            t.tool("new_record", "H", "--title", "b", "--type", "課題仮説")
            t.tool("new_record", "ACT", "--title", "i", "--type", "interview", "--hypotheses", "DEMO-H-001")
            r = t.tool("apply_update", "--source", "DEMO-ACT-001", "--summary", "s",
                       "--update", "DEMO-H-002", "5", "検証中", "〈自認〉x", check=False)
            self.assertEqual(r.returncode, 2)
            self.assertIn("hypotheses", r.stdout + r.stderr)
            self.assertIn("confidence: 1", t.read("hypotheses/DEMO-H-002.md"))

    def test_new_record_rejects_cycles_and_dedupes(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "H", "--title", "a", "--type", "課題仮説")
            t.tool("new_record", "H", "--title", "b", "--type", "課題仮説", "--led-from", "DEMO-H-001")
            for args in (["--leads-to", "DEMO-H-001", "--led-from", "DEMO-H-001"],     # 2点循環
                         ["--leads-to", "DEMO-H-001", "--led-from", "DEMO-H-002"]):    # 1→2→new→1
                r = t.tool("new_record", "H", "--title", "x", "--type", "課題仮説", *args, check=False)
                self.assertEqual(r.returncode, 2, args)
            self.assertFalse(t.wiki("hypotheses/DEMO-H-003.md").exists())
            t.tool("new_record", "H", "--title", "c", "--type", "課題仮説", "--leads-to", "DEMO-H-001,DEMO-H-001")
            self.assertIn("leads-to: [DEMO-H-001]\n", t.read("hypotheses/DEMO-H-003.md"))
            self.assertEqual(t.errors(), [])


class AppendLogTest(unittest.TestCase):
    def test_format_type_and_date_separation(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "H", "--title", "a", "--type", "課題仮説", "--date", "2026-07-01")
            t.tool("append_log", "lint", "-", "健全性チェック", "問題0件", "--date", "2026-07-02")
            log = t.read("log.md")
            self.assertTrue(log.endswith("\n\n## [2026-07-02] lint | 健全性チェック → 問題0件\n"), log[-120:])
            self.assertEqual(t.tool("append_log", "meeting", "-", "x", "y", check=False).returncode, 2)
            self.assertEqual(t.tool("append_log", "lint", "DEMO-H-007", "x", "y", check=False).returncode, 2)
            self.assertEqual(t.tool("append_log", "lint", "-", "x", "", check=False).returncode, 2)


class SyncRelationsTest(unittest.TestCase):
    def test_fills_missing_body_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "H", "--title", "a", "--type", "課題仮説")
            t.tool("new_record", "H", "--title", "b", "--type", "課題仮説")
            t.tool("new_record", "ACT", "--title", "i", "--type", "interview", "--hypotheses", "DEMO-H-001")
            for rel, edit in (("hypotheses/DEMO-H-002.md", ("derived-from:", "derived-from: DEMO-H-001")),
                              ("activities/DEMO-ACT-001.md",
                               ("hypotheses: [DEMO-H-001]", "hypotheses: [DEMO-H-001, DEMO-H-002]"))):
                p = t.wiki(rel)
                p.write_text(p.read_text(encoding="utf-8").replace(*edit, 1), encoding="utf-8")
            self.assertTrue(any(p.check == "relation-wikilink" for p in t.lint()))
            self.assertEqual(t.tool("sync_relations", "--check", check=False).returncode, 1)
            t.tool("sync_relations")
            self.assertIn("- 派生元: [[DEMO-H-001]]", t.read("hypotheses/DEMO-H-002.md"))
            self.assertNotIn("- 派生元: なし", t.read("hypotheses/DEMO-H-002.md"))
            self.assertIn("対象仮説: [[DEMO-H-001]] [[DEMO-H-002]]", t.read("activities/DEMO-ACT-001.md"))
            self.assertFalse(any(p.check == "relation-wikilink" for p in t.lint()))
            self.assertEqual(t.tool("sync_relations", "--check").returncode, 0)


class IndexBlockTest(unittest.TestCase):
    def test_stale_block_is_error_and_regeneration_fixes_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "H", "--title", "a", "--type", "課題仮説")
            p = t.wiki("hypotheses/DEMO-H-001.md")
            p.write_text(p.read_text(encoding="utf-8").replace("title: a", "title: 改題"), encoding="utf-8")
            self.assertTrue(any(x.check == "index-sync" and x.level == "error" for x in t.lint()))
            t.tool("gen_views", "index")
            self.assertIn("| [[DEMO-H-001]] | 改題 |", t.read("index.md"))
            self.assertEqual(t.errors(), [])

    def test_notes_outside_block_are_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            idx = t.wiki("index.md")
            idx.write_text(idx.read_text(encoding="utf-8") + "\n## 注記\n\n> 手書きの注記\n", encoding="utf-8")
            t.tool("new_record", "H", "--title", "a", "--type", "課題仮説")
            self.assertIn("> 手書きの注記", t.read("index.md"))
            self.assertIn("[[DEMO-H-001]]", t.read("index.md"))

    def test_missing_markers_is_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.wiki("index.md").write_text("# 仮説カタログ\n", encoding="utf-8")
            found = [x for x in t.lint() if x.check == "index-sync"]
            self.assertEqual([x.level for x in found], ["warning"])
            self.assertEqual(t.tool("gen_views", "index", check=False).returncode, 1)


class RelativeLinkTest(unittest.TestCase):
    def test_wrong_depth_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "H", "--title", "a", "--type", "課題仮説")
            p = t.wiki("hypotheses/DEMO-H-001.md")
            base = p.read_text(encoding="utf-8")
            p.write_text(base + "\n[cpf](../../../../playbooks/cpf.md) `[例](../x.md)` [web](https://example.com)\n",
                         encoding="utf-8")
            self.assertFalse(any(x.check == "relative-link" for x in t.lint()))
            p.write_text(base + "\n[cpf](../../../playbooks/cpf.md)\n", encoding="utf-8")
            self.assertTrue(any(x.check == "relative-link" and x.where == "DEMO-H-001" for x in t.lint()))


class QueryTest(unittest.TestCase):
    def test_next_and_risks(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "H", "--title", "行動", "--type", "状況・行動仮説")
            t.tool("new_record", "H", "--title", "課題", "--type", "課題仮説", "--led-from", "DEMO-H-001")
            t.tool("new_record", "H", "--title", "解決", "--type", "ソリューション仮説", "--led-from", "DEMO-H-002")
            t.tool("new_record", "ACT", "--title", "i", "--type", "interview", "--hypotheses", "DEMO-H-002")
            t.tool("apply_update", "--source", "DEMO-ACT-001", "--summary", "s",
                   "--update", "DEMO-H-002", "7", "検証済み", "〈行動〉3名が既に回避策を運用")
            rows = json.loads(t.tool("query", "next", "--json").stdout)
            self.assertEqual([r["id"] for r in rows if r["candidate"]], ["DEMO-H-001"])
            self.assertEqual(next(r for r in rows if r["id"] == "DEMO-H-002")["quadrant"], "重要×証拠あり")
            risks = json.loads(t.tool("query", "risks", "--json").stdout)
            self.assertEqual(risks[0]["id"], "DEMO-H-002")
            self.assertIn("危険象限", risks[0]["flags"])
            self.assertIn("未カバー課題", risks[0]["flags"])
            h1 = next(r for r in risks if r["id"] == "DEMO-H-001")
            self.assertEqual(h1["downstream"], ["DEMO-H-002", "DEMO-H-003"])
            self.assertIn("背骨", h1["flags"])


class OutcomeVocabTest(unittest.TestCase):
    def test_unknown_outcome_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = demo_repo(tmp)
            t.tool("new_record", "H", "--title", "a", "--type", "課題仮説")
            t.tool("new_record", "ACT", "--title", "i", "--type", "interview", "--hypotheses", "DEMO-H-001")
            p = t.wiki("activities/DEMO-ACT-001.md")
            p.write_text(p.read_text(encoding="utf-8").replace("outcome:", "outcome: 成功", 1), encoding="utf-8")
            self.assertTrue(any(x.check == "vocab" and "outcome" in x.message for x in t.errors()))


if __name__ == "__main__":
    unittest.main()
