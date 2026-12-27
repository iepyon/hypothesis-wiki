"""text_ledger（/text-research の台帳）の検査。CLI を一時リポジトリで実行する。"""
import csv
import re
import tempfile
import unittest

from test_tools import demo_repo
import text_ledger

ACT = "DEMO-ACT-001"


def study(tmp, n=3):
    """読了の文章 n 件・場面 n 件・テーマ1件の、誤りの無い台帳を作る。"""
    t = demo_repo(tmp)
    t.tool("new_record", "ACT", "--title", "調査", "--type", "desk-research")
    t.tool("text_ledger", "init", ACT)
    d = t.wiki(f"studies/{ACT}")
    texts, scenes = [], []
    for i in range(1, n + 1):
        texts.append(dict(blank("texts"), 文章ID=f"A{i}", 素材="二次情報", 書き手=f"著者{i}", 題名="題", URL="https://example.com", 取得の根拠="CC BY",
                          順番=str(i), 選び方="固定", 状態="読了", 区分="甲" if i % 2 else "乙"))
        scenes.append(dict(blank("scenes"), 場面ID=f"A{i}-1", 文章ID=f"A{i}", 場面="復旧", 主体="当番",
                           **{"行動（引用）": f"We rolled back the deploy {i}."}, 解釈="戻した", 印="戻す", 証拠種別="二次"))
        (d / "texts" / f"A{i}.txt").write_text(
            f"# Title\n\nWe **rolled back** the\n[deploy](https://example.com/x) {i}. It’s fine.\n", encoding="utf-8")
    themes = [dict(blank("themes"), テーマID="T01", 仮説タイプ="状況・行動仮説", 種別="観測", テーマ="まず戻す", 根拠="A1-1 A2-1 A3-1",
                   反証例="探したが無し", 判定="残す")]
    save(d, texts=texts, scenes=scenes, themes=themes)
    return t, d


def blank(name):
    return {c: "" for c in text_ledger.COLUMNS[name]}


def save(d, **tables):
    for name, rows in tables.items():
        with (d / f"{name}.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=text_ledger.COLUMNS[name])
            w.writeheader()
            w.writerows(rows)


def load(d, name):
    with (d / f"{name}.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


class CheckTest(unittest.TestCase):
    def edit(self, table, index, **values):
        """1セルだけ書き換えた台帳の check 結果を返す。"""
        with tempfile.TemporaryDirectory() as tmp:
            t, d = study(tmp)
            rows = load(d, table)
            rows[index].update(values)
            save(d, **{table: rows})
            return t.tool("text_ledger", "check", ACT, check=False)

    def test_clean_ledger_passes_but_strict_reports_remaining(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, _ = study(tmp)
            r = t.tool("text_ledger", "check", ACT)
            self.assertIn("引用 3 か所が本文と一致", r.stdout)   # 改行・強調・リンク・引用符の違いは無視する
            self.assertIn("[残り] 人の判定が 0 件", r.stdout)
            self.assertEqual(t.tool("text_ledger", "check", ACT, "--strict", check=False).returncode, 1)
            self.assertEqual(t.errors(), [])                     # studies/ があっても hwlint は通る

    def test_altered_quote_is_error(self):
        r = self.edit("scenes", 0, **{"困りごと（引用）": "We rolled back the wrong deploy"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("A1-1: 困りごと（引用） が本文に無い", r.stdout)

    def test_article_cannot_claim_observed_behaviour(self):
        self.assertIn("証拠種別 '行動' は 二次 のどれか", self.edit("scenes", 0, 証拠種別="行動").stdout)

    def test_scene_may_lack_action_but_not_every_quote(self):
        quote = "It's fine."
        self.assertEqual(self.edit("scenes", 0, **{"行動（引用）": "", "困りごと（引用）": quote}).returncode, 0)
        self.assertIn("引用が一つも無い", self.edit("scenes", 0, **{"行動（引用）": ""}).stdout)

    def test_same_author_is_noted(self):
        out = self.edit("texts", 0, 書き手="著者2").stdout
        self.assertIn("支持 2・反証例 0（人）→ 目安は判断保留", out)

    def test_person_in_the_scene_outranks_the_writer(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = study(tmp)
            texts, scenes = load(d, "texts"), load(d, "scenes")
            for i, (row, s) in enumerate(zip(texts, scenes)):
                row["書き手"], s["対象者"] = "同じ記者", f"店{i}"
            save(d, texts=texts, scenes=scenes)
            self.assertIn("支持 3・反証例 0（人）→ 目安は支持", t.tool("text_ledger", "check", ACT).stdout)

    def test_guess_needs_falsifier(self):
        self.assertIn("推測が外れる条件が無い", self.edit("scenes", 0, **{"理由（推測）": "疲れている"}).stdout)

    def test_theme_needs_three_distinct_texts(self):
        self.assertIn("文章が 1 件（3 件に足りない", self.edit("themes", 0, 根拠="A1-1").stdout)
        self.assertEqual(self.edit("themes", 0, 根拠="A1-1", 判定="保留").returncode, 0)

    def test_theme_needs_counterexample_field(self):
        self.assertIn("反証例が空", self.edit("themes", 0, 反証例="").stdout)

    def test_access_basis_exclusion_reason_and_order(self):
        self.assertIn("取得の根拠が無い", self.edit("texts", 0, 取得の根拠="").stdout)
        self.assertIn("除外の理由が無い", self.edit("texts", 0, 状態="除外").stdout)
        self.assertIn("固定した順番を飛ばしている: A1", self.edit("texts", 0, 状態="未読").stdout)

    def test_missing_body_is_remaining_not_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = study(tmp)
            (d / "texts" / "A1.txt").unlink()
            self.assertIn("引用 1 か所を照合できていない", t.tool("text_ledger", "check", ACT).stdout)

    def test_recommendation_rests_on_kept_themes(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = study(tmp)
            themes = load(d, "themes")
            themes.append(dict(blank("themes"), テーマID="R01", 仮説タイプ="ソリューション仮説", 種別="提言", テーマ="戻す手順を先に作る",
                               根拠="T01", 判定="残す"))
            save(d, themes=themes)
            t.tool("text_ledger", "check", ACT)
            themes[0]["判定"] = "保留"
            save(d, themes=themes)
            r = t.tool("text_ledger", "check", ACT, check=False)
            self.assertIn("根拠のテーマ T01 が「保留」なのに", r.stdout)

    def test_confidence_from_study_is_capped(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = study(tmp)
            t.tool("new_record", "H", "--title", "h", "--type", "課題仮説", "--source", ACT,
                   "--confidence", "4", "--reason", "〈二次〉3件")
            themes = load(d, "themes")
            themes[0]["仮説ID"] = "DEMO-H-001"
            save(d, themes=themes)
            t.tool("text_ledger", "check", ACT)
            up = ("apply_update", "--source", ACT, "--summary", "s", "--update", "DEMO-H-001")
            r = t.tool(*up, "7", "検証済み", "〈行動〉記事3件", check=False)
            self.assertIn("確信度 7 には上げられない（T01 で上げてよいのは 4 まで。二次情報だけ）", r.stderr)
            t.tool(*up, "2", "検証中", "〈二次〉反証例が多い")      # 下げるのは常に許す
            themes[0]["仮説ID"] = ""
            save(d, themes=themes)
            self.assertIn("「仮説ID」に無い", t.tool(*up, "3", "検証中", "〈二次〉x", check=False).stderr)

    def test_new_hypothesis_starts_low(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = study(tmp)
            new = ("new_record", "H", "--title", "h", "--type", "課題仮説", "--source", ACT, "--status", "検証中")
            r = t.tool(*new, "--confidence", "6", "--reason", "〈行動〉3名", check=False)
            self.assertIn("初めの確信度は 4 まで", r.stderr)
            t.tool(*new, "--confidence", "4", "--reason", "〈二次〉3件")
            path = t.wiki("hypotheses/DEMO-H-001.md")     # ツールを通さない書き換えも check が見つける
            path.write_text(path.read_text(encoding="utf-8").replace("| 4 | 検証中 |", "| 6 | 検証中 |"), encoding="utf-8")
            themes = load(d, "themes")
            themes[0]["仮説ID"] = "DEMO-H-001"
            save(d, themes=themes)
            self.assertIn("初めの確信度が 6（T01 からは 4 まで", t.tool("text_ledger", "check", ACT, check=False).stdout)

    def test_unquoted_comma_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = study(tmp)
            with (d / "themes.csv").open("a", encoding="utf-8") as f:
                f.write("T02,課題仮説,観測,a,b,c,d,e,残す,x,余分\n")
            r = t.tool("text_ledger", "check", ACT, check=False)
            self.assertEqual(r.returncode, 2)
            self.assertIn("列の数が見出しと合わない", r.stderr)


class InterviewTest(unittest.TestCase):
    """一次情報（インタビューなど）: 証拠の階梯と対象者の人数で、確信度の上限が決まる。"""

    def interviews(self, tmp, evidence, speakers=("ア", "イ", "ウ"), **scene):
        t, d = study(tmp)
        texts, scenes = load(d, "texts"), load(d, "scenes")
        for i, (row, s) in enumerate(zip(texts, scenes), 1):
            row.update(素材="一次情報", 書き手=speakers[i - 1], URL=f"sources/i{i}.md", 取得の根拠="本人の同意")
            s.update({"行動（引用）": f"毎週{i}時間かけて転記しています", "証拠種別": evidence}, **scene)
            (t.wiki().parent / "sources" / f"i{i}.md").write_text(
                f"聞き手: 転記は面倒ですよね\n\n対象者: 毎週{i}時間かけて転記しています。\n", encoding="utf-8")
        save(d, texts=texts, scenes=scenes)
        return t, d

    def raise_to(self, evidence, conf, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = self.interviews(tmp, evidence, **kw)
            t.tool("new_record", "H", "--title", "h", "--type", "課題仮説", "--source", ACT)
            themes = load(d, "themes")
            themes[0]["仮説ID"] = "DEMO-H-001"
            save(d, themes=themes)
            r = t.tool("apply_update", "--source", ACT, "--summary", "s", "--update", "DEMO-H-001", str(conf),
                       "検証中", "〈行動〉3名", check=False)
            if r.returncode == 0:
                t.tool("text_ledger", "check", ACT)
            return r

    def test_ceiling_follows_the_evidence_ladder(self):
        for evidence, limit in (("発言", 4), ("自認", 6), ("実コスト", 8), ("行動", 8)):
            with self.subTest(evidence):
                self.assertEqual(self.raise_to(evidence, limit if limit < 8 else 7).returncode, 0)
                if limit < 7:
                    r = self.raise_to(evidence, 7)
                    self.assertIn(f"上げてよいのは {limit} まで", r.stderr)
                    self.assertEqual(r.returncode, 2)

    def add_people(self, d, n):
        """根拠の3人のほかに、別の対象者の場面を n 件足す（A4-1, A5-1 …）。"""
        texts, scenes = load(d, "texts"), load(d, "scenes")
        for i in range(4, 4 + n):
            texts.append(dict(texts[0], 文章ID=f"A{i}", 書き手=f"別{i}", 順番=str(i)))
            scenes.append(dict(scenes[0], 場面ID=f"A{i}-1", 文章ID=f"A{i}"))
        save(d, texts=texts, scenes=scenes)

    def existing_hypothesis(self, t):
        """この調査の前からある仮説を1つ作る（確信度 3）。"""
        t.tool("new_record", "H", "--title", "h", "--type", "課題仮説", "--status", "検証中",
               "--confidence", "3", "--reason", "〈二次〉x")
        return "DEMO-H-001"

    def weigh(self, t, d, **values):
        themes = load(d, "themes")
        themes[0].update(values)
        save(d, themes=themes)
        r = t.tool("text_ledger", "check", ACT, check=False)
        return r.stdout

    def test_verdict_needs_three_people_and_twice_the_other_side(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = self.interviews(tmp, "行動")
            self.add_people(d, 6)
            self.weigh(t, d, 仮説ID=self.existing_hypothesis(t))
            self.assertIn("支持 3・反証例 1（人）→ 目安は支持。上げるなら 6 が目安。確信度の上限 8", self.weigh(t, d, 反証例="A4-1"))
            self.assertIn("目安は判断保留。据え置くのが目安（対話で承認を得れば 5 まで）。確信度の上限 5", self.weigh(t, d, 反証例="A4-1 A5-1"))
            self.assertIn("支持 3・反証例 6（人）→ 目安は反証",
                          self.weigh(t, d, 反証例="A4-1 A5-1 A6-1 A7-1 A8-1 A9-1"))
            self.assertIn("上げるなら 7 が目安。確信度の上限 8",
                          self.weigh(t, d, 根拠="A1-1 A2-1 A3-1 A4-1 A5-1", 反証例="探したが無し"))
            self.assertIn("場面ID だけを書く", self.weigh(t, d, 根拠="A1-1 A2-1 A3-1", 反証例="A4-1 は困っていない"))
            self.assertIn("根拠と反証例の両方にある", self.weigh(t, d, 反証例="A1-1"))

    def test_person_on_both_sides_counts_for_neither(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = self.interviews(tmp, "行動")
            scenes = load(d, "scenes")
            save(d, scenes=scenes + [dict(scenes[0], 場面ID="A1-2")])
            self.assertIn("支持 2・反証例 0・両方 1（ア）", self.weigh(t, d, 反証例="A1-2"))

    def test_pending_theme_cannot_raise_but_can_lower(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = self.interviews(tmp, "行動")
            self.existing_hypothesis(t)
            act = t.wiki(f"activities/{ACT}.md")
            act.write_text(re.sub(r"^hypotheses:.*$", "hypotheses: [DEMO-H-001]", act.read_text(encoding="utf-8"), flags=re.M)
                           + "\n[[DEMO-H-001]]\n", encoding="utf-8")
            self.assertIn("テーマが「保留」なので確信度は上げられない", self.weigh(t, d, 判定="保留", 仮説ID="DEMO-H-001"))
            up = ("apply_update", "--source", ACT, "--summary", "s", "--update", "DEMO-H-001")
            self.assertEqual(t.tool(*up, "4", "検証中", "〈自認〉x", check=False).returncode, 2)
            t.tool(*up, "2", "検証中", "〈自認〉反証例が多い")

    def test_guess_from_pending_theme_stays_low(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = self.interviews(tmp, "行動")
            for conf in ("2", "3"):
                t.tool("new_record", "H", "--title", "h", "--type", "課題仮説", "--source", ACT,
                       "--status", "未検証", "--confidence", conf, "--reason", "〈行動〉1名")
            self.assertNotIn("初めの確信度が", self.weigh(t, d, 判定="保留", 仮説ID="DEMO-H-001"))
            self.assertIn("初めの確信度が 3（T01 からは 2 まで", self.weigh(t, d, 仮説ID="DEMO-H-002"))

    def test_refuted_theme_may_rest_on_counterexamples(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = self.interviews(tmp, "行動")
            self.add_people(d, 3)
            out = self.weigh(t, d, 根拠="A1-1", 反証例="A4-1 A5-1 A6-1")
            self.assertIn("目安は反証", out)
            self.assertNotIn("足りないので", out)

    def test_peek_shows_no_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, _ = study(tmp)
            src = t.wiki("..") / "sources"
            (src / "a.md").write_text("架空の記録\n実施日: 2026年3月9日\nアキ: 秘密の話\n", encoding="utf-8")
            (src / "b.md").write_text("2026-02-01\n", encoding="utf-8")
            out = t.tool("text_ledger", "peek").stdout
            self.assertIn("2 件。出てくる最後の日付 2026-03-09。架空・シミュレーションと書かれたもの 1 件", out)
            self.assertNotIn("秘密", out)

    def test_self_review_stays_on_the_todo_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = study(tmp)
            (d / f"{ACT}-review.md").write_text("独立した点検ではない\n", encoding="utf-8")
            self.assertIn("は自己点検", t.tool("text_ledger", "check", ACT).stdout)

    def test_market_is_counted_by_organisation(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = self.interviews(tmp, "行動")
            self.assertIn("所属が空: A1 A2 A3", self.weigh(t, d, 仮説タイプ="市場スケール仮説"))
            texts = load(d, "texts")
            for row in texts:
                row["所属"] = "同じ会社"
            save(d, texts=texts)
            self.assertIn("支持 1・反証例 0（所属）→ 目安は判断保留", self.weigh(t, d, 仮説タイプ="市場スケール仮説"))

    def test_same_speaker_counts_once(self):
        self.assertIn("上げてよいのは 4 まで", self.raise_to("行動", 6, speakers=("ア", "ア", "イ")).stderr)

    def test_interviewer_words_are_not_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = self.interviews(tmp, "自認", **{"困りごと（引用）": "転記は面倒ですよね"})
            self.assertIn("対象者の言葉に無い", t.tool("text_ledger", "check", ACT, check=False).stdout)

    def test_evidence_tag_must_fit_the_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, _ = self.interviews(tmp, "二次")
            self.assertIn("証拠種別 '二次' は 発言", t.tool("text_ledger", "check", ACT, check=False).stdout)

    def test_articles_and_interviews_are_not_added_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = self.interviews(tmp, "行動")
            texts, scenes = load(d, "texts"), load(d, "scenes")
            texts[0]["素材"], scenes[0]["証拠種別"] = "二次情報", "二次"
            save(d, texts=texts, scenes=scenes)
            self.assertIn("支持 2・反証例 0（人。二次情報 1 件は人数に入れていない）", t.tool("text_ledger", "check", ACT).stdout)


class OrderCountAgreeTest(unittest.TestCase):
    def test_order_is_reproducible_and_never_reshuffles(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = study(tmp)
            rows = [dict(blank("texts"), 文章ID=f"B{i}") for i in range(8)]
            save(d, texts=rows)
            t.tool("text_ledger", "order", ACT, "--seed", "7")
            first = {r["文章ID"]: r["順番"] for r in load(d, "texts")}
            save(d, texts=list(reversed(rows)))
            t.tool("text_ledger", "order", ACT, "--seed", "7")
            self.assertEqual({r["文章ID"]: r["順番"] for r in load(d, "texts")}, first)
            save(d, texts=load(d, "texts") + [dict(blank("texts"), 文章ID="C1")])
            t.tool("text_ledger", "order", ACT, "--seed", "9")
            after = {r["文章ID"]: r for r in load(d, "texts")}
            self.assertEqual({k: after[k]["順番"] for k in first}, first)
            self.assertEqual((after["C1"]["順番"], after["C1"]["選び方"]), ("9", "追加"))

    def test_count_separates_fixed_and_added(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = study(tmp)
            texts = load(d, "texts")
            texts[2]["選び方"] = "追加"
            save(d, texts=texts)
            out = t.tool("text_ledger", "count", ACT).stdout
            self.assertIn("| 固定 | 全体 | 戻す | 2 | 2 |", out)
            self.assertIn("| 追加 | 全体 | 戻す | 1 | 1 |", out)
            self.assertIn("| 固定 | 甲 | 戻す | 1 | 1 |", t.tool("text_ledger", "count", ACT, "--group", "区分").stdout)

    def test_agree(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, d = study(tmp)
            (d / "second.csv").write_text("場面ID,印\nA1-1,戻す\nA2-1,直す\n", encoding="utf-8")
            out = t.tool("text_ledger", "agree", ACT).stdout
            self.assertIn("二度読み 2 場面のうち、印がすべて一致したのは 1 場面", out)
            self.assertIn("A2-1: 1回目 戻す / 2回目 直す", out)

    def test_init_refuses_overwrite_and_unknown_act(self):
        with tempfile.TemporaryDirectory() as tmp:
            t, _ = study(tmp)
            self.assertEqual(t.tool("text_ledger", "init", ACT, check=False).returncode, 2)
            self.assertEqual(t.tool("text_ledger", "init", "DEMO-ACT-009", check=False).returncode, 2)


if __name__ == "__main__":
    unittest.main()
