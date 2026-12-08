"""从实际成稿切出盲读材料，保留相邻章节的接缝。"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from manuscript import article_chapters


def reader_text(lines):
    """保留正文和中文引语，去掉链接目标、图片标记及独立的英文引语。"""
    paragraphs = re.split(r"\n\s*\n", "\n".join(lines).strip())
    result = []
    for paragraph in paragraphs:
        kept = []
        for line in paragraph.splitlines():
            if line.startswith("![") or line.strip() == "---":
                continue
            if line.startswith(">") and not re.search(r"[\u3400-\u9fff]", line):
                continue
            kept.append(re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line))
        if kept:
            result.append("\n".join(kept))
    return result


def reader_packets(lines):
    chapters = article_chapters(lines)
    if not chapters:
        raise ValueError("成稿里没有可识别的正文章标题")
    packets = []
    for index, (start, _, _, end) in enumerate(chapters):
        if index == 0:
            previous = reader_text(lines[:start])
            label = "成稿导语"
        else:
            previous_start, _, _, previous_end = chapters[index - 1]
            previous = reader_text(lines[previous_start:previous_end])[-2:]
            label = "上一章最后两段"
        following = []
        if index + 1 < len(chapters):
            next_start, _, _, next_end = chapters[index + 1]
            following = reader_text(lines[next_start:next_end])[:3]
        parts = []
        if previous:
            parts.extend([f"【{label}】", *previous])
        parts.extend(["【本章】", *reader_text(lines[start:end])])
        if following:
            parts.extend(["【下一章开头】", *following])
        packets.append({"id": f"{index + 1:02}", "text": "\n\n".join(parts)})
    return packets


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    article = Path(sys.argv[1]).read_text(encoding="utf-8-sig")
    print(json.dumps(reader_packets(article.splitlines()), ensure_ascii=False))
