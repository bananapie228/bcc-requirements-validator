"""Deterministic checks without the LLM (source="rule").

Formal defects a reviewer spots without reading for meaning: checklists left unticked, empty tables,
placeholders and «—» instead of content, vague words in requirements.
Every quote is copied from the document, so these findings pass grounding like the LLM ones;
the line is set too, so grounding anchors a short repeated quote («TBD») at its own place.
"""
import re
from typing import Iterator, List, Tuple

from ..models import Document, Finding, Requirement

Row = Tuple[int, List[str]]  # (1-based line, cell texts)

# a cell that still lists the choices instead of one of them: «Да / Нет», «Да / Нет / Не требуется»
_OPTION = r"(?:да|нет|не требуется|yes|no|n/a)"
_UNTICKED = re.compile(rf"{_OPTION}(?:\s*/\s*{_OPTION})+", re.IGNORECASE)
# text that marks content as still missing; «заполняется» only without a subject («заполняются тестировщиками»),
# since «поле заполняется автоматически» is a requirement
_PLACEHOLDER = re.compile(r"(?<!\w)(?:TBD|TBA|TODO)(?!\w)|^заполня(?:ются|ется)(?!\w)"
                          r"|будет (?:уточнен|определен|добавлен)\w*", re.IGNORECASE)
# vague words that make a requirement unverifiable (IEEE 830 §4.3.2, 29148 §5.2.7). Whole adverbs, not stems:
# «Система быстрых платежей», «достаточно средств» are domain terms, not vague wording
_VAGUE = re.compile(r"(?<!\w)(?:быстро|быстрее|медленно|удобн\w*|интуитивно\w*|своевременно|оптимально"
                    r"|по возможности|при необходимости|как правило|и т\. ?[дп]\.|и др\.|и прочее"
                    r"|примерно|приблизительно)(?!\w)", re.IGNORECASE)


def _outside_code(doc: Document) -> Iterator[Tuple[int, str]]:
    """(1-based line, stripped text) for lines outside fenced code blocks."""
    in_code = False
    for n, line in enumerate(doc.lines, 1):
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
        elif not in_code:
            yield n, s


def _cells(s: str) -> List[str]:
    return [c.strip() for c in s.strip("|").split("|")]


def _tables(doc: Document) -> Iterator[List[Row]]:
    """Markdown tables outside code blocks: header row first, separator row dropped.
    Runs of «|» lines without a separator row («| :--- |») are not tables."""
    table: List[Row] = []
    has_separator, last = False, 0
    for n, s in list(_outside_code(doc)) + [(0, "")]:
        if (table or has_separator) and (n != last + 1 or not s.startswith("|")):
            if has_separator and table:
                yield table
            table, has_separator = [], False
        if s.startswith("|"):
            cells = _cells(s)
            if all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                has_separator = True
            else:
                table.append((n, cells))
            last = n


def _finding(line: int, criterion: str, severity: str, quote: str, problem: str, recommendation: str) -> Finding:
    return Finding(scope="set", source="rule", requirement_ids=[], criterion=criterion, severity=severity,
                   quote=quote, problem=problem, recommendation=recommendation, line=line)


def _unticked_checklists(doc: Document) -> List[Finding]:
    out = []
    for table in _tables(doc):
        rows = [(n, cells) for n, cells in table[1:] if any(_UNTICKED.fullmatch(c) for c in cells)]
        # a checklist is mostly such rows; one «Да / Нет» in a parameter table lists allowed values
        if rows and 2 * len(rows) >= len(table) - 1:
            n, cells = rows[0]
            first = next(i for i, c in enumerate(cells) if _UNTICKED.fullmatch(c))
            out.append(_finding(
                n, "set_complete", "minor", " | ".join(cells[:first + 1]),  # contiguous, so grounding finds it
                f"Чек-лист не заполнен: в {len(rows)} строк(ах) варианты ответа перечислены, но ни один не выбран.",
                "Проставить отметки по каждому пункту чек-листа или указать, почему пункт не применим."))
    return out


def _empty_tables(doc: Document) -> List[Finding]:
    """Tables with a header but no filled row, e.g. an approval block nobody signed."""
    return [_finding(n, "set_complete", "minor", " | ".join(header),
                     "Таблица не заполнена: под заголовком нет ни одной строки с данными.",
                     "Заполнить таблицу или удалить раздел, если он не нужен.")
            for (n, header), *rows in _tables(doc) if not any(any(cells) for _, cells in rows)]


def _placeholders(doc: Document) -> List[Finding]:
    """«TBD», «заполняются …», «будет уточнено»: the place is reserved, the content is missing."""
    out = []
    for n, s in _outside_code(doc):
        # quote the table cell or the sentence that holds the placeholder, not the whole line
        pieces = _cells(s) if s.startswith("|") else re.split(r"(?<=[.!?])\s+", s.lstrip("#*- "))
        for piece in pieces:
            if _PLACEHOLDER.search(piece):
                out.append(_finding(n, "set_complete", "major", piece.strip("* "),
                                    "Вместо содержания стоит заглушка: раздел или значение не заполнены.",
                                    "Заполнить содержание до передачи документа в разработку."))
    return out


def _dash_values(doc: Document) -> List[Finding]:
    """«—» as the value in a two-column field/value table. Wider tables use «—» for «not applicable»."""
    out = []
    for table in _tables(doc):
        for n, cells in table[1:]:
            if len(cells) == 2 and cells[0] and re.fullmatch(r"[—–-]", cells[1]):
                field = cells[0].strip("*` ")
                out.append(_finding(n, "set_complete", "minor", f"{field} | {cells[1]}",
                                    f"Поле «{field}» не заполнено: вместо значения стоит прочерк.",
                                    "Указать значение или явно написать, что поле не применимо и почему."))
    return out


def _vague_words(reqs: List[Requirement]) -> List[Finding]:
    """Words with no measurable meaning («быстро», «по возможности»): one finding per sentence that has them."""
    out = []
    for r in reqs:
        for sentence in re.split(r"(?<=[.!?])\s+", r.text):
            words = list(dict.fromkeys(m.group(0).lower() for m in _VAGUE.finditer(sentence)))
            if words:
                out.append(Finding(  # minor: a word list misses context, so these stay out of the questions
                    scope="requirement", source="rule", requirement_ids=[r.rid], criterion="verifiable",
                    severity="minor", quote=sentence.strip("* "),
                    problem=f"Неизмеримые формулировки: {', '.join(f'«{w}»' for w in words)}. "
                            "Нельзя однозначно проверить, выполнено ли требование.",
                    recommendation="Заменить на измеримые значения: время, количество, условие или перечень."))
    return out


def check(doc: Document, reqs: List[Requirement]) -> List[Finding]:
    return (_unticked_checklists(doc) + _empty_tables(doc) + _placeholders(doc) + _dash_values(doc)
            + _vague_words(reqs))
