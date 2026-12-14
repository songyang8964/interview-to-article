from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from lint_zh import lint

ARTICLE = '''# 标题

这不是一场普通的访谈，而是一次交锋。

> 这不是钱的问题，而是人的问题。
> It is not about money, it is about people at all.
> —— 蒂尔

## 一、这不是技术问题，而是组织问题

蒂尔说，这不是钱的问题，而是人的问题。他认为这一点至关重要。

【编者注：这不是新话题，而是老话题。】

罗根说："数据显示，没有人搬走。"

## 二、加州为何没垮，以及什么让搬家变难

如果非要等严谨的研究证明它过热，就来不及了。

## 三、税率、人口与州政府的收入之间的关系

正文。

## 结尾

这不是终点，而是起点。未来可期。

## 文末附注

这不是原话，而是整理时的说明。
'''


def run(text):
    with TemporaryDirectory() as folder:
        path = Path(folder) / 'a.md'
        path.write_text(text, encoding='utf-8')
        issues, _ = lint(path)
    return issues


class EditorOnlyPatternTests(unittest.TestCase):
    def setUp(self):
        self.issues = run(ARTICLE)

    def lines(self, rule):
        return sorted(x['line'] for x in self.issues if x['rule'] == rule)

    def test_not_a_but_b_flags_only_editor_written_text(self):
        # 开头、小标题、编者注、"结尾"一节报；金句块、受访者正文、文末附注不报
        self.assertEqual(self.lines('"不是A而是B"'), [3, 9, 13, 27])

    def test_borrowed_rules_are_warnings(self):
        borrowed = {'"不是A而是B"', '空洞大词', '无来源说法', '无来源说法（引语内）', '套路结尾'}
        found = [x for x in self.issues if x['rule'] in borrowed]
        self.assertTrue(found)
        self.assertTrue(all(x['level'] == 'WARN' for x in found))

    def test_vague_emphasis_unsourced_claims_and_stock_endings(self):
        self.assertEqual(self.lines('空洞大词'), [11])
        self.assertEqual(self.lines('无来源说法（引语内）'), [15])
        self.assertEqual(self.lines('套路结尾'), [27])

    def test_hypothetical_research_is_not_an_unsourced_claim(self):
        self.assertEqual(self.lines('无来源说法'), [])


class EndingSectionTests(unittest.TestCase):
    def not_a_but_b(self, text):
        return [x['line'] for x in run(text) if x['rule'] == '"不是A而是B"']

    def test_chapter_title_mentioning_ending_is_not_the_ending(self):
        text = '## 一、他把结尾留给了家人\n\n蒂尔说，这不是钱的问题，而是人的问题。\n'
        self.assertEqual(self.not_a_but_b(text), [])

    def test_ending_heading_with_subtitle_is_the_ending(self):
        text = '## 一、加州为何没垮，以及搬家为何变难\n\n正文。\n\n## 结尾：访谈落在哪里\n\n这不是终点，而是起点。\n'
        self.assertEqual(self.not_a_but_b(text), [7])


if __name__ == '__main__':
    unittest.main()
