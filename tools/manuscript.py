"""识别 Markdown 正文的实际章标题。"""
import re

HEADING = re.compile(r'^(#{2,6})\s+(.+?)\s*#*\s*$')
NUMBERED = re.compile(r'^(?:第\s*[一二三四五六七八九十百零〇\d]+\s*章(?:\s|$)|[一二三四五六七八九十百零〇\d]+[、.．]\s*)')
APPENDIX = re.compile(r'^(?:文末附注|复核说明|资料说明|来源说明|参考资料|附录|写在最后)(?:\s|$)')


def article_chapters(lines):
    """返回 (行下标、层级、题目、正文结束下标)，下标从 0 开始。"""
    headings = []
    fenced = False
    for index, line in enumerate(lines):
        if line.lstrip().startswith(('~~~', '\x60\x60\x60')):
            fenced = not fenced
        if not fenced and (match := HEADING.match(line)):
            headings.append((index, len(match[1]), match[2]))
    numbered = [head for head in headings if NUMBERED.match(head[2])]
    candidates = numbered or [head for head in headings if not APPENDIX.match(head[2])]
    level = min((level for _, level, _ in candidates), default=2)
    chapters = [head for head in candidates if head[1] == level]
    return [
        (i, depth, title, next((j for j, depth2, heading in headings if j > i and (depth2 <= depth or APPENDIX.match(heading))), len(lines)))
        for i, depth, title in chapters
    ]

