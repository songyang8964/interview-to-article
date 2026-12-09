"""在交付的 Markdown 上核验逐字金句和实际引用的原片文件。"""
import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from manuscript import article_chapters

STAMP = r'\d{2}:\d{2}:\d{2}'
TRANSCRIPT_ROW = re.compile(r'^\[(' + STAMP + r')\]\s+(.+)$')
MIN_QUOTE_WORDS = 5
QUOTE_BLOCK = re.compile(r'(?m)^> .+(?:\n> .+)*')
IMAGE = re.compile(r'^!\[(.*?)\]\(<?([^<>\n]+?)>?\)\s*$', re.M)
SOURCE_HEADER = re.compile(r'^- 链接[：:]\s*(https://\S+)\s*$', re.M)
ARTICLE_SOURCE = re.compile(r'\[观看(?: YouTube )?原片\]\((https://[^)]+)\)')


def words(text):
    return ' '.join(re.findall(r"\w+(?:['’]\w+)*", text.casefold().replace('’', "'")))


def timestamp_seconds(stamp):
    hours, minutes, seconds = map(int, stamp.split(':'))
    return hours * 3600 + minutes * 60 + seconds


def youtube_video(url):
    parsed = urlparse(url)
    if parsed.scheme != 'https':
        return None
    if parsed.hostname == 'youtu.be':
        match = re.fullmatch(r'/([A-Za-z0-9_-]+)', parsed.path)
    elif parsed.hostname in {'youtube.com', 'www.youtube.com', 'm.youtube.com'}:
        if parsed.path == '/watch':
            ids = parse_qs(parsed.query).get('v', [])
            return ids[0] if len(ids) == 1 and re.fullmatch(r'[A-Za-z0-9_-]+', ids[0]) else None
        match = re.fullmatch(r'/(?:live|shorts|embed)/([A-Za-z0-9_-]+)', parsed.path)
    else:
        return None
    return match[1] if match else None


def quote_issues(lines, transcript):
    source = defaultdict(list)
    transcript_header = re.split(r'(?m)^##\s|^\[\d{2}:\d{2}:\d{2}\]', transcript, maxsplit=1)[0]
    source_link = SOURCE_HEADER.search(transcript_header)
    source_video = youtube_video(source_link[1]) if source_link else None
    for line in transcript.splitlines():
        if match := TRANSCRIPT_ROW.match(line):
            source[match[1]].append(words(match[2]))
    chapters = article_chapters(lines)
    errors = []
    if chapters:
        opening = '\n'.join(lines[:chapters[0][0]])
        article_link = ARTICLE_SOURCE.search(opening)
        article_video = youtube_video(article_link[1]) if article_link else None
        if source_video and article_video and source_video != article_video:
            errors.append('正文开头的原片链接与逐字稿来源不一致')
        source_video = source_video or article_video
    verified = 0
    used_excerpts = {}
    if not chapters:
        errors.append('找不到正文章标题')
    for first, _, title, last in chapters:
        count = 0
        for block in QUOTE_BLOCK.finditer('\n'.join(lines[first + 1:last])):
            parts = [line[2:].strip() for line in block[0].splitlines()]
            if len(parts) != 3 or not re.search(r'[\u3400-\u9fff]', parts[0]) or not parts[2].startswith('——'):
                errors.append(f'{title}：引语须依次给出中文、原文和署名来源')
                continue
            excerpt = words(parts[1])
            stamp = re.search(r'\[([^\]\n]*?(' + STAMP + r'))\]\((https?://[^)]+)\)', parts[2])
            if parts[1].startswith(('*', '_', '英文释义', '英文转述')) or not excerpt or excerpt == words(parts[0]):
                errors.append(f'{title}：引语第二行缺逐字原文')
                continue
            if len(excerpt.split()) < MIN_QUOTE_WORDS:
                errors.append(f'{title}：双语金句原文至少 {MIN_QUOTE_WORDS} 词；请选有完整意思的发言')
                continue
            if not stamp:
                errors.append(f'{title}：引语缺带时间戳的来源链接')
                continue
            offsets = parse_qs(urlparse(stamp[3]).query, keep_blank_values=True).get('t', [])
            offset = re.fullmatch(r'(\d+)s?', offsets[0]) if len(offsets) == 1 else None
            linked_video = youtube_video(stamp[3])
            if not linked_video or not offset or int(offset[1]) != timestamp_seconds(stamp[2]):
                errors.append(f'{title}：引语显示时间与视频跳转不一致（{stamp[2]}）')
                continue
            if source_video and linked_video != source_video:
                errors.append(f'{title}：引语链接未指向本期原片（{stamp[2]}）')
                continue
            if not any(f' {excerpt} ' in f' {row} ' for row in source[stamp[2]]):
                errors.append(f'{title}：原文在 {stamp[2]} 的发言中无法逐字匹配')
                continue
            if excerpt in used_excerpts:
                errors.append(f'{title}：与「{used_excerpts[excerpt]}」重复使用同一条英文原话（{stamp[2]}）')
                continue
            used_excerpts[excerpt] = title
            count += 1
        if not 1 <= count <= 2:
            errors.append(f'{title}：逐字双语金句 {count} 条，要求 1–2 条')
        verified += count
    return errors, verified


def image_issues(article, text, plan):
    errors = []
    paragraphs = text.split('\n\n')
    body_images = [(index, *match.groups()) for index, paragraph in enumerate(paragraphs)
                   for match in IMAGE.finditer(paragraph)]
    image_blocks = {index for index, _, _ in body_images}
    captions = {f"*{item['caption']}*" for item in plan if item.get('caption')}
    if not plan:
        return ['配图计划为空']
    if len({item['file'] for item in plan}) != len(plan):
        errors.append('配图计划包含重复文件名')
    for item in plan:
        file = item['file']
        matches = [(index, alt, url) for index, alt, url in body_images if Path(unquote(url)).name == file]
        if len(matches) != 1:
            errors.append(f'{file}：成稿图片出现 {len(matches)} 次，要求恰好一次')
            continue
        index, alt, url = matches[0]
        relative_path = Path(unquote(url))
        destination = article.parent / relative_path
        if relative_path.is_absolute() or not destination.is_file():
            errors.append(f'{file}：按成稿的相对路径找不到文件')
        elif not item.get('sha256') or hashlib.sha256(destination.read_bytes()).hexdigest() != item['sha256']:
            errors.append(f'{file}：成稿引用的图片和原片核对记录不一致')
        caption = item.get('caption', '')
        anchor = item.get('anchor', '').strip()
        clock = re.search(r'（原视频 (' + STAMP + r')）$', caption)
        frame_time = (item.get('load_source_frame') or {}).get('actual_ms')
        if (not alt or not caption or index + 1 >= len(paragraphs) or paragraphs[index + 1].strip() != f'*{caption}*'
                or not item.get('visual_check')):
            errors.append(f'{file}：缺替代文字、唯一图注或人工看片记录')
        if not clock or frame_time is None or timestamp_seconds(clock[1]) != frame_time // 1000:
            errors.append(f'{file}：图注时间与原帧时间不一致')
        anchors = [i for i, paragraph in enumerate(paragraphs)
                   if anchor and anchor in paragraph and i not in image_blocks and paragraph.strip() not in captions]
        if len(anchors) != 1:
            errors.append(f'{file}：成稿的配图锚点缺失或不唯一')
        else:
            anchor_index = anchors[0]
            first, last = sorted((anchor_index, index))
            between = range(first + 1, last)
            if ((index < anchor_index) != bool(item.get('before'))
                    or any(i not in image_blocks and paragraphs[i].strip() not in captions for i in between)):
                errors.append(f'{file}：图片没有贴在锚点段落的指定一侧')
    if len(body_images) != len(plan):
        errors.append(f'成稿有 {len(body_images)} 张图，配图计划有 {len(plan)} 项')
    return errors


def quotation_requirements(lines, transcript, expected_chapters=None, max_quote_words=None):
    errors, count = quote_issues(lines, transcript)
    chapters = article_chapters(lines)
    expected = expected_chapters if expected_chapters is not None else len(chapters)
    if len(chapters) != expected:
        errors.append(f'识别到 {len(chapters)} 章，提纲要求 {expected} 章')
    if max_quote_words is not None:
        minimum = expected * MIN_QUOTE_WORDS
        if minimum > max_quote_words:
            errors.append(f'{expected} 章至少需要 {minimum} 个英文原词，当前上限为 {max_quote_words}；金句要求无法同时达成')
        total = 0
        for first, _, _, last in chapters:
            for block in QUOTE_BLOCK.finditer('\n'.join(lines[first + 1:last])):
                parts = block[0].splitlines()
                if len(parts) == 3:
                    total += len(words(parts[1][2:]).split())
        if total > max_quote_words:
            errors.append(f'成稿用了 {total} 个英文原词，超过上限 {max_quote_words}')
    return errors, count


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('article', type=Path)
    parser.add_argument('--transcript', required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--images', type=Path, help='终稿验收用配图计划')
    mode.add_argument('--quotes-only', action='store_true', help='写作前只验收金句样稿')
    parser.add_argument('--expected-chapters', type=int, help='与提纲核对正文章数')
    parser.add_argument('--max-quote-words', type=int, help='本篇可逐字刊出的英文词数上限（如适用）')
    args = parser.parse_args()
    if args.max_quote_words is not None and args.max_quote_words < 1:
        parser.error('--max-quote-words 须为正整数')
    if args.expected_chapters is not None and args.expected_chapters < 1:
        parser.error('--expected-chapters 须为正整数')
    text = args.article.read_text(encoding='utf-8-sig')
    errors, count = quotation_requirements(text.splitlines(),
                                           args.transcript.read_text(encoding='utf-8-sig'),
                                           args.expected_chapters, args.max_quote_words)
    image_summary = ''
    if args.images is not None:
        plan = json.loads(args.images.read_text(encoding='utf-8-sig'))
        errors += image_issues(args.article, text, plan)
        image_summary = f'；计划配图 {len(plan)} 张'
    for error in errors:
        print(f'[ERROR] {error}')
    print(f'逐字匹配 {count} 条{image_summary}；ERROR {len(errors)}')
    return bool(errors)


if __name__ == '__main__':
    sys.exit(main())

