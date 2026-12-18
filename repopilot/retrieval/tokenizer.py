"""代码友好的分词器：标识符拆分（snake/camel）+ 中文二元组。"""
from __future__ import annotations

import re

_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")

STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "to", "of", "in", "on", "at", "for", "and", "or", "but", "it", "its",
    "this", "that", "these", "those", "with", "as", "by", "from", "into",
    "how", "what", "where", "which", "who", "why", "when", "does", "do",
    "did", "can", "could", "should", "would", "will", "i", "we", "you",
    "my", "our", "your", "me", "us", "not", "no", "if", "then", "else",
    "self", "cls", "there", "their", "them", "has", "have", "had", "also",
    "about", "any", "all", "some", "such", "than", "too", "very", "just",
}


def split_identifier(ident: str) -> list[str]:
    parts: list[str] = []
    for chunk in ident.split("_"):
        if not chunk:
            continue
        for p in _CAMEL_RE.split(chunk):
            if p:
                parts.append(p)
    return parts


def _variants(p: str) -> list[str]:
    """轻量词形归一：复数 s / ies → 单数，提升 redirect/redirects 这类命中。"""
    out = [p]
    if len(p) > 3 and p.endswith("s") and not p.endswith("ss"):
        sing = p[:-1]
        if p.endswith("ies") and len(p) > 4:
            sing = p[:-3] + "y"
        if sing and sing not in out:
            out.append(sing)
    return out


def identifier_tokens(ident: str) -> list[str]:
    """给定一个符号名，返回其检索用 token。"""
    out: list[str] = []
    low = ident.lower()
    if len(low) >= 2 and low not in STOPWORDS:
        for v in _variants(low):
            if v not in out:
                out.append(v)
    for p in split_identifier(ident):
        p = p.lower()
        if len(p) >= 2 and p not in STOPWORDS:
            for v in _variants(p):
                if v != low and v not in out:
                    out.append(v)
    return out


def tokenize(text: str) -> list[str]:
    """英文标识符 + 中文二元组混合分词。"""
    if not text:
        return []
    out: list[str] = []
    for m in _IDENT_RE.finditer(text):
        out.extend(identifier_tokens(m.group(0)))
    for m in _CJK_RE.finditer(text):
        seq = m.group(0)
        if len(seq) == 1:
            out.append(seq)
        else:
            for i in range(len(seq) - 1):
                out.append(seq[i:i + 2])
    return out


def tokenize_query(text: str) -> list[str]:
    return tokenize(text)
