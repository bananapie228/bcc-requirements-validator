"""Data contract shared by all modules."""
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel

Severity = Literal["critical", "major", "minor"]


class Document(BaseModel):
    path: str
    title: str
    lines: List[str]  # document line N == lines[N - 1]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def numbered(self) -> str:
        """Text with line numbers — the form in which the document is sent to the LLM."""
        return "\n".join(f"{i}: {line}" for i, line in enumerate(self.lines, 1))


class Requirement(BaseModel):
    rid: str  # report-level ID: R-01, R-02, ...
    doc_id: Optional[str] = None  # ID as written in the document (e.g. Ф-1), None if unnumbered
    section: str  # document section the requirement comes from
    text: str  # verbatim quote from the document
    line: Optional[int] = None  # first line of the quote, set by grounding


class FindingDraft(BaseModel):
    """Exactly what the LLM fills in. Use as the response schema for llm.ask."""
    requirement_ids: List[str]  # Requirement.rid values; set-level findings may list several or none
    criterion: str  # code from criteria.py; unknown codes are dropped by grounding
    severity: Severity
    quote: str  # verbatim quote from the document; findings without one are rejected
    problem: str
    recommendation: str


class FindingList(BaseModel):
    """LLM response schema for the review passes."""
    findings: List[FindingDraft]


class Finding(FindingDraft):
    """Pipeline finding: the LLM draft plus fields set by code, never by the LLM."""
    scope: Literal["requirement", "set"]
    source: Literal["llm", "rule"] = "llm"
    line: Optional[int] = None  # set by grounding
    id: str = ""  # F-001..., assigned by pipeline


class Option(BaseModel):
    label: str  # the decision, naming the clause it changes: «по дате покупки → исправить критерий приёмки 2»
    consequence: str  # what changes in the document or the implementation if the author picks it


class QuestionDraft(BaseModel):
    """Exactly what the LLM fills in for a question to the document's author."""
    finding_ids: List[str]  # F-xxx findings this one decision resolves
    quote: str  # verbatim fragment of the clause the question is about
    question: str  # one concrete question, answerable by picking an option
    options: List[Option]  # 2-4 mutually exclusive answers


class QuestionList(BaseModel):
    """LLM response schema for the clarification pass."""
    questions: List[QuestionDraft]


class Question(QuestionDraft):
    """Question in the report: the draft plus fields set by code. Answers to it (step 2) refer to its id."""
    id: str = ""  # Q-01..., assigned by clarify
    line: Optional[int] = None  # set by grounding
    requirement_ids: List[str] = []  # union of the linked findings' requirements


class AppliedEdit(BaseModel):
    line: int  # same numbering in the original and the revised document
    before: str
    after: str


class AnswerResult(BaseModel):
    """What one author answer changed and what the re-check found on the places it touched."""
    question_id: str
    question: str
    answer: str
    edits: List[AppliedEdit] = []
    additions: List[str] = []
    original_finding_ids: List[str]  # F-IDs in the report the answers refer to
    status: Literal["closed", "remaining", "not_applied"]
    remaining_finding_ids: List[str] = []  # re-check findings: same criterion on the affected lines
    new_finding_ids: List[str] = []  # re-check findings quoting text the edit wrote: caused by the edit
    other_finding_ids: List[str] = []  # other re-check findings on edited lines (text the edit kept)


class Recheck(BaseModel):
    source_report: str  # the report whose questions were answered
    revised_document: str
    results: List[AnswerResult]
    before: Dict[str, int]  # findings by severity in the source report
    after: Dict[str, int]  # ... and in this re-check


class Verdict(BaseModel):
    ready_for_development: bool
    ready_for_testing: bool
    summary: str
    top_fixes: List[str]  # what to fix first, in priority order


class RunInfo(BaseModel):
    document: str
    date: str
    model: str
    agent_version: str


class Report(BaseModel):
    run: RunInfo
    requirements: List[Requirement]
    findings: List[Finding]
    verdict: Verdict
    questions: List[Question] = []  # empty in reports made before the clarification pass (v1.0)
    recheck: Optional[Recheck] = None  # set when the run applied the author's answers (--answers)
