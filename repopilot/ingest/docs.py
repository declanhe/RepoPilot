"""文档（Markdown / reStructuredText / 纯文本）分块。"""
from __future__ import annotations

import re
from pathlib import Path

_MD_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_RST_ADORN = re.compile(r"^([=\-~^\"'`#*+_])\1{2,}\s*$")


def _sections(text: str) -> list[tuple[str, list[tuple[int, str]]]]:
    lines = text.splitlines()
    is_md = any(_MD_HEADING.match(ln) for ln in lines)
    sections: list[tuple[str, list[tuple[int, str]]]] = []
    current_title = ""
    current_body: list[tuple[int, str]] = []

    def flush():
        nonlocal current_body
        if current_body:
            if any(s.strip() for _, s in current_body) or current_title:
                sections.append((current_title, current_body))
        current_body = []

    if is_md:
        for i, ln in enumerate(lines, start=1):
            m = _MD_HEADING.match(ln)
            if m:
                flush()
                current_title = m.group(2).strip()
                current_body = [(i, ln)]
            else:
                current_body.append((i, ln))
        flush()
    else:
        i = 0
        while i < len(lines):
            ln = lines[i]
            if (i + 1 < len(lines) and ln.strip() and len(ln.strip()) <= 100
                    and _RST_ADORN.match(lines[i + 1].strip())):
                flush()
                current_title = ln.strip()
                current_body = [(i + 1, ln), (i + 2, lines[i + 1])]
                i += 2
                continue
            current_body.append((i + 1, ln))
            i += 1
        flush()
    if not sections:
        sections = [("", [(i + 1, ln) for i, ln in enumerate(lines)])]
    return sections


def _split_long(lines: list[tuple[int, str]], max_chars: int) -> list[list[tuple[int, str]]]:
    chunks: list[list[tuple[int, str]]] = []
    cur: list[tuple[int, str]] = []
    cur_len = 0
    for ln, s in lines:
        if len(s) > max_chars:
            if cur:
                chunks.append(cur)
                cur, cur_len = [], 0
            for start in range(0, len(s), max_chars):
                chunks.append([(ln, s[start:start + max_chars])])
            continue
        if cur and cur_len + len(s) + 1 > max_chars:
            chunks.append(cur)
            cur, cur_len = [], 0
        cur.append((ln, s))
        cur_len += len(s) + 1
    if cur:
        chunks.append(cur)
    return chunks


def chunk_document(rel_path: str, text: str, max_chars: int = 1400) -> list[dict]:
    """把文档拆成带章节标题与行号的块。"""
    out: list[dict] = []
    doc_name = Path(rel_path).name
    for title, lines in _sections(text):
        for part in _split_long(lines, max_chars):
            body = "\n".join(s for _, s in part).strip()
            if not body:
                continue
            # 去掉 markdown 链接噪声但保留文字
            out.append({
                "title": title or doc_name,
                "doc": rel_path,
                "section": title,
                "text": body,
                "start_line": part[0][0],
                "end_line": part[-1][0],
            })
    return out
