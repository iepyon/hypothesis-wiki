import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(TOOLS))
import hwlint  # noqa: E402
import ontology  # noqa: E402


def with_fm(record: str, line: str) -> str:
    """テスト用ヘルパ: hyp()/act() の frontmatter に1行足す（importance 行の直後に挿入）。"""
    return record.replace("importance: auto\n", f"importance: auto\n{line}\n")


def write(root: Path, rel: str, text: str):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def make_project(tmp: str, files: dict) -> Path:
    root = Path(tmp) / "projects" / "demo"
    if "wiki/log.md" not in files:
        write(root, "wiki/log.md", "")
    for rel, text in files.items():
        write(root, rel, text)
    return root


def hyp(id="DEMO-H-001", status="未検証", confidence="1", rows=None, type="課題仮説"):
    rows_text = "\n".join(rows or ["| 2026-07-01 | 1 | 未検証 | 初期作成 | — |"])
    return f"""---
id: {id}
title: テスト仮説
type: {type}
status: {status}
confidence: {confidence}
stage: CPF
importance: auto
---

# テスト仮説

## 仮説文（反証可能な形式で）

> テスト。

## 確信度履歴

| 日付 | 確信度 | ステータス | 根拠 | 活動 |
|---|---|---|---|---|
{rows_text}
"""


def act(id="DEMO-ACT-001", type="interview", hypotheses="[DEMO-H-001]", body="対象仮説: [[DEMO-H-001]]"):
    return f"""---
id: {id}
title: テスト活動
type: {type}
date: 2026-07-01
stage: CPF
hypotheses: {hypotheses}
---

# テスト活動

{body}
"""


class IdFilenameTest(unittest.TestCase):
    def test_mismatch_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"wiki/hypotheses/DEMO-H-001.md": hyp(id="H-001")})
            self.assertTrue(any(p.check == "id-filename" for p in hwlint.lint_project(root)))

    def test_match_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"wiki/hypotheses/DEMO-H-001.md": hyp()})
            self.assertEqual([p for p in hwlint.lint_project(root) if p.check == "id-filename"], [])


class VocabularyTest(unittest.TestCase):
    def test_bad_status_and_confidence_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"wiki/hypotheses/DEMO-H-001.md": hyp(status="確認中", confidence="11")})
            checks = [p.check for p in hwlint.lint_project(root)]
            self.assertGreaterEqual(checks.count("vocab"), 2)

    def test_valid_record_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/activities/DEMO-ACT-001.md": act(),
            })
            self.assertEqual([p for p in hwlint.lint_project(root) if p.check == "vocab"], [])


class HistoryConsistencyTest(unittest.TestCase):
    def test_frontmatter_history_mismatch_detected(self):
        rows = ["| 2026-07-01 | 1 | 未検証 | 初期作成 | — |",
                "| 2026-07-05 | 5 | 検証中 | 〈自認〉手応え | [[DEMO-ACT-001]] |"]
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(status="未検証", confidence="1", rows=rows),
                "wiki/activities/DEMO-ACT-001.md": act(),
            })
            self.assertTrue(any(p.check == "history" for p in hwlint.lint_project(root)))


class EvidenceLinkTest(unittest.TestCase):
    def test_change_without_evidence_detected(self):
        rows = ["| 2026-07-01 | 1 | 未検証 | 初期作成 | — |",
                "| 2026-07-05 | 5 | 検証中 | 手応え | — |"]
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(status="検証中", confidence="5", rows=rows)})
            self.assertTrue(any(p.check == "evidence" for p in hwlint.lint_project(root)))

    def test_evidence_record_must_exist(self):
        rows = ["| 2026-07-01 | 1 | 未検証 | 初期作成 | — |",
                "| 2026-07-05 | 5 | 検証中 | 〈自認〉 | [[DEMO-ACT-999]] |"]
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(status="検証中", confidence="5", rows=rows)})
            self.assertTrue(any(p.check == "evidence" and "DEMO-ACT-999" in p.message
                                for p in hwlint.lint_project(root)))

    def test_change_with_existing_evidence_ok(self):
        rows = ["| 2026-07-01 | 1 | 未検証 | 初期作成 | — |",
                "| 2026-07-05 | 5 | 検証中 | 〈自認〉 | [[DEMO-ACT-001]] |"]
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(status="検証中", confidence="5", rows=rows),
                "wiki/activities/DEMO-ACT-001.md": act(),
            })
            self.assertEqual([p for p in hwlint.lint_project(root) if p.check == "evidence"], [])


class RefsTest(unittest.TestCase):
    def test_unprefixed_frontmatter_ref_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/activities/DEMO-ACT-001.md": act(hypotheses="[H-001]"),
            })
            self.assertTrue(any(p.check == "refs" for p in hwlint.lint_project(root)))

    def test_broken_wikilink_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/activities/DEMO-ACT-001.md": act(body="対象仮説: [[DEMO-H-404]]"),
            })
            self.assertTrue(any(p.check == "wikilink" and "DEMO-H-404" in p.message
                                for p in hwlint.lint_project(root)))

    def test_schema_layer_wikilink_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/activities/DEMO-ACT-001.md": act(
                    body="対象仮説: [[DEMO-H-001]]\n\n根拠: [[playbooks/cpf.md]]"),
            })
            self.assertTrue(any(p.check == "wikilink" and "playbooks" in p.message
                                for p in hwlint.lint_project(root)))

    def test_valid_refs_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/activities/DEMO-ACT-001.md": act(),
            })
            problems = [p for p in hwlint.lint_project(root) if p.check in ("refs", "wikilink")]
            self.assertEqual(problems, [])

    def test_unprefixed_derived_from_detected(self):
        # hyp() テンプレには derived-from が無いので frontmatter に明示的に足す
        rec = hyp(id="DEMO-H-002").replace("importance: auto\n", "importance: auto\nderived-from: H-001\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/hypotheses/DEMO-H-002.md": rec,
            })
            self.assertTrue(any(p.check == "refs" and "derived-from" in p.message
                                for p in hwlint.lint_project(root)))

    def test_missing_derived_from_record_detected(self):
        rec = hyp(id="DEMO-H-002").replace("importance: auto\n", "importance: auto\nderived-from: DEMO-H-404\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"wiki/hypotheses/DEMO-H-002.md": rec})
            self.assertTrue(any(p.check == "refs" and "DEMO-H-404" in p.message
                                for p in hwlint.lint_project(root)))

    def test_prefixed_derived_from_ok(self):
        rec = hyp(id="DEMO-H-002").replace("importance: auto\n", "importance: auto\nderived-from: DEMO-H-001\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/hypotheses/DEMO-H-002.md": rec,
            })
            self.assertEqual([p for p in hwlint.lint_project(root) if p.check == "refs"], [])

    def test_empty_derived_from_ok(self):
        # テンプレの空 derived-from は許可
        rec = hyp(id="DEMO-H-002").replace("importance: auto\n", "importance: auto\nderived-from:\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"wiki/hypotheses/DEMO-H-002.md": rec})
            self.assertEqual([p for p in hwlint.lint_project(root) if p.check == "refs"], [])

    def test_wikilink_in_html_comment_ignored(self):
        # テンプレの履歴コメントに例示 [[ACT-NNN]] が入っていてもリンク切れにしない
        body = hyp() + "\n<!--\n- 活動列に [[ACT-NNN]] を書く。派生元 [[H-NNN]] も例示。\n-->\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"wiki/hypotheses/DEMO-H-001.md": body})
            self.assertEqual([p for p in hwlint.lint_project(root) if p.check == "wikilink"], [])


class IdSequenceTest(unittest.TestCase):
    def test_gap_without_withdrawal_warned(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/hypotheses/DEMO-H-003.md": hyp(id="DEMO-H-003"),
            })
            self.assertTrue(any(p.check == "id-seq" and "DEMO-H-002" in p.where
                                for p in hwlint.lint_project(root)))

    def test_gap_with_withdrawal_ok(self):
        log = "## [2026-07-02] hypothesis | DEMO-H-002 取り下げ（ユーザー判断） → レコード削除\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/hypotheses/DEMO-H-003.md": hyp(id="DEMO-H-003"),
                "wiki/log.md": log,
            })
            self.assertEqual([p for p in hwlint.lint_project(root) if p.check == "id-seq"], [])

    def test_reused_withdrawn_id_is_error(self):
        # 最大番号 DEMO-H-002 を取り下げた後、同じ番号で別の仮説を作った
        log = "## [2026-07-02] hypothesis | DEMO-H-002 取り下げ（ユーザー判断） → レコード削除\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/hypotheses/DEMO-H-002.md": hyp(id="DEMO-H-002"),
                "wiki/log.md": log,
            })
            self.assertTrue(any(p.check == "id-seq" and p.level == "error" and p.where == "DEMO-H-002"
                                for p in hwlint.lint_project(root)))


class NextIdTest(unittest.TestCase):
    def setUp(self):
        import next_id
        self.next_id = next_id

    def project(self, tmp, files):
        return hwlint.Project(make_project(tmp, files))

    def test_empty_project_starts_at_001(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.next_id.next_id(self.project(tmp, {}), "DEMO", "H"), "DEMO-H-001")

    def test_max_plus_one_per_kind(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = self.project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/hypotheses/DEMO-H-003.md": hyp(id="DEMO-H-003"),
                "wiki/activities/DEMO-ACT-001.md": act(),
                "wiki/activities/DEMO-ACT-001-script.md": "台本",
            })
            self.assertEqual(self.next_id.next_id(p, "DEMO", "H"), "DEMO-H-004")
            self.assertEqual(self.next_id.next_id(p, "DEMO", "ACT"), "DEMO-ACT-002")
            self.assertEqual(self.next_id.next_id(p, "DEMO", "DEC"), "DEMO-DEC-001")

    def test_withdrawn_max_is_not_reused(self):
        log = "## [2026-07-02] hypothesis | DEMO-H-002 取り下げ（ユーザー判断） → レコード削除\n"
        with tempfile.TemporaryDirectory() as tmp:
            p = self.project(tmp, {"wiki/hypotheses/DEMO-H-001.md": hyp(), "wiki/log.md": log})
            self.assertEqual(self.next_id.next_id(p, "DEMO", "H"), "DEMO-H-003")

    def test_prefix_from_current_md(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {})
            write(Path(tmp), "projects/current.md",
                  "current-project: demo\n\n| slug | 接頭辞 | 説明 |\n|---|---|---|\n| demo | DM | テスト |\n")
            out = subprocess.run([sys.executable, str(TOOLS / "next_id.py"), "ACT", "--repo", tmp],
                                 capture_output=True, text=True, check=True).stdout.strip()
            self.assertEqual(out, "DM-ACT-001")
            self.assertTrue(root.is_dir())


class LogSyncTest(unittest.TestCase):
    def test_history_change_missing_in_log_warned(self):
        rows = ["| 2026-07-01 | 1 | 未検証 | 初期作成 | — |",
                "| 2026-07-05 | 5 | 検証中 | 〈自認〉 | [[DEMO-ACT-001]] |"]
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(status="検証中", confidence="5", rows=rows),
                "wiki/activities/DEMO-ACT-001.md": act(),
            })
            self.assertTrue(any(p.check == "log-sync" for p in hwlint.lint_project(root)))

    def test_history_change_recorded_in_log_ok(self):
        rows = ["| 2026-07-01 | 1 | 未検証 | 初期作成 | — |",
                "| 2026-07-05 | 5 | 検証中 | 〈自認〉 | [[DEMO-ACT-001]] |"]
        log = "## [2026-07-05] interview | DEMO-ACT-001 実施 → DEMO-H-001 確信度1→5/検証中\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(status="検証中", confidence="5", rows=rows),
                "wiki/activities/DEMO-ACT-001.md": act(),
                "wiki/log.md": log,
            })
            self.assertEqual([p for p in hwlint.lint_project(root) if p.check == "log-sync"], [])


class IndexSyncTest(unittest.TestCase):
    def test_stale_generated_block_is_error(self):
        import gen_views
        index = (f"# 仮説カタログ\n\n{gen_views.INDEX_BEGIN}\n"
                 "| [[DEMO-H-001]] | テスト仮説 | 9 | 検証済み | CPF |\n"
                 f"{gen_views.INDEX_END}\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/index.md": index,
            })
            found = [p for p in hwlint.lint_project(root) if p.check == "index-sync"]
            self.assertEqual([p.level for p in found], ["error"])


class FictionalCapTest(unittest.TestCase):
    def _project(self, tmp, confidence):
        rows = ["| 2026-07-01 | 1 | 未検証 | 初期作成 | — |",
                f"| 2026-07-05 | {confidence} | 検証済み | 〈行動〉 | [[DEMO-ACT-001]] |"]
        return make_project(tmp, {
            "wiki/hypotheses/DEMO-H-001.md": hyp(status="検証済み", confidence=str(confidence), rows=rows),
            "wiki/activities/DEMO-ACT-001.md": act(
                body="対象仮説: [[DEMO-H-001]]\n\n> ⚠️ 架空のシミュレーションデータ。実証拠として扱わない。"),
        })

    def test_confidence_9_on_fictional_act_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._project(tmp, 9)
            self.assertTrue(any(p.check == "fictional-cap" for p in hwlint.lint_project(root)))

    def test_confidence_8_on_fictional_act_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._project(tmp, 8)
            self.assertEqual([p for p in hwlint.lint_project(root) if p.check == "fictional-cap"], [])


BASE_ACT_FOR_GIT = """---
id: DEMO-ACT-001
title: テスト活動
type: interview
date: 2026-07-01
stage: CPF
hypotheses: [DEMO-H-001]
---

# テスト活動

## テストカード（検証前に記入・後から書き換えない）

- **成功基準**: 5名中3名以上が実コストを払っている。

## 学習カード（検証後に記入）

### 事実（observed）

5名に実施し、2名が実コストを払っていた。

### 解釈（inference）

成功基準は未達。
"""


class TestcardImmutableTest(unittest.TestCase):
    def _init_repo(self, repo: Path):
        run = lambda *a: subprocess.run(a, cwd=repo, check=True, capture_output=True, text=True)
        run("git", "init", "-b", "main")
        run("git", "config", "user.email", "t@example.com")
        run("git", "config", "user.name", "t")
        return run

    def _run_checker(self, repo: Path, *argv):
        return subprocess.run(
            [sys.executable, str(TOOLS / "check_testcard_immutable.py"), *argv],
            cwd=repo, capture_output=True, text=True)

    def test_rewrite_after_learning_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            run = self._init_repo(repo)
            write(repo, "projects/demo/wiki/activities/DEMO-ACT-001.md", BASE_ACT_FOR_GIT)
            run("git", "add", "-A"); run("git", "commit", "-m", "base")
            write(repo, "projects/demo/wiki/activities/DEMO-ACT-001.md",
                  BASE_ACT_FOR_GIT.replace("3名以上", "1名以上"))
            run("git", "add", "-A"); run("git", "commit", "-m", "rewrite")
            result = self._run_checker(repo, "--base", "HEAD~1")
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)

    def test_learning_card_edit_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            run = self._init_repo(repo)
            write(repo, "projects/demo/wiki/activities/DEMO-ACT-001.md", BASE_ACT_FOR_GIT)
            run("git", "add", "-A"); run("git", "commit", "-m", "base")
            write(repo, "projects/demo/wiki/activities/DEMO-ACT-001.md",
                  BASE_ACT_FOR_GIT + "\n### 次のアクション\n\n- 再検証を計画する。\n")
            run("git", "add", "-A"); run("git", "commit", "-m", "learning update")
            result = self._run_checker(repo, "--base", "HEAD~1")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_staged_rewrite_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            run = self._init_repo(repo)
            write(repo, "projects/demo/wiki/activities/DEMO-ACT-001.md", BASE_ACT_FOR_GIT)
            run("git", "add", "-A"); run("git", "commit", "-m", "base")
            write(repo, "projects/demo/wiki/activities/DEMO-ACT-001.md",
                  BASE_ACT_FOR_GIT.replace("3名以上", "1名以上"))
            run("git", "add", "-A")  # コミットせずステージのみ（pre-commit 相当）
            result = self._run_checker(repo, "--staged")
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)


class GuardSourcesTest(unittest.TestCase):
    def _run(self, payload):
        return subprocess.run(
            [sys.executable, str(TOOLS / "hooks" / "guard_sources.py")],
            input=json.dumps(payload), capture_output=True, text=True)

    def test_edit_existing_source_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "projects" / "demo" / "sources" / "2026-07-01-interview.md"
            src.parent.mkdir(parents=True)
            src.write_text("生データ", encoding="utf-8")
            r = self._run({"tool_name": "Edit", "tool_input": {"file_path": str(src)}})
            self.assertEqual(r.returncode, 2)
            self.assertIn("不変層", r.stderr)

    def test_new_source_write_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "projects" / "demo" / "sources"
            d.mkdir(parents=True)
            r = self._run({"tool_name": "Write", "tool_input": {"file_path": str(d / "new.md")}})
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_wiki_write_allowed(self):
        r = self._run({"tool_name": "Edit",
                       "tool_input": {"file_path": "/x/projects/demo/wiki/hypotheses/DEMO-H-001.md"}})
        self.assertEqual(r.returncode, 0, r.stderr)


class StopLintTest(unittest.TestCase):
    def _repo(self, tmp, record):
        write(Path(tmp), "projects/current.md", "current-project: demo\n")
        make_project(tmp, {"wiki/hypotheses/DEMO-H-001.md": record})
        return Path(tmp)

    def _run(self, repo, payload):
        return subprocess.run(
            [sys.executable, str(TOOLS / "hooks" / "stop_lint.py")],
            input=json.dumps(payload), cwd=repo, capture_output=True, text=True)

    def test_clean_project_allows_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo(tmp, hyp())
            r = self._run(repo, {})
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_error_blocks_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo(tmp, hyp(id="H-001"))  # id-filename の error を仕込む
            r = self._run(repo, {})
            self.assertEqual(r.returncode, 2)
            self.assertIn("hwlint", r.stderr)

    def test_stop_hook_active_passes_through(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo(tmp, hyp(id="H-001"))
            r = self._run(repo, {"stop_hook_active": True})
            self.assertEqual(r.returncode, 0, r.stderr)


class EvidenceTagTest(unittest.TestCase):
    def test_untagged_reason_warned(self):
        rows = ["| 2026-07-01 | 1 | 未検証 | 初期作成 | — |",
                "| 2026-07-05 | 5 | 検証中 | 手応えがあった | [[DEMO-ACT-001]] |"]
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(status="検証中", confidence="5", rows=rows),
                "wiki/activities/DEMO-ACT-001.md": act(),
            })
            hits = [p for p in hwlint.lint_project(root) if p.check == "evidence-tag"]
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].level, "warning")

    def test_tagged_reason_ok(self):
        rows = ["| 2026-07-01 | 1 | 未検証 | 初期作成 | — |",
                "| 2026-07-05 | 5 | 検証中 | 〈自認〉〈実コスト〉3名が該当 | [[DEMO-ACT-001]] |"]
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(status="検証中", confidence="5", rows=rows),
                "wiki/activities/DEMO-ACT-001.md": act(),
            })
            self.assertEqual([p for p in hwlint.lint_project(root) if p.check == "evidence-tag"], [])


class OntologyLoaderTest(unittest.TestCase):
    def test_selfcheck_passes(self):
        self.assertEqual(ontology._selfcheck(), 0)

    def test_constants_derived_from_yaml(self):
        self.assertEqual(ontology.STATUS_ORDER, ["検証済み", "検証中", "未検証", "反証"])
        self.assertIn("課題仮説", ontology.PROBLEM_TYPES)
        self.assertEqual(ontology.SOLUTION_TYPES, ontology.VALUE_TYPES | ontology.WILLING_TYPES)
        self.assertEqual({r.field for r in ontology.RELATIONS},
                         {"derived-from", "leads-to", "addresses", "hypotheses", "based-on"})
        self.assertTrue(ontology.ID_RE.match("SELF-H-001"))
        self.assertFalse(ontology.ID_RE.match("SELF-X-001"))

    def test_hwlint_uses_ontology_values(self):
        # 二重管理をやめ ontology を単一の真実源にしている
        self.assertEqual(hwlint.H_TYPES, ontology.H_TYPES)
        self.assertEqual(hwlint.STATUSES, ontology.STATUSES)
        self.assertIs(hwlint.RELATIONS, ontology.RELATIONS)


class RelationOntologyTest(unittest.TestCase):
    """ontology 駆動の関係検証（domain/range/cardinality/サブタイプ）。"""

    def test_range_violation_based_on_points_to_hypothesis(self):
        dec = ("---\nid: DEMO-DEC-001\ntitle: t\ndate: 2026-07-01\ntype: pivot\n"
               "based-on: [DEMO-H-001]\n---\n\n# t\n\n根拠: [[DEMO-H-001]]\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/decisions/DEMO-DEC-001.md": dec,
            })
            self.assertTrue(any(p.check == "refs" and "ACT を指すべき" in p.message
                                for p in hwlint.lint_project(root)))

    def test_cardinality_violation_derived_from_multiple(self):
        rec = with_fm(hyp(id="DEMO-H-003"), "derived-from: [DEMO-H-001, DEMO-H-002]")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/hypotheses/DEMO-H-002.md": hyp(id="DEMO-H-002"),
                "wiki/hypotheses/DEMO-H-003.md": rec,
            })
            self.assertTrue(any(p.check == "refs" and "単一参照" in p.message
                                for p in hwlint.lint_project(root)))

    def test_addresses_domain_subtype_violation(self):
        # 課題仮説 は addresses を持てない（domain サブタイプ違反）
        rec = with_fm(hyp(id="DEMO-H-002", type="課題仮説"), "addresses: [DEMO-H-001]")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(type="課題仮説"),
                "wiki/hypotheses/DEMO-H-002.md": rec,
            })
            self.assertTrue(any(p.check == "refs" and "だけが持てる" in p.message
                                for p in hwlint.lint_project(root)))

    def test_addresses_range_subtype_violation(self):
        # ソリューション仮説 の addresses は 課題仮説 を指すべき
        rec = with_fm(hyp(id="DEMO-H-002", type="ソリューション仮説"), "addresses: [DEMO-H-001]")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(type="ソリューション仮説"),
                "wiki/hypotheses/DEMO-H-002.md": rec,
            })
            self.assertTrue(any(p.check == "refs" and "課題仮説 を指すべき" in p.message
                                for p in hwlint.lint_project(root)))

    def test_addresses_valid_ok(self):
        rec = with_fm(hyp(id="DEMO-H-002", type="ソリューション仮説"),
                      "addresses: [DEMO-H-001]") + "\n対応課題: [[DEMO-H-001]]\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(type="課題仮説"),
                "wiki/hypotheses/DEMO-H-002.md": rec,
            })
            self.assertEqual([p for p in hwlint.lint_project(root) if p.check == "refs"], [])

    def test_leads_to_missing_record_now_validated(self):
        # leads-to も一般化により実在検証の対象になった
        rec = with_fm(hyp(id="DEMO-H-002"), "leads-to: [DEMO-H-404]")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"wiki/hypotheses/DEMO-H-002.md": rec})
            self.assertTrue(any(p.check == "refs" and "DEMO-H-404" in p.message
                                for p in hwlint.lint_project(root)))


class RelationWikilinkTest(unittest.TestCase):
    def test_missing_body_wikilink_warned(self):
        rec = with_fm(hyp(id="DEMO-H-002"), "leads-to: [DEMO-H-001]")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/hypotheses/DEMO-H-002.md": rec,
            })
            hits = [p for p in hwlint.lint_project(root) if p.check == "relation-wikilink"]
            self.assertTrue(any("DEMO-H-001" in p.message and p.level == "warning" for p in hits))

    def test_present_body_wikilink_ok(self):
        rec = with_fm(hyp(id="DEMO-H-002"), "leads-to: [DEMO-H-001]") + "\n因果先: [[DEMO-H-001]]\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/hypotheses/DEMO-H-001.md": hyp(),
                "wiki/hypotheses/DEMO-H-002.md": rec,
            })
            self.assertEqual([p for p in hwlint.lint_project(root)
                              if p.check == "relation-wikilink"], [])


class StatusConfidenceTest(unittest.TestCase):
    def _one(self, tmp, status, confidence):
        rows = [f"| 2026-07-01 | {confidence} | {status} | 初期作成 | — |"]
        return make_project(tmp, {"wiki/hypotheses/DEMO-H-001.md":
                                  hyp(status=status, confidence=confidence, rows=rows)})

    def _hits(self, root):
        return [p for p in hwlint.lint_project(root) if p.check == "status-confidence"]

    def test_refuted_high_confidence_warned(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(self._hits(self._one(tmp, "反証", "8")))

    def test_unverified_high_confidence_warned(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(self._hits(self._one(tmp, "未検証", "7")))

    def test_verified_low_confidence_warned(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(self._hits(self._one(tmp, "検証済み", "3")))

    def test_consistent_pairs_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self._hits(self._one(tmp, "反証", "2")), [])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self._hits(self._one(tmp, "未検証", "3")), [])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self._hits(self._one(tmp, "検証中", "5")), [])   # 検証中は境界なし


class EvidenceFloorTest(unittest.TestCase):
    def _proj(self, tmp, confidence, tag):
        rows = ["| 2026-07-01 | 1 | 未検証 | 初期作成 | — |",
                f"| 2026-07-05 | {confidence} | 検証中 | {tag}手応え | [[DEMO-ACT-001]] |"]
        return make_project(tmp, {
            "wiki/hypotheses/DEMO-H-001.md": hyp(status="検証中", confidence=str(confidence), rows=rows),
            "wiki/activities/DEMO-ACT-001.md": act(),
        })

    def _hits(self, root):
        return [p for p in hwlint.lint_project(root) if p.check == "evidence-floor"]

    def test_high_confidence_weak_evidence_warned(self):
        with tempfile.TemporaryDirectory() as tmp:   # conf 7 を〈発言〉だけで支える
            self.assertTrue(self._hits(self._proj(tmp, 7, "〈発言〉")))

    def test_high_confidence_strong_evidence_ok(self):
        with tempfile.TemporaryDirectory() as tmp:   # conf 7 を〈実コスト〉で支える
            self.assertEqual(self._hits(self._proj(tmp, 7, "〈実コスト〉")), [])

    def test_no_ladder_tag_not_double_reported(self):
        with tempfile.TemporaryDirectory() as tmp:   # 階梯タグ無し → evidence-tag の担当（二重報告しない）
            self.assertEqual(self._hits(self._proj(tmp, 7, "〈二次〉")), [])


class DecBasedOnTest(unittest.TestCase):
    def _dec(self, based):
        return (f"---\nid: DEMO-DEC-001\ntitle: テスト決定\ndate: 2026-07-02\n"
                f"type: pivot\nbased-on: {based}\n---\n\n# テスト決定\n\n"
                f"根拠: [[DEMO-ACT-001]]\n")

    def test_missing_based_on_warned(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"wiki/decisions/DEMO-DEC-001.md": self._dec("")})
            self.assertTrue(any(p.check == "dec-based-on" for p in hwlint.lint_project(root)))

    def test_present_based_on_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "wiki/decisions/DEMO-DEC-001.md": self._dec("[DEMO-ACT-001]"),
                "wiki/activities/DEMO-ACT-001.md": act(),
            })
            self.assertEqual([p for p in hwlint.lint_project(root) if p.check == "dec-based-on"], [])


class RelationCycleTest(unittest.TestCase):
    def _hits(self, root):
        return [p for p in hwlint.lint_project(root) if p.check == "relation-cycle"]

    def test_self_reference_detected(self):
        rec = with_fm(hyp(id="DEMO-H-001"), "derived-from: DEMO-H-001")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"wiki/hypotheses/DEMO-H-001.md": rec})
            self.assertTrue(self._hits(root))

    def test_cycle_detected(self):
        h1 = with_fm(hyp(id="DEMO-H-001"), "leads-to: [DEMO-H-002]") + "\n因果先: [[DEMO-H-002]]\n"
        h2 = with_fm(hyp(id="DEMO-H-002"), "leads-to: [DEMO-H-001]") + "\n因果先: [[DEMO-H-001]]\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"wiki/hypotheses/DEMO-H-001.md": h1,
                                      "wiki/hypotheses/DEMO-H-002.md": h2})
            self.assertTrue(self._hits(root))

    def test_acyclic_ok(self):
        h1 = with_fm(hyp(id="DEMO-H-001"), "leads-to: [DEMO-H-002]") + "\n因果先: [[DEMO-H-002]]\n"
        h2 = hyp(id="DEMO-H-002")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"wiki/hypotheses/DEMO-H-001.md": h1,
                                      "wiki/hypotheses/DEMO-H-002.md": h2})
            self.assertEqual(self._hits(root), [])


class OntologyDerivationTest(unittest.TestCase):
    """語彙が ontology.yaml から一元導出され、コード側に再定義が残っていないこと（ドリフト防止）。"""

    def test_evidence_tags_derived_from_ladder_and_aux(self):
        # 山括弧つきタグ = 階梯（序列）＋補助タグ。ハードコードでなく導出。
        expected = tuple(f"〈{t}〉" for t in ontology.EVIDENCE_LADDER + ontology.EVIDENCE_AUX)
        self.assertEqual(ontology.EVIDENCE_TAGS, expected)
        # 補助タグ 〈二次〉〈架空〉が SSoT に取り込まれている。
        self.assertIn("〈二次〉", ontology.EVIDENCE_TAGS)
        self.assertIn("〈架空〉", ontology.EVIDENCE_TAGS)

    def test_evidence_rank_orders_ladder(self):
        self.assertEqual(ontology.EVIDENCE_RANK["発言"], 0)
        self.assertLess(ontology.EVIDENCE_RANK["自認"], ontology.EVIDENCE_RANK["実コスト"])
        self.assertLess(ontology.EVIDENCE_RANK["実コスト"], ontology.EVIDENCE_RANK["支払い"])

    def test_fictional_markers_from_ontology(self):
        self.assertIn("架空", ontology.FICTIONAL_MARKERS)
        self.assertIn("シミュレーション", ontology.FICTIONAL_MARKERS)

    def test_hwlint_uses_ontology_vocab(self):
        # hwlint はローカル再定義でなく ontology の定数を参照する。
        self.assertIs(hwlint.EVIDENCE_TAGS, ontology.EVIDENCE_TAGS)
        self.assertIs(hwlint.FICTIONAL_MARKERS, ontology.FICTIONAL_MARKERS)

    def test_team_role_not_dropped(self):
        # 自分たち仮説(role: team)が role マッピングに存在する（従来は欠落していた）。
        self.assertEqual(ontology.TEAM_TYPES, {"自分たち仮説"})

    def test_importance_weights_from_ontology(self):
        self.assertEqual(ontology.IMPORTANCE_FOCUS, 8)
        self.assertEqual(ontology.IMPORTANCE_OTHER, 4)
        # gen_views の importance() が ontology の重みを使う（マジックナンバーの再定義なし）。
        import gen_views
        self.assertEqual(gen_views.importance({"type": "課題仮説", "importance": "auto"}, "CPF"),
                         ontology.IMPORTANCE_FOCUS)   # CPF の重点タイプ
        self.assertEqual(gen_views.importance({"type": "ソリューション仮説", "importance": "auto"}, "CPF"),
                         ontology.IMPORTANCE_OTHER)   # CPF では非重点


if __name__ == "__main__":
    unittest.main()
