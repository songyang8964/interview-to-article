"""生成和核查交付稿的编辑验收记录。叙述判断由独立读者和编辑填写。"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from manuscript import article_chapters
from reader_packets import reader_packets
from verify_article import QUOTE_BLOCK, TRANSCRIPT_ROW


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


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prepare", "check"])
    parser.add_argument("article", type=Path)
    parser.add_argument("--facts", type=Path, required=True)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--transcript", type=Path, required=True)
    parser.add_argument("--review", type=Path, required=True)
    args = parser.parse_args()
    try:
        facts = read_json(args.facts)
        images = read_json(args.images)
        source = args.transcript.read_text(encoding="utf-8-sig")
        if args.mode == "prepare":
            output = review_template(args.article, facts, images, source)
            with args.review.open("x", encoding="utf-8") as handle:
                json.dump(output, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            return 0
        errors = review_issues(args.article, facts, images, source, read_json(args.review))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        errors = [str(error)]
    for error in errors:
        print(f"[ERROR] {error}")
    print(f"编辑验收 ERROR {len(errors)}")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
