"""Author's answers to the clarifying questions: read them, turn them into document edits, re-check.

The answers refer to the questions stored in a previous report.json (question IDs are not stable
across runs). Each answer becomes edits of existing lines (in place, so line numbers stay the same)
or additions at the end of the document; the revised document then goes through the normal pipeline.
"""
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import yaml
from pydantic import BaseModel

from . import grounding, loaders, pipeline, prompts
from .llm import LLM
from .models import AnswerResult, AppliedEdit, Document, Finding, Question, Recheck, Report

MAX_EDITS_PER_ANSWER = 3
ADDITIONS_HEADING = "## Дополнения по ответам автора"


class Answer(BaseModel):
    question: Question
    option: Optional[int] = None  # 1-based option number, None for a free-text answer
    text: str  # what the author decided, as sent to the model and shown in the report


class LineEdit(BaseModel):
    question_id: str
    line: int
    quote: str  # verbatim fragment of that line, proves the model edits the line it means
    new_line: str  # full new content of the line


class Addition(BaseModel):
    question_id: str
    text: str


class RevisionResponse(BaseModel):
    edits: List[LineEdit]
    additions: List[Addition]


class Applied(BaseModel):
    edits: List[AppliedEdit] = []
    additions: List[str] = []
    addition_lines: List[int] = []  # where the additions landed in the revised document


def load(path: str) -> Tuple[Report, List[Answer]]:
    """Read answers.yaml and the report it refers to; reject bad answers before any model call."""
    p = Path(path)
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    report_path = Path(str(data.get("report", "")))
    if not report_path.is_file():
        report_path = p.parent / report_path  # also accept a path relative to answers.yaml
    if not report_path.is_file():
        raise SystemExit(f"{path}: не найден отчёт с вопросами (ключ report: {data.get('report')!r}).")
    prev = Report.model_validate_json(report_path.read_text(encoding="utf-8"))
    by_id = {q.id: q for q in prev.questions}

    given = []
    for qid, value in (data.get("answers") or {}).items():
        q = by_id.get(str(qid))
        if q is None:
            raise SystemExit(f"{path}: вопроса {qid} нет в {report_path}.")
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise SystemExit(f"{path}: {qid}: ответ — номер варианта или текст.")
        if isinstance(value, int):
            if not 1 <= value <= len(q.options):
                raise SystemExit(f"{path}: {qid}: вариант {value} вне диапазона 1–{len(q.options)}.")
            o = q.options[value - 1]
            given.append(Answer(question=q, option=value, text=f"{o.label} — {o.consequence}"))
        else:
            if not value.strip():
                raise SystemExit(f"{path}: {qid}: пустой ответ.")
            given.append(Answer(question=q, text=value.strip()))
    return prev, given


def _format(given: List[Answer], prev_findings: Dict[str, Finding]) -> str:
    blocks = []
    for a in given:
        linked = "\n".join(f"  - {fid} (line {prev_findings[fid].line}): {prev_findings[fid].problem}"
                           for fid in a.question.finding_ids if fid in prev_findings)
        blocks.append(f"### {a.question.id} (line {a.question.line})\nquestion: {a.question.question}\n"
                      f"author's answer: {a.text}\nfindings it resolves:\n{linked or '  - (none listed)'}")
    return "\n\n".join(blocks)


def _row_shape_kept(old: str, new: str) -> bool:
    """A table row must stay a row with the same number of cells."""
    if not old.lstrip().startswith("|"):
        return True
    return new.lstrip().startswith("|") and new.count("|") == old.count("|")


def revise(doc: Document, given: List[Answer], llm: LLM,
           prev_findings: Optional[Dict[str, Finding]] = None) -> Tuple[Document, Dict[str, Applied]]:
    """Ask the model for the edits each answer implies; apply only those the code can verify."""
    applied: Dict[str, Applied] = {a.question.id: Applied() for a in given}
    if not given:
        return doc, applied
    prompt = prompts.render("revise", max_edits=str(MAX_EDITS_PER_ANSWER),
                            answers=_format(given, prev_findings or {}), document=doc.numbered())
    resp = llm.ask(prompt, RevisionResponse, system=prompts.render("system"))

    lines = list(doc.lines)
    edited = set()
    for e in resp.edits:
        target = applied.get(e.question_id)
        ok = (target is not None and len(target.edits) < MAX_EDITS_PER_ANSWER and e.line not in edited
              and 1 <= e.line <= len(lines) and grounding.locate(doc, e.quote, near=e.line) == e.line
              and _row_shape_kept(doc.lines[e.line - 1], e.new_line))
        if not ok:
            print(f"[answers] правка отброшена: {e.question_id} строка {e.line}", file=sys.stderr)
            continue
        target.edits.append(AppliedEdit(line=e.line, before=doc.lines[e.line - 1], after=e.new_line))
        lines[e.line - 1] = e.new_line
        edited.add(e.line)

    # each addition is one list item: a heading mark the model adds would break the list
    added = [(a.question_id, a.text.strip().lstrip("#").strip()) for a in resp.additions
             if a.question_id in applied and a.text.strip().lstrip("#").strip()]
    if added:
        # appended, never inserted: keeps every original line number valid for the re-check
        lines += ["", ADDITIONS_HEADING, ""]
        for qid, text in added:
            lines.append(f"- ({qid}) {text}")
            applied[qid].additions.append(text)
            applied[qid].addition_lines.append(len(lines))

    return Document(path=doc.path, title=doc.title, lines=lines), applied


def recheck(prev: Report, given: List[Answer], applied: Dict[str, Applied],
            after: List[Finding]) -> List[AnswerResult]:
    """Status of each answer, by line and criterion: did the re-check still flag the places it touched?"""
    prev_by_id = {f.id: f for f in prev.findings}
    results = []
    for a in given:
        done = applied.get(a.question.id, Applied())
        original = [prev_by_id[fid] for fid in a.question.finding_ids if fid in prev_by_id]
        edits_by_line = {e.line: e for e in done.edits}
        affected = set(edits_by_line) | {f.line for f in original if f.line}
        criteria = {f.criterion for f in original}
        remaining, new, other = [], [], []
        for f in after:
            e = edits_by_line.get(f.line)
            q = grounding.normalize(f.quote)
            # quoting text an edit wrote (and the old line lacked), or sitting on a line the answer
            # appended, means the answer's changes caused it
            caused_by_edit = (e is not None and q in grounding.normalize(e.after)
                              and q not in grounding.normalize(e.before)) or f.line in done.addition_lines
            if caused_by_edit:
                new.append(f.id)
            elif f.line in affected and f.criterion in criteria:
                remaining.append(f.id)
            elif e is not None:
                other.append(f.id)  # on an edited line, but about text the edit kept: not caused by it
        if not done.edits and not done.additions:
            status = "not_applied"
        else:
            status = "remaining" if remaining else "closed"
        results.append(AnswerResult(
            question_id=a.question.id, question=a.question.question, answer=a.text,
            edits=done.edits, additions=done.additions, original_finding_ids=[f.id for f in original],
            status=status, remaining_finding_ids=remaining, new_finding_ids=new, other_finding_ids=other))
    return results


def _by_severity(findings: List[Finding]) -> Dict[str, int]:
    return {sev: sum(f.severity == sev for f in findings) for sev in ("critical", "major", "minor")}


def apply_and_recheck(input_path: str, answers_path: str, output: Path, llm: LLM,
                      on_stage: Callable[[str], None] = lambda s: None) -> Report:
    """Answers → edits → revised document (written next to the report) → full pipeline run → re-check section."""
    prev, given = load(answers_path)
    if f"({Path(input_path).name})" not in prev.run.document:
        raise SystemExit(f"Вопросы в {answers_path} относятся к другому документу ({prev.run.document}), "
                         f"а на входе {input_path}.")
    doc = loaders.load(input_path)

    on_stage("Правки документа по ответам автора")
    revised, applied = revise(doc, given, llm, {f.id: f for f in prev.findings})
    revised_path = Path(output).with_suffix(".revised.md")
    revised_path.parent.mkdir(parents=True, exist_ok=True)
    revised_path.write_text("\n".join(revised.lines) + "\n", encoding="utf-8")

    rep = pipeline.run(str(revised_path), llm, on_stage=on_stage)
    rep.recheck = Recheck(
        source_report=f"агент {prev.run.agent_version}, {prev.run.date}",
        revised_document=revised_path.name,
        results=recheck(prev, given, applied, rep.findings),
        before=_by_severity(prev.findings), after=_by_severity(rep.findings),
    )
    return rep
