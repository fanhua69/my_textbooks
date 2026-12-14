#!/usr/bin/env python3
import argparse
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from book_paths import (
    find_book_root,
    find_direct_section_entries,
    find_section_entries,
)
from check_chapter_links import (
    has_concrete_content_text,
    strip_generated_sections,
)
from index_paths import (
    index_filename,
    normalize_index_filenames,
    section_index_path,
)
from markdown_titles import (
    keep_chinese_slash_component,
    strip_english_from_markdown_headings,
    strip_english_parentheticals,
)


EXCLUDED_SECTION_TITLES = {
    "导航",
    "小节索引",
    "目录",
    "目录索引",
    "本节目录",
    "本章目录",
    "子目录",
    "子章节",
}


@dataclass
class SectionSpan:
    raw_title: str
    start_line: int
    end_line: int
    body: str
    heading_level: int = 2


def find_chapter_dir(root: Path, chapter_id: str) -> Path:
    book_root = find_book_root(root)
    matches = [
        path
        for path, kind in find_section_entries(root, chapter_id)
        if kind == "directory"
    ]
    if not matches:
        raise FileNotFoundError(
            f"错误: 在书籍根目录 '{book_root}' 下未找到以 '{chapter_id}_' 开头的章节目录"
        )

    if len(matches) > 1:
        print(f"提示: 找到多个匹配目录，默认使用第一个: {matches[0]}", file=sys.stderr)

    return matches[0]


def find_chapter_entry(root: Path, chapter_id: str) -> tuple[Path, str]:
    """Return the matched directory or Markdown file and its kind."""
    book_root = find_book_root(root)
    matches = find_section_entries(root, chapter_id)
    if not matches:
        raise FileNotFoundError(
            f"错误: 在书籍根目录 '{book_root}' 下未找到以 '{chapter_id}' 对应的章节目录或 Markdown 文件"
        )
    if len(matches) > 1:
        print(f"提示: 找到多个匹配项，默认使用第一个: {matches[0][0]}", file=sys.stderr)
    return matches[0]


def _strip_outer_emphasis(text: str) -> str:
    for marker in ("***", "___", "**", "__", "*", "_"):
        if text.startswith(marker) and text.endswith(marker):
            return text[len(marker) : -len(marker)].strip()
    return text


def clean_title(name: str) -> str:
    cleaned = name.strip()
    cleaned = _strip_outer_emphasis(cleaned)
    cleaned = re.sub(r"^\d+(?:[.．]\d+)+(?:[.．、])?\s*", "", cleaned)
    cleaned = _strip_outer_emphasis(cleaned)
    cleaned = re.sub(r"^\d+\\?[.．、]\s*", "", cleaned)
    cleaned = _strip_outer_emphasis(cleaned)
    cleaned = re.sub(r"^[零〇一二三四五六七八九十百千万两]+[.．、]\s*", "", cleaned)
    cleaned = strip_english_parentheticals(cleaned)
    cleaned = keep_chinese_slash_component(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def normalized_section_title(title: str) -> str:
    title = re.sub(
        r"^\s*\d+(?:[.．]\d+)*(?:[.．、])?(?=\s|$)\s*",
        "",
        title,
    )
    return clean_title(title)


def is_navigation_title(title: str) -> bool:
    cleaned = normalized_section_title(title)
    cleaned = re.sub(
        r"\s*[（(]\s*(?:navigation|导航)\s*[）)]\s*$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned.casefold() in {"导航", "navigation"}


def is_excluded_section_title(title: str) -> bool:
    return (
        clean_title(title) in EXCLUDED_SECTION_TITLES
        or is_navigation_title(title)
    )


def is_overview_title(title: str) -> bool:
    cleaned = normalized_section_title(title)
    cleaned = re.sub(
        r"\s*[（(]\s*(?:overview|概述)\s*[）)]\s*$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned.casefold() in {"概述", "overview"}


def is_summary_title(title: str) -> bool:
    cleaned = normalized_section_title(title)
    cleaned = re.sub(
        r"\s*[（(]\s*(?:summary|总结)\s*[）)]\s*$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned.casefold() in {"总结", "summary"}


def is_references_title(title: str) -> bool:
    cleaned = normalized_section_title(title)
    cleaned = re.sub(
        r"\s*[（(]\s*(?:references|参考资料)\s*[）)]\s*$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned.casefold() in {"参考资料", "references"}


def ensure_unique_span_titles(spans: list[SectionSpan]) -> list[SectionSpan]:
    """Avoid generating different subsections with the exact same title."""
    seen: dict[str, int] = {}
    for span in spans:
        title = span.raw_title
        count = seen.get(title, 0) + 1
        seen[title] = count
        if count > 1:
            span.raw_title = f"{title}（续 {count}）"
    return spans


def sanitize_dirname(name: str) -> str:
    base = clean_title(name)
    cleaned = re.sub(r'[\\/:*?"<>|]', " ", base)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def trim_utf8_bytes(text: str, max_bytes: int = 180) -> str:
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    return raw[:max_bytes].decode("utf-8", errors="ignore").rstrip()


def strip_trailing_navigation_section(content: str) -> str:
    lines = content.splitlines(keepends=True)
    headings: list[tuple[int, int, str]] = []
    in_code = False

    for index, line in enumerate(lines):
        stripped_line = line.rstrip("\r\n")
        if stripped_line.lstrip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        match = re.match(r"^\s*(#{1,6})\s+(.+)$", stripped_line)
        if match:
            headings.append(
                (index, len(match.group(1)), match.group(2).strip())
            )

    for heading_index, (line_index, level, title) in enumerate(
        headings
    ):
        if not is_navigation_title(title):
            continue
        if any(
            later_level <= level
            for _, later_level, _ in headings[heading_index + 1 :]
        ):
            continue
        prefix = "".join(lines[:line_index]).rstrip()
        return f"{prefix}\n" if prefix else ""

    return content


def split_sections_with_spans(content: str) -> list[SectionSpan]:
    """Split at the most appropriate heading level; keep the leading title/preamble."""
    lines = content.splitlines(keepends=True)
    headings: list[tuple[int, int, str]] = []
    first_h1: tuple[int, str] | None = None
    in_code = False

    for idx, line in enumerate(lines):
        stripped_line = line.rstrip("\r\n")
        if stripped_line.lstrip().startswith("```"):
            in_code = not in_code
            continue

        if not in_code:
            match = re.match(r"^\s*(#{1,6})\s+(.+)$", stripped_line)
            if match:
                heading_level = len(match.group(1))
                raw_title = match.group(2).strip()
                headings.append((idx, heading_level, raw_title))
                if heading_level == 1 and first_h1 is None:
                    first_h1 = (idx, raw_title)

    headings_to_remove: set[int] = set()
    for previous, current in zip(headings, headings[1:]):
        previous_idx, previous_level, previous_title = previous
        current_idx, current_level, current_title = current
        if previous_level != current_level or any(
            line.strip()
            for line in lines[previous_idx + 1 : current_idx]
        ):
            continue

        previous_has_chinese = bool(
            re.search(r"[\u3400-\u4dbf\u4e00-\u9fff]", previous_title)
        )
        current_has_chinese = bool(
            re.search(r"[\u3400-\u4dbf\u4e00-\u9fff]", current_title)
        )
        previous_has_english = bool(re.search(r"[A-Za-z]", previous_title))
        current_has_english = bool(re.search(r"[A-Za-z]", current_title))
        if previous_has_chinese and current_has_english and not current_has_chinese:
            headings_to_remove.add(current_idx)
        elif previous_has_english and not previous_has_chinese and current_has_chinese:
            headings_to_remove.add(previous_idx)

    headings = [
        heading for heading in headings if heading[0] not in headings_to_remove
    ]
    for idx in headings_to_remove:
        lines[idx] = lines[idx][len(lines[idx].rstrip("\r\n")) :]

    h1_sections = [
        heading
        for heading in headings
        if heading[1] == 1
        and (first_h1 is None or heading[0] != first_h1[0])
        and not is_excluded_section_title(heading[2])
    ]
    if len(h1_sections) > 1:
        heading_level = 1
    elif any(
        level == 2 and not is_excluded_section_title(title)
        for _, level, title in headings
    ):
        heading_level = 2
    elif any(
        level == 3 and not is_excluded_section_title(title)
        for _, level, title in headings
    ):
        heading_level = 3
    else:
        heading_level = None

    raw_spans: list[SectionSpan] = []
    section_headings = [
        (idx, title)
        for idx, level, title in headings
        if level == heading_level
        and (heading_level != 1 or first_h1 is None or idx != first_h1[0])
    ]
    for heading_idx, (start_line, raw_title) in enumerate(section_headings):
        end_line = (
            section_headings[heading_idx + 1][0]
            if heading_idx + 1 < len(section_headings)
            else len(lines)
        )
        raw_spans.append(
            SectionSpan(
                raw_title=raw_title,
                start_line=start_line,
                end_line=end_line,
                body="".join(lines[start_line:end_line]).strip(),
                heading_level=heading_level or 2,
            )
        )

    section_spans = [
        span
        for span in raw_spans
        if not is_excluded_section_title(span.raw_title)
    ]
    if section_spans:
        return ensure_unique_span_titles(section_spans)

    fallback_end = raw_spans[0].start_line if raw_spans else len(lines)
    if first_h1 is None:
        raw_title = "主体内容"
        body_lines = lines[:fallback_end]
    else:
        heading_line, raw_title = first_h1
        body_lines = lines[:fallback_end]
        if heading_line < fallback_end:
            body_lines = body_lines[:heading_line] + body_lines[heading_line + 1 :]
    while body_lines and (
        not body_lines[-1].strip()
        or re.fullmatch(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*", body_lines[-1])
    ):
        body_lines.pop()
    return ensure_unique_span_titles([
        SectionSpan(
            raw_title=raw_title,
            start_line=0,
            end_line=len(lines),
            body="".join(body_lines).strip(),
            heading_level=heading_level or 2,
        )
    ])


def normalize_sec_body(sec_body: str, heading_level: int = 2) -> str:
    body_lines = sec_body.splitlines()
    if not body_lines:
        return ""
    heading_pattern = rf"^\s*#{{{heading_level}}}\s+(?!#)"
    if re.match(heading_pattern, body_lines[0]):
        body_lines = body_lines[1:]
    return "\n".join(body_lines).strip()


def demote_markdown_headings(text: str) -> str:
    out_lines: list[str] = []
    in_code = False

    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("```"):
            in_code = not in_code
            out_lines.append(line)
            continue
        if not in_code:
            match = re.match(r"^(\s*)(#{1,6})\s+(.*)$", line)
            if match:
                indent, hashes, title = match.groups()
                level = min(len(hashes) + 1, 6)
                out_lines.append(f"{indent}{'#' * level} {title}")
                continue
        out_lines.append(line)

    return "\n".join(out_lines).strip()


def append_references_to_summary(
    summary_span: SectionSpan,
    reference_spans: list[SectionSpan],
) -> None:
    for reference_span in reference_spans:
        title = clean_title(reference_span.raw_title)
        body = normalize_sec_body(
            reference_span.body,
            reference_span.heading_level,
        )
        body = demote_markdown_headings(body)
        section = f"### {title}"
        if body:
            section = f"{section}\n\n{body}"
        summary_span.body = f"{summary_span.body.rstrip()}\n\n{section}"


def clean_heading_title(title: str) -> str:
    title = re.sub(
        r"^\s*\d+(?:[.．]\d+)*(?:[.．、])?(?=\s|$)\s*",
        "",
        title,
    )
    return clean_title(title)


def renumber_sub_headings(text: str) -> str:
    """Rebuild heading levels and numbering from H2 within a split section."""
    out_lines: list[str] = []
    in_code = False
    first_heading_level: int | None = None
    counters: list[int] = []

    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("```"):
            in_code = not in_code
            out_lines.append(line)
            continue

        if not in_code:
            match = re.match(r"^(\s*)(#{1,6})\s+(.*)$", line)
            if match:
                indent, hashes, title = match.groups()
                original_level = len(hashes)
                if first_heading_level is None:
                    first_heading_level = original_level

                cleaned_title = clean_heading_title(title)
                if is_excluded_section_title(cleaned_title):
                    out_lines.append(line)
                    continue

                heading_level = max(
                    2,
                    original_level - first_heading_level + 2,
                )
                heading_level = min(heading_level, len(counters) + 2)
                counter_index = heading_level - 2
                counters = counters[: counter_index + 1]
                counters.extend([0] * (counter_index + 1 - len(counters)))
                counters[counter_index] += 1
                number = ".".join(str(part) for part in counters)
                out_lines.append(
                    f"{indent}{'#' * heading_level} {number} {cleaned_title}"
                )
                continue

        out_lines.append(line)

    return "\n".join(out_lines).strip()


def extract_summary(sec_title: str, clean_body: str) -> str:
    body_lines = clean_body.splitlines()
    in_code = False
    para_buf: list[str] = []

    for raw in body_lines:
        s = raw.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if not s:
            if para_buf:
                break
            continue
        if s.startswith(("#", "---", "***", ">", "- ", "* ", "+ ")):
            if para_buf:
                break
            continue
        clean_s = re.sub(r"\*\*(.*?)\*\*", r"\1", s)
        para_buf.append(clean_s)

    summary = " ".join(para_buf).strip()
    if not summary:
        summary = f"本节介绍“{sec_title}”的核心概念与实践要点。"
    if len(summary) > 160:
        summary = summary[:157].rstrip() + "..."
    return summary


def build_links_block(entries: list[tuple[str, str, str]]) -> str:
    out_lines = ["## 小节索引", ""]
    for sub_id, display_title, sub_dir_name in entries:
        out_lines.append(
            f"- [{sub_id} {display_title}](./{index_filename(sub_dir_name)})"
        )
    return "\n".join(out_lines)


def build_file_links_block(entries: list[tuple[str, str, str]]) -> str:
    out_lines = ["## 小节索引", ""]
    for sub_id, display_title, file_name in entries:
        encoded_file = file_name.replace(" ", "%20")
        out_lines.append(f"- [{sub_id} {display_title}](./{encoded_file})")
    return "\n".join(out_lines)


def update_parent_index(
    content: str,
    spans: list[SectionSpan],
    link_entries: list[tuple[str, str, str]],
) -> str:
    lines = content.splitlines(keepends=True)
    first_start = spans[0].start_line
    last_end = spans[-1].end_line

    prefix_text = "".join(lines[:first_start]).rstrip()
    suffix_text = "".join(lines[last_end:]).strip()
    links_block = build_links_block(link_entries)

    parts = [p for p in (prefix_text, links_block, suffix_text) if p]
    return "\n\n".join(parts) + "\n"


def extract_leading_preamble(content: str, heading_level: int = 2) -> str:
    lines = content.splitlines()
    preamble: list[str] = []
    in_code = False
    title_removed = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
        if not in_code:
            heading = re.match(r"^\s*(#{1,6})\s+(.+)$", line)
            if heading:
                level = len(heading.group(1))
                if level == 1 and not title_removed:
                    title_removed = True
                    continue
                if level == heading_level:
                    break
        preamble.append(line)
    while preamble and (not preamble[-1].strip() or re.fullmatch(r"\s*-{3,}\s*", preamble[-1])):
        preamble.pop()
    return "\n".join(preamble).strip()


def merge_leading_preamble(
    book_root: Path,
    target_dir: Path,
    content: str,
    heading_level: int = 2,
) -> None:
    preamble = extract_leading_preamble(content, heading_level)
    if not preamble:
        return
    parent_index = section_index_path(book_root, target_dir.parent)
    if not parent_index.is_file():
        return
    parent_content = parent_index.read_text(encoding="utf-8")
    if preamble in parent_content:
        return
    lines = parent_content.splitlines(keepends=True)
    insert_at = len(lines)
    for idx, line in enumerate(lines):
        if re.match(rf"^\s*#{{{heading_level}}}\s+(?!#)", line):
            insert_at = idx
            break
    block = preamble.rstrip() + "\n\n"
    lines.insert(insert_at, block)
    parent_index.write_text("".join(lines), encoding="utf-8")


def split_directory_chapter(
    target_dir: Path,
    chapter_id: str,
    dry_run: bool,
    force: bool,
    keep_source: bool,
    archive_original: bool = True,
    merge_preamble_to_parent: bool = True,
) -> tuple[bool, Path]:
    """Split a directory chapter's numbered index file into sibling Markdown files."""
    book_root = find_book_root(target_dir)
    normalize_index_filenames(book_root)
    index_file = section_index_path(book_root, target_dir)
    if not index_file.is_file():
        raise FileNotFoundError(f"错误: 未找到文件 '{index_file}'")

    content = strip_trailing_navigation_section(
        index_file.read_text(encoding="utf-8")
    )
    content = strip_english_from_markdown_headings(content)
    all_spans = split_sections_with_spans(content)
    overview_spans = [
        span for span in all_spans if is_overview_title(span.raw_title)
    ]
    reference_spans = [
        span for span in all_spans if is_references_title(span.raw_title)
    ]
    summary_span = next(
        (span for span in all_spans if is_summary_title(span.raw_title)),
        None,
    )
    if summary_span and reference_spans:
        append_references_to_summary(summary_span, reference_spans)
    spans = [
        span
        for span in all_spans
        if not is_overview_title(span.raw_title)
        and not (
            summary_span is not None
            and is_references_title(span.raw_title)
        )
    ]
    if not spans:
        return False, index_file
    if merge_preamble_to_parent:
        merge_leading_preamble(
            book_root,
            target_dir,
            content,
            all_spans[0].heading_level,
        )

    if not dry_run and archive_original:
        removed_dir = book_root / ".removed"
        archived_file = removed_dir / index_file.name
        if archived_file.exists() and not force:
            raise FileExistsError(
                f"归档文件已存在（使用 --force 覆盖）: {archived_file}"
            )
        removed_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(index_file, archived_file)
        print(f"\n已将原索引文件复制到: {archived_file}")

    print(f"源目录: {target_dir}")
    print(f"共检测到 {len(spans)} 个可拆分片段:\n")

    link_entries: list[tuple[str, str, str]] = []
    sub_width = max(2, len(str(len(spans)))) if len(spans) >= 10 else 1
    for idx, span in enumerate(spans, start=1):
        sub_id = f"{chapter_id}.{idx:0{sub_width}d}"
        display_title = clean_title(span.raw_title)
        safe_title = sanitize_dirname(span.raw_title)
        raw_body = normalize_sec_body(span.body, span.heading_level)
        clean_body = renumber_sub_headings(raw_body)
        summary = extract_summary(display_title, clean_body)

        raw_file_name = f"{sub_id}_{safe_title}.md"
        sub_file_name = trim_utf8_bytes(raw_file_name, max_bytes=180)
        sub_file_path = target_dir / sub_file_name
        link_entries.append((sub_id, display_title, sub_file_name))
        print(f"  [{idx}] {sub_file_name}")

        if dry_run:
            continue
        if sub_file_path.exists() and not force:
            print(f"      跳过已存在文件（使用 --force 覆盖）: {sub_file_path}")
            continue

        sub_markdown = (
            f"# {sub_id} {display_title}\n\n"
            f"**介绍**: {summary}\n\n"
            f"---\n\n"
            f"{clean_body}\n"
        )
        sub_file_path.write_text(sub_markdown, encoding="utf-8")

    updated_index = update_parent_index_with_files(
        content,
        all_spans,
        overview_spans,
        link_entries,
    )
    if dry_run:
        print(
            f"\n(--dry-run 模式：未写入任何文件，预览 {index_file.name} 如下)"
        )
        print("---")
        print(updated_index)
        return True, index_file

    if not keep_source:
        index_file.write_text(updated_index, encoding="utf-8")
        print(f"\n已更新目录索引并移除被拆分片段: {index_file}")
    else:
        print("\n(--keep-source 模式：未修改索引文件)")
    return True, index_file


def split_file_chapter(
    source_file: Path,
    chapter_id: str,
    dry_run: bool,
    force: bool,
    keep_source: bool,
    merge_preamble_to_parent: bool = True,
) -> tuple[bool, Path]:
    """Convert a Markdown file into a same-name directory, then split it."""
    target_name = source_file.stem
    target_dir = source_file.with_name(target_name)
    print(f"源文件: {source_file}")
    print(f"新建目录: {target_dir}")

    if dry_run:
        book_root = find_book_root(source_file)
        new_index = section_index_path(book_root, target_dir)
        print(f"  [{new_index}]")
        content = source_file.read_text(encoding="utf-8")
        all_spans = split_sections_with_spans(content)
        has_summary = any(
            is_summary_title(span.raw_title) for span in all_spans
        )
        spans = [
            span
            for span in all_spans
            if not is_overview_title(span.raw_title)
            and not (
                has_summary and is_references_title(span.raw_title)
            )
        ]
        if not spans:
            return False, target_dir
        print(f"共检测到 {len(spans)} 个可拆分片段:\n")
        return split_directory_dry_run(target_dir, chapter_id, spans)

    target_dir.mkdir(parents=True, exist_ok=True)
    book_root = find_book_root(target_dir)
    normalize_index_filenames(book_root)
    index_file = section_index_path(book_root, target_dir)
    index_file.parent.mkdir(parents=True, exist_ok=True)
    if index_file.exists() and not force:
        raise FileExistsError(
            f"目标 {index_file.name} 已存在（使用 --force 覆盖）: {index_file}"
        )

    removed_dir = book_root / ".removed"
    archived_file = removed_dir / source_file.name
    if archived_file.exists() and not force:
        raise FileExistsError(
            f"归档文件已存在（使用 --force 覆盖）: {archived_file}"
        )
    removed_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_file, archived_file)
    print(f"已将原文件复制到: {archived_file}")

    shutil.move(str(source_file), str(index_file))
    print(f"已移动原文件并重命名为: {index_file}")
    return split_directory_chapter(
        target_dir,
        chapter_id,
        dry_run=False,
        force=force,
        keep_source=keep_source,
        archive_original=False,
        merge_preamble_to_parent=merge_preamble_to_parent,
    )


def split_directory_dry_run(
    target_dir: Path,
    chapter_id: str,
    spans: list[SectionSpan],
) -> tuple[bool, Path]:
    """Preview file-mode split without creating or moving files."""
    for idx, span in enumerate(spans, start=1):
        display_title = clean_title(span.raw_title)
        safe_title = sanitize_dirname(span.raw_title)
        sub_id = f"{chapter_id}.{idx}"
        sub_file_name = trim_utf8_bytes(
            f"{sub_id}_{safe_title}.md",
            max_bytes=180,
        )
        print(f"  [{idx}] {target_dir.name}/{sub_file_name}")
    return True, target_dir


def update_parent_index_with_files(
    content: str,
    spans: list[SectionSpan],
    inline_spans: list[SectionSpan],
    link_entries: list[tuple[str, str, str]],
) -> str:
    lines = content.splitlines(keepends=True)
    first_start = spans[0].start_line
    last_end = spans[-1].end_line
    prefix_text = "".join(lines[:first_start]).rstrip()
    suffix_text = "".join(lines[last_end:]).strip()
    inline_text = "\n\n".join(span.body for span in inline_spans)
    links_block = build_file_links_block(link_entries)
    parts = [
        part
        for part in (prefix_text, inline_text, links_block, suffix_text)
        if part
    ]
    return "\n\n".join(parts) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="按适用的 Markdown 标题层级拆分章节索引或 Markdown 文件"
    )
    parser.add_argument("chapter_id", help="章节号，例如 1.1.1 或 2.1.4")
    parser.add_argument("--dry-run", action="store_true", help="仅预览将创建的目录与文件，不实际写入")
    parser.add_argument("--force", action="store_true", help="若目标编号索引文件已存在则覆盖")
    parser.add_argument("--keep-source", action="store_true", help="保留父索引文件中已拆分的标题片段")
    parser.add_argument("--root", default=".", help="递归查找章节目录的根路径（默认: 当前目录）")

    args = parser.parse_args()
    root_path = Path(args.root)

    try:
        find_book_root(root_path)
    except FileNotFoundError as exc:
        print(
            f"提示: {exc}\n"
            "请从教材目录中运行，或通过 --root 指定教材目录；未执行拆分。",
            file=sys.stderr,
        )
        return 0

    chapter_parts = args.chapter_id.split(".")
    parent_directories = []
    index_marker_file: Path | None = None
    if len(chapter_parts) > 1:
        parent_id = ".".join(chapter_parts[:-1])
        parent_directories = [
            path
            for path, kind in find_section_entries(root_path, parent_id)
            if kind == "directory"
        ]

    if parent_directories:
        source_files = [
            entry
            for parent_dir in parent_directories
            for entry in find_direct_section_entries(
                parent_dir,
                args.chapter_id,
                kind="file",
            )
        ]
        if not source_files:
            if re.fullmatch(r"0+", chapter_parts[-1]):
                book_root = find_book_root(root_path)
                for parent_dir in parent_directories:
                    candidate = section_index_path(book_root, parent_dir)
                    if candidate.is_file():
                        index_marker_file = candidate
                        break
            if index_marker_file is None:
                print(
                    f"提示: 在目录 '{parent_directories[0]}' 下没有找到"
                    f"以 '{args.chapter_id}_' 开头的 Markdown 文件"
                    "或对应的索引文件，未执行拆分。"
                )
                return 0
            index_content = strip_generated_sections(
                index_marker_file.read_text(encoding="utf-8"),
                is_book_root=False,
            )
            if not has_concrete_content_text(index_content):
                print("提示: 索引文件中没有可拆分的具体内容，未执行拆分。")
                return 0
            target_entry, entry_kind = index_marker_file, "file"
        else:
            if len(source_files) > 1:
                print(
                    f"提示: 找到多个匹配文件，默认使用第一个: {source_files[0][0]}",
                    file=sys.stderr,
                )
            target_entry, entry_kind = source_files[0]
    else:
        try:
            target_entry, entry_kind = find_chapter_entry(
                root_path,
                args.chapter_id,
            )
        except FileNotFoundError as exc:
            print(str(exc), file=sys.stderr)
            return 1

    if entry_kind == "directory":
        split_directory_chapter(
            target_dir=target_entry,
            chapter_id=args.chapter_id,
            dry_run=args.dry_run,
            force=args.force,
            keep_source=args.keep_source,
        )
    else:
        split_file_chapter(
            source_file=target_entry,
            chapter_id=args.chapter_id,
            dry_run=args.dry_run,
            force=args.force,
            keep_source=args.keep_source,
            merge_preamble_to_parent=index_marker_file is None,
        )

    if args.dry_run:
        return 0

    print("拆分完成。")

    scripts_dir = Path(__file__).resolve().parent
    book_root = find_book_root(root_path)
    subprocess.run(
        [
            sys.executable,
            str(scripts_dir / "check_folder_names.py"),
            "--root",
            str(book_root),
        ],
        check=True,
    )
    subprocess.run(
        [
            sys.executable,
            str(scripts_dir / "check_chapter_links.py"),
            str(book_root),
        ],
        check=True,
    )

    return 0


if __name__ == "__main__":
    sys.exit(main())