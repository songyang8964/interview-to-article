from hashlib import sha256
from pathlib import Path
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from manuscript import article_chapters
from reader_packets import reader_packets
from release_review import review_issues, review_template
from verify_article import image_issues, quote_issues

TALK = '[00:00:10] Maya: Curiosity comes before a quick answer.\n[00:00:20] Leo: Please check the result a second time.'
CITATION = '[原话 00:00:10](https://youtu.be/demo123?t=10s)'


def block(english='Curiosity comes before a quick answer.', citation=CITATION):
    return f'> 先要有好奇心。\n> {english}\n> —— 玛雅，{citation}'


class QuoteTests(unittest.TestCase):
    def test_short_source_quote_and_nested_chapter(self):
        lines = f'## 第一部 观察\n### 一、从问题出发\n\n{block()}\n\n## 文末附注\n'.splitlines()
        self.assertEqual(quote_issues(lines, TALK), ([], 1))

    def test_flat_article_with_one_unnumbered_chapter(self):
        lines = f'## 好奇心\n\n{block()}\n\n## 参考资料'.splitlines()
        self.assertEqual(quote_issues(lines, TALK), ([], 1))

    def test_paraphrases_do_not_pass_even_without_italics(self):
        for english in ('Curiosity ought to come before every answer.', '*Curiosity comes before a quick answer.*'):
            with self.subTest(english=english):
                errors, count = quote_issues(f'## 一、起点\n\n{block(english)}'.splitlines(), TALK)
                self.assertEqual(count, 0)
                self.assertTrue(errors)

    def test_quote_must_match_cited_time_and_link(self):
        for quote in (block('Please check the result a second time.'), block(citation=CITATION.replace('10s', '20s'))):
            with self.subTest(quote=quote):
                errors, count = quote_issues(f'## 一、起点\n\n{quote}'.splitlines(), TALK)
                self.assertEqual(count, 0)
                self.assertTrue(errors)

    def test_quote_must_link_to_the_same_video_as_transcript_or_article(self):
        draft = f'## 一、起点\n\n{block()}'
        other_video = 'https://www.youtube.com/watch?v=other123'
        for opening, transcript in (
            ('', f'# 节目\n\n- 链接：{other_video}\n\n## 逐字稿\n\n{TALK}'),
            (f'# 节目\n\n[观看 YouTube 原片]({other_video})\n\n', TALK),
        ):
            with self.subTest(opening=opening):
                errors, count = quote_issues((opening + draft).splitlines(), transcript)
                self.assertEqual(count, 0)
                self.assertTrue(any('未指向本期原片' in error for error in errors))

        source = f'# 节目\n\n- 链接：https://www.youtube.com/watch?v=demo123\n\n{TALK}'
        self.assertEqual(quote_issues(draft.splitlines(), source), ([], 1))

    def test_literal_label_is_not_a_gold_quote(self):
        lines = f'## 一、起点\n\n{block("a quick answer")}'.splitlines()
        errors, count = quote_issues(lines, TALK)
        self.assertEqual(count, 0)
        self.assertTrue(any("至少 5 词" in error for error in errors))

    def test_each_chapter_requires_one_or_two_verified_quotes(self):
        candidates = ('Curiosity comes before a quick answer.', 'Every answer deserves a second look.',
                      'We spoke with three people today.')
        transcript = '[00:00:10] Maya: ' + ' '.join(candidates)
        for selected in ((), candidates):
            lines = ('## 一、起点\n\n' + '\n\n'.join(map(block, selected))).splitlines()
            errors, count = quote_issues(lines, transcript)
            n = len(selected)
            self.assertEqual(count, n)
            self.assertIn(f'逐字双语金句 {n} 条', errors[-1])

    def test_repeated_source_quote_does_not_satisfy_another_chapter(self):
        repeat = block('CURIOSITY comes before a quick answer!', CITATION.replace('00:00:10', '00:00:20').replace('10s', '20s'))
        draft = f'## 一、起点\n\n{block()}\n\n## 二、继续\n\n{repeat}'
        transcript = TALK.splitlines()[0] + '\n[00:00:20] Maya: Curiosity comes before a quick answer.'
        errors, count = quote_issues(draft.splitlines(), transcript)
        self.assertEqual(count, 1)
        self.assertTrue(any('重复使用同一条英文原话' in issue for issue in errors))
        self.assertIn('二、继续：逐字双语金句 0 条', errors[-1])

    def test_four_parts_are_not_numbered_chapters(self):
        lines = [line for i in range(1, 5) for line in (f'## 第{i}部', f'### 第{i}章 题目', '正文')]
        self.assertEqual([row[2] for row in article_chapters(lines)], [f'第{i}章 题目' for i in range(1, 5)])


    def test_early_quote_check_rejects_missing_outline_chapter(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            draft, transcript = root / 'draft.md', root / 'transcript.md'
            draft.write_text(f'## 一、起点\n\n{block()}\n', encoding='utf-8')
            transcript.write_text(TALK, encoding='utf-8')
            runner = Path(__file__).resolve().parents[1] / 'tools' / 'verify_article.py'
            command = [sys.executable, '-P', str(runner), str(draft), '--transcript', str(transcript), '--quotes-only']
            complete = subprocess.run(command + ['--expected-chapters', '1'], capture_output=True, encoding='utf-8')
            self.assertEqual(complete.returncode, 0, complete.stdout)
            missing = subprocess.run(command + ['--expected-chapters', '2'], capture_output=True, encoding='utf-8')
            self.assertEqual(missing.returncode, 1, missing.stdout)
            self.assertIn('提纲要求 2 章', missing.stdout)
            limited = subprocess.run(command + ['--expected-chapters', '1', '--max-quote-words', '4'],
                                     capture_output=True, encoding='utf-8')
            self.assertEqual(limited.returncode, 1, limited.stdout)
            self.assertIn('当前上限为 4', limited.stdout)


class ReaderPacketTests(unittest.TestCase):
    def test_neighboring_chapters_and_ending_survive_without_source(self):
        lines = [
            "# 题", "", "给普通读者的导语。", "", "## 一、第一章", "",
            "上一章前段。", "", "上一章末段。", "", "## 二、第二章", "",
            "> 中文句子。", "> Original English quote.",
            "> —— [原话](https://example.com/)", "", "文章结尾。", "",
            "## 文末附注", "", "来源与材料。",
        ]
        first, second = reader_packets(lines)
        self.assertEqual([first["id"], second["id"]], ["01", "02"])
        self.assertIn("给普通读者的导语。", first["text"])
        self.assertIn("【下一章开头】", first["text"])
        self.assertIn("上一章末段。", second["text"])
        self.assertIn("文章结尾。", second["text"])
        self.assertNotIn("Original English quote.", second["text"])
        self.assertNotIn("https://example.com/", second["text"])
        self.assertNotIn("来源与材料。", second["text"])


class ImageTests(unittest.TestCase):
    def test_checks_actual_relative_file_caption_timestamp_and_position(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'assets').mkdir()
            image = root / 'assets' / 'frame.jpg'
            image.write_bytes(b'test frame')
            caption = '实验示意。（原视频 00:00:10）'
            plan = [{
                'file': 'frame.jpg', 'anchor': '观察结果。', 'caption': caption,
                'visual_check': '图中文字可读', 'load_source_frame': {'actual_ms': 10001},
                'sha256': sha256(b'test frame').hexdigest(),
            }]
            text = f'观察结果。\n\n![实验](assets/frame.jpg)\n\n*{caption}*'
            article = root / 'article.md'
            self.assertEqual(image_issues(article, text, plan), [])
            for broken in (text.replace('assets/', 'wrong/'), text.replace('观察结果。', '观察结果。\n\n隔了一段。'),
                           text.replace(caption, caption.replace('00:00:10', '00:00:20'))):
                self.assertTrue(image_issues(article, broken, plan))
            image.write_bytes(b'wrong frame')
            self.assertTrue(any('不一致' in err for err in image_issues(article, text, plan)))


class EditorialGateTests(unittest.TestCase):
    def test_blank_stale_and_repeated_shot_records_fail(self):
        with TemporaryDirectory() as folder:
            article = Path(folder) / "article.md"
            sentence = "玛雅在现场说，复查每年约需五百万元。"
            text = f"# 标题\n\n导语。\n\n## 一、现场\n\n{sentence}\n\n{block()}\n"
            article.write_text(text, encoding="utf-8")
            facts = [{"id": "cost", "chapter": "01", "time": "00:00:10",
                      "detail": "复查费用，保留人物、年度和数值",
                      "keep": ["玛雅", "每年", "五百万元"]}]
            images = [{"file": name, "sha256": sha256(name.encode()).hexdigest()}
                      for name in ("opening.jpg", "other.jpg")]
            review = review_template(article, facts, images, TALK)
            errors = review_issues(article, facts, images, TALK, review)
            self.assertTrue(any("独立复述" in error for error in errors))
            self.assertTrue(any("同义同范围" in error for error in errors))
            self.assertTrue(any("目视细节" in error for error in errors))

            review["editor"] = "编辑甲"
            reader = review["chapters"]["01"]
            reader.update(reader="读者乙", retelling="玛雅估算了年度复查成本。",
                          seam="导语后以现场的估算落地。", state="通过", open_issues=[])
            review["quotes"]["01.1"].update(
                standalone=True, same_scope=True, reason="完整说明了为什么先维持好奇心。")
            review["facts"]["cost"]["anchor"] = "复查每年约需五百万元。"
            for image, detail in zip(images, ["双方在桌前落座", "现场递交纸质记录"]):
                review["images"][image["file"]].update(
                    shot_group="访谈双人中景", visible_detail=detail,
                    why_here="展示该段所说的现场事件", compared="比较同段两帧")
            errors = review_issues(article, facts, images, TALK, review)
            self.assertTrue(any("同机位再次使用" in error for error in errors))
            self.assertTrue(any("事实 cost" in error for error in errors))
            review["facts"]["cost"]["anchor"] = sentence
            review["images"]["other.jpg"]["same_view_difference"] = "首次出现被递交的书面记录。"
            self.assertEqual(review_issues(article, facts, images, TALK, review), [])

            article.write_text(text.replace("导语。", "改过的导语。"), encoding="utf-8")
            errors = review_issues(article, facts, images, TALK, review)
            self.assertTrue(any("旧版本" in error for error in errors))
            self.assertTrue(any("独立复述" in error for error in errors))


class DeliveryTests(unittest.TestCase):
    def test_all_three_checks_run_on_the_same_assembled_article(self):
        tools = Path(__file__).resolve().parents[1] / 'tools'
        with TemporaryDirectory() as folder:
            root = Path(folder)
            materials = root / 'materials'
            chapters = materials / 'chapters'
            assets = root / 'story_assets'
            chapters.mkdir(parents=True)
            assets.mkdir()
            article = root / 'story.md'
            source = 'https://youtu.be/demo123'
            outline = '\n\n'.join((
                '# 问题从哪里来', f'[观看原片]({source})', '## 第一部 从一次观察说起',
                '### 一、先问清楚发生了什么', '玛雅看见新的现象，先把观察结果记了下来。', block(),
                '## 第二部 读懂结果', '### 二、拿实验检查自己的判断',
                '利奥复查了实验结果。', '> 核对结果。\n> Please check the result a second time.\n> —— 利奥，[原话 00:00:20](https://youtu.be/demo123?t=20s)',
            ))
            (chapters / '01.md').write_text(outline, encoding='utf-8')
            appendix = f'## 文末附注\n\n## 复核说明\n\n已核查。\n\n[观看原片]({source})'
            (materials / '文末附注.md').write_text(appendix, encoding='utf-8')
            transcript = materials / 'transcript.md'
            transcript.write_text(TALK, encoding='utf-8')
            coverage = materials / 'coverage.csv'
            coverage.write_text('时间戳,章节,处理,说明\n00:00:10,01,写入,\n00:00:20,02,写入,\n', encoding='utf-8')
            picture = assets / 'frame.jpg'
            picture.write_bytes(b'test frame')
            plan = materials / 'images.json'
            plan.write_text(json.dumps([{
                'file': picture.name, 'path': str(picture), 'anchor': '玛雅看见新的现象，先把观察结果记了下来。',
                'caption': '节目展示实验记录。（原视频 00:00:10）', 'alt': '实验记录示意',
                'visual_check': '文字清楚', 'load_source_frame': {'actual_ms': 10001},
                'sha256': sha256(picture.read_bytes()).hexdigest(),
            }], ensure_ascii=False), encoding='utf-8')

            def run(name, *args):
                result = subprocess.run([sys.executable, '-P', str(tools / name), *map(str, args)],
                                        env={**os.environ, 'PYTHONUTF8': '1'}, capture_output=True, encoding='utf-8')
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            run('merge.py', materials, article)
            # Simulate the emitted image block so all three verification gates can be
            # tested with the standard library on systems without Pillow or FFmpeg.
            text = article.read_text(encoding='utf-8').replace(
                '玛雅看见新的现象，先把观察结果记了下来。',
                '玛雅看见新的现象，先把观察结果记了下来。\n\n'
                '![实验记录示意](story_assets/frame.jpg)\n\n*节目展示实验记录。（原视频 00:00:10）*'
            )
            article.write_text(text, encoding='utf-8')
            run('lint_zh.py', article, '--full')
            run('coverage.py', transcript, coverage, '--article', article)
            run('verify_article.py', article, '--transcript', transcript, '--images', plan)
            facts_path, review_path, lock_path = (materials / name for name in ("facts.json", "review.json", "lock.json"))
            facts = [
                {"id": "observation", "chapter": "01", "time": "00:00:10", "detail": "记录观察", "keep": ["玛雅", "观察结果"]},
                {"id": "check", "chapter": "02", "time": "00:00:20", "detail": "利奥复查", "keep": ["利奥", "复查"]},
            ]
            facts_path.write_text(json.dumps(facts), encoding="utf-8")
            lock_args = ["lock-quotes", article, "--transcript", transcript, "--expected-chapters", "2", "--quote-lock", lock_path]
            gate_args = ["check", article, "--transcript", transcript, "--coverage", coverage, "--expected-chapters", "2",
                         "--facts", facts_path, "--images", plan, "--review", review_path, "--quote-lock", lock_path]

            def attempt(args):
                return subprocess.run([sys.executable, "-P", str(tools / "release_review.py"), *map(str, args)],
                                      capture_output=True, encoding="utf-8")

            refused = attempt(lock_args + ["--max-quote-words", "9"])
            self.assertEqual(refused.returncode, 1, refused.stdout)
            self.assertIn("金句要求无法同时达成", refused.stdout)
            self.assertFalse(lock_path.exists())
            run("release_review.py", *lock_args, "--max-quote-words", "20")

            def sign():
                review = review_template(article, facts, json.loads(plan.read_text(encoding="utf-8")), TALK)
                review["editor"] = "编辑"
                for row in review["chapters"].values():
                    row.update(reader="读者", retelling="两名研究者先记录再复查。", seam="从观察承接到复查。",
                               state="通过", open_issues=[])
                review["facts"]["observation"]["anchor"] = "玛雅看见新的现象，先把观察结果记了下来。"
                review["facts"]["check"]["anchor"] = "利奥复查了实验结果。"
                for row in review["quotes"].values():
                    row.update(standalone=True, same_scope=True, reason="完整说出研究步骤。")
                review["images"]["frame.jpg"].update(shot_group="桌面", visible_detail="实验记录",
                                                    why_here="展示记录步骤", compared="比远景看得清")
                review_path.write_text(json.dumps(review), encoding="utf-8")
                return review

            sign()
            run("release_review.py", *gate_args)

            article.write_text(text.replace(block(), ""), encoding="utf-8")
            self.assertFalse(sign()["quotes"].get("01.1"))
            refused = attempt(gate_args)
            self.assertEqual(refused.returncode, 1, refused.stdout)
            self.assertIn("逐字双语金句 0 条", refused.stdout)

            article.write_text(text.replace("先要有好奇心。", "先保留对问题的好奇。"), encoding="utf-8")
            sign()
            refused = attempt(gate_args)
            self.assertEqual(refused.returncode, 1, refused.stdout)
            self.assertIn("引语内容或引语原稿已变化", refused.stdout)



if __name__ == '__main__':
    unittest.main()

