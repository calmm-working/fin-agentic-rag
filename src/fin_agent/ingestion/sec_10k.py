"""Parse SEC 10-K HTML filings and extract Item 1A (Risk Factors) and Item 7 (MD&A)."""

from __future__ import annotations

import logging
import re
import warnings
from pathlib import Path

from bs4 import BeautifulSoup, Tag, XMLParsedAsHTMLWarning

logger = logging.getLogger(__name__)

# Patterns matching standard 10-K item headings at the start of a line.
_ITEM_1A_START = re.compile(r"(?im)^\s*item\s+1a\.?\s*(?:[-–—:]\s*)?(?:risk\s+factors)?\b.*$")
_ITEM_1A_END = re.compile(
    r"(?im)^\s*item\s+(?:1b|1c|2)\.?\s*(?:[-–—:]\s*)?(?:unresolved|cybersecurity|properties)\b.*$"
)
_ITEM_7_START = re.compile(
    r"(?im)^\s*item\s+7\.?\s*(?:[-–—:]\s*)?(?:management[’'`]?s\s+discussion)?\b.*$"
)
_ITEM_7_END = re.compile(
    r"(?im)^\s*item\s+(?:7a|8)\.?\s*(?:[-–—:]\s*)?(?:quantitative|financial\s+statements)\b.*$"
)

_WHITESPACE_RE = re.compile(r"[ \t]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


def _is_numeric_noise_table(table: Tag) -> bool:
    """Return True if an HTML table is overwhelmingly numbers/symbols without narrative."""
    text = table.get_text(" ", strip=True)
    if not text:
        return True
    alpha_chars = sum(ch.isalpha() for ch in text)
    digit_chars = sum(ch.isdigit() for ch in text)
    if alpha_chars == 0:
        return True
    # Drop pure financial tables (numbers already live in SQLite) while keeping narrative tables.
    return digit_chars > 25 and (digit_chars / (alpha_chars + digit_chars)) > 0.35


def html_to_clean_text(html: str) -> str:
    """Convert raw 10-K HTML into normalized paragraph-separated plain text."""
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(html, "lxml")

    for tag in soup(["script", "style", "noscript", "head"]):
        tag.decompose()
    # Remove hidden iXBRL header blocks
    for tag in soup.find_all(re.compile(r"^(?:ix:)?(?:header|hidden)$", re.IGNORECASE)):
        tag.decompose()
    # Remove numeric-only financial tables (structured numbers live in SQLite)
    for table in soup.find_all("table"):
        if _is_numeric_noise_table(table):
            table.decompose()

    raw_text = soup.get_text(separator="\n")
    raw_text = raw_text.replace("\xa0", " ").replace("\u200b", "")

    lines: list[str] = []
    for line in raw_text.splitlines():
        normalized = _WHITESPACE_RE.sub(" ", line).strip()
        if normalized:
            lines.append(normalized)

    joined = "\n\n".join(lines)
    return _MULTI_NEWLINE_RE.sub("\n\n", joined).strip()


def _extract_longest_section(
    text: str,
    start_pattern: re.Pattern[str],
    end_pattern: re.Pattern[str],
    min_chars: int = 500,
) -> str:
    """Find the longest span between a start heading and the next end heading.

    Selecting the longest span cleanly skips short Table of Contents entries.
    """
    starts = list(start_pattern.finditer(text))
    if not starts:
        return ""

    ends = list(end_pattern.finditer(text))
    best_segment = ""

    for s_match in starts:
        s_pos = s_match.start()
        # Find the first end heading after this start heading.
        end_pos = len(text)
        for e_match in ends:
            if e_match.start() > s_match.end():
                end_pos = e_match.start()
                break

        candidate = text[s_pos:end_pos].strip()
        if len(candidate) > len(best_segment):
            best_segment = candidate

    if len(best_segment) < min_chars:
        return best_segment if best_segment else ""
    return best_segment


def extract_10k_sections(html: str, min_chars: int = 200) -> dict[str, str]:
    """Extract `item_1a_risks` and `item_7_mda` sections from raw 10-K HTML."""
    clean_text = html_to_clean_text(html)
    sections: dict[str, str] = {}

    item_1a = _extract_longest_section(
        clean_text, _ITEM_1A_START, _ITEM_1A_END, min_chars=min_chars
    )
    if len(item_1a) >= min_chars:
        sections["item_1a_risks"] = item_1a

    item_7 = _extract_longest_section(clean_text, _ITEM_7_START, _ITEM_7_END, min_chars=min_chars)
    if len(item_7) >= min_chars:
        sections["item_7_mda"] = item_7

    return sections


def parse_10k_file(path: Path, min_chars: int = 200) -> dict[str, str]:
    """Read a local 10-K HTML file and extract its narrative sections."""
    html = path.read_text(encoding="utf-8", errors="ignore")
    return extract_10k_sections(html, min_chars=min_chars)
