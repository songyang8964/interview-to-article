"""生成和核查交付稿的编辑验收记录。叙述判断由独立读者和编辑填写。"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from manuscript import article_chapters
from reader_packets import reader_packets
from verify_article import QUOTE_BLOCK, TRANSCRIPT_ROW, image_issues, quotation_requirements


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def compact(text):
    return " ".join(text.split())


def deliverables(article, facts, plan, transcript):
    text = article.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    packets = reader_packets(lines)
    chapters = {}
    quotes = {}
    for packet, (start, _, _, end) in zip(packets, article_chapters(lines), strict=True):
        chapter = packet["id"]
        chapters[chapter] = "\n".join(lines[start:end])
        for index, match in enumerate(QUOTE_BLOCK.finditer(chapters[chapter]), 1):
            quotes[f"{chapter}.{index}"] = match[0]
    stamps = {match[1] for line in transcript.splitlines() if (match := TRANSCRIPT_ROW.match(line))}
    inputs = {}
    for fact in facts:
        identifier = fact["id"]
        if identifier in inputs or fact["chapter"] not in chapters or fact["time"] not in stamps:
            raise ValueError(f"保留事实 {identifier} 重复、章号错误或时间戳不存在")
        if not fact["detail"].strip() or not fact["keep"] or any(not t.strip() for t in fact["keep"]):
            raise ValueError(f"保留事实 {identifier} 缺义项或成稿必须保留的文字")
        inputs[identifier] = fact
    if {r["chapter"] for r in inputs.values()} != set(chapters):
        raise ValueError("起草前的保留事实必须覆盖每章")
    images = {item["file"]: item for item in plan}
    if not images or len(images) != len(plan):
        raise ValueError("配图计划为空或文件名重复")
    return packets, chapters, quotes, inputs, images


def review_template(article, facts, plan, transcript):
    packets, _, quotes, inputs, images = deliverables(article, facts, plan, transcript)
    return {
        "article_sha256": digest(article.read_bytes()),
        "facts_sha256": digest(json.dumps(facts, sort_keys=True).encode()),
        "transcript_sha256": digest(transcript.encode()),
        "editor": "",
        "chapters": {
            p["id"]: {
                "packet_sha256": digest(p["text"].encode()), "reader": "",
                "retelling": "", "seam": "", "state": "", "open_issues": None,
            } for p in packets
        },
        "facts": {key: {"anchor": ""} for key in inputs},
        "quotes": {
            key: {"excerpt": "\n".join(block.splitlines()[:2]), "standalone": False,
                  "same_scope": False, "reason": ""}
            for key, block in quotes.items()
        },
        "images": {
            name: {"sha256": image.get("sha256"), "shot_group": "", "visible_detail": "",
                   "why_here": "", "compared": "", "same_view_difference": ""}
            for name, image in images.items()
        },
    }


def review_issues(article, facts, plan, transcript, review):
    expected = review_template(article, facts, plan, transcript)
    _, chapters, _, inputs, _ = deliverables(article, facts, plan, transcript)
    errors = []
    for key in ("article_sha256", "facts_sha256", "transcript_sha256"):
        if review.get(key) != expected[key]:
            errors.append(f"{key}：验收材料对应的是旧版本")
    editor = review.get("editor", "").strip()
    if not editor:
        errors.append("缺终稿编辑")
    for name in ("chapters", "facts", "quotes", "images"):
        rows = review.get(name)
        if not isinstance(rows, dict) or set(rows) != set(expected[name]):
            errors.append(f"{name}：验收条目缺失或有多余项")
            continue
        image_views = {}
        for key, row in rows.items():
            if not isinstance(row, dict):
                errors.append(f"{name}/{key}：验收记录无效")
                continue
            if name == "chapters":
                if (row.get("packet_sha256") != expected[name][key]["packet_sha256"]
                        or not row.get("reader", "").strip() or row["reader"].strip() == editor
                        or not row.get("retelling", "").strip() or not row.get("seam", "").strip()
                        or row.get("state") != "通过" or row.get("open_issues") != []):
                    errors.append(f"第 {key} 章：缺当前图文稿的独立复述、接缝复核或仍有卡点")
            elif name == "facts":
                fact = inputs[key]
                anchor = compact(row.get("anchor", ""))
                if (not anchor or anchor not in compact(chapters[fact["chapter"]])
                        or any(compact(term) not in anchor for term in fact["keep"])):
                    errors.append(f"事实 {key}（{fact['time']}）：未在成稿同一处找到保留的细节")
            elif name == "quotes":
                if (row.get("excerpt") != expected[name][key]["excerpt"]
                        or row.get("standalone") is not True or row.get("same_scope") is not True
                        or not row.get("reason", "").strip()):
                    errors.append(f"引语 {key}：缺独立可读、同义同范围和选句理由的复核")
            else:
                if (row.get("sha256") != expected[name][key]["sha256"] or any(
                    not row.get(k, "").strip() for k in ("shot_group", "visible_detail", "why_here", "compared")
                )):
                    errors.append(f"图片 {key}：缺目视细节、图文关系或同场镜头取舍说明")
                else:
                    group = row["shot_group"].strip().casefold()
                    image_views.setdefault(group, []).append((key, row))
        for group, views in image_views.items():
            if len(views) < 2:
                continue
            descriptions = {compact(row["visible_detail"]) for _, row in views}
            if len(descriptions) != len(views):
                errors.append(f"镜头组 {group} 存在重复的画面信息")
            for key, row in views[1:]:
                if not row.get("same_view_difference", "").strip():
                    errors.append(f"图片 {key}：同机位再次使用，缺独有画面信息")
    return errors


def quote_lock(lines, source, expected_chapters, max_quote_words, permission):
    """在起草前固定逐章引语及引用口径。格式规范化后再计算签名。"""
    errors, _ = quotation_requirements(lines, source, expected_chapters, max_quote_words)
    if errors:
        raise ValueError("\n[ERROR] ".join(errors))
    signatures = [
        [digest(compact(m[0]).encode()) for m in QUOTE_BLOCK.finditer("\n".join(lines[start + 1:end]))]
        for start, _, _, end in article_chapters(lines)
    ]
    return {
        "chapter_count": expected_chapters,
        "max_quote_words": max_quote_words,
        "permission": permission,
        "source_sha256": digest(source.encode()),
        "quote_signatures": signatures,
    }


def required(args, parser, *keys):
    missing = ["--" + key.replace("_", "-") for key in keys if not getattr(args, key)]
    if missing:
        parser.error(f"{args.mode} 需要 " + "、".join(missing))


def write_new(path, data):
    with path.open("x", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["lock-quotes", "prepare", "check"])
    parser.add_argument("article", type=Path)
    parser.add_argument("--facts", type=Path)
    parser.add_argument("--images", type=Path)
    parser.add_argument("--transcript", type=Path, required=True)
    parser.add_argument("--quote-transcript", type=Path, help="必要时为同一来源提供细到引语起点的逐字稿")
    parser.add_argument("--review", type=Path)
    parser.add_argument("--quote-lock", type=Path)
    parser.add_argument("--expected-chapters", type=int)
    parser.add_argument("--coverage", nargs="+", help="已完成的覆盖表，可以使用通配符")
    permissions = parser.add_mutually_exclusive_group()
    permissions.add_argument("--max-quote-words", type=int, help="本篇可逐字摘录的英文总词数")
    permissions.add_argument("--quote-permission", help="摘录不限词数的实际依据，例如作者提供的授权文件")
    args = parser.parse_args()
    for label, value in (("expected-chapters", args.expected_chapters), ("max-quote-words", args.max_quote_words)):
        if value is not None and value < 1:
            parser.error(f"--{label} 须为正整数")
    if args.mode == "lock-quotes":
        required(args, parser, "quote_lock", "expected_chapters")
        if not args.max_quote_words and not (args.quote_permission or "").strip():
            parser.error("先记录 --max-quote-words 或 --quote-permission")
    else:
        if args.max_quote_words is not None or args.quote_permission is not None:
            parser.error("引用口径只在 lock-quotes 时设定，check 使用锁定记录")
        required(args, parser, "facts", "images", "review")
        if args.mode == "check":
            required(args, parser, "quote_lock", "coverage", "expected_chapters")
    try:
        source = args.transcript.read_text(encoding="utf-8-sig")
        quote_source = (args.quote_transcript or args.transcript).read_text(encoding="utf-8-sig")
        if args.mode == "lock-quotes":
            lock = quote_lock(args.article.read_text(encoding="utf-8-sig").splitlines(), quote_source,
                              args.expected_chapters, args.max_quote_words, args.quote_permission)
            write_new(args.quote_lock, lock)
            print("逐章引语已验证并锁定")
            return 0

        facts = read_json(args.facts)
        images = read_json(args.images)
        if args.mode == "prepare":
            write_new(args.review, review_template(args.article, facts, images, source))
            return 0

        lock = read_json(args.quote_lock)
        budget = lock["max_quote_words"]
        permission = lock["permission"]
        if (budget is None) == (permission is None) or (
            budget is None and (not isinstance(permission, str) or not permission.strip())
        ) or (budget is not None and (type(budget) is not int or budget < 1)):
            raise ValueError("起草前引语锁定缺少有效的引用口径")
        text = args.article.read_text(encoding="utf-8-sig")
        current = quote_lock(text.splitlines(), quote_source, args.expected_chapters, budget, permission)
        errors = review_issues(args.article, facts, images, source, read_json(args.review))
        if lock != current:
            errors.append("最终章数、引语内容或引语原稿已变化；请重新逐条核对并锁定")
        errors.extend(image_issues(args.article, text, images))
        if not errors:
            folder = Path(__file__).resolve().parent
            for name, arguments in (
                ("lint_zh.py", [args.article, "--full"]),
                ("coverage.py", [args.transcript, *args.coverage, "--article", args.article]),
            ):
                result = subprocess.run([sys.executable, "-P", str(folder / name), *map(str, arguments)])
                if result.returncode:
                    errors.append(f"{name} 未通过")
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        errors = [str(error)]
    for error in errors:
        print(f"[ERROR] {error}")
    result_name = "引语前置验收" if args.mode == "lock-quotes" else "交付验收"
    print(f"{result_name} ERROR {len(errors)}")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
