"""Clarifying questions to the document's author: turn findings into decisions the author has to make."""
import sys
from typing import Dict, List

from . import grounding, prompts
from .llm import LLM
from .models import Document, Finding, Question, QuestionList

# One question per author decision; more than this buries the few that matter.
MAX_QUESTIONS = 10
_ASKED = ("critical", "major")  # minor findings are wording fixes, not decisions
_SEV_ORDER = {"critical": 0, "major": 1, "minor": 2}


def _format(findings: List[Finding]) -> str:
    return "\n\n".join(
        f"### {f.id}\nseverity: {f.severity} | criterion: {f.criterion} | requirements: "
        f"{', '.join(f.requirement_ids) or 'set'} | line: {f.line or 'unknown'}\n"
        f"quote: {f.quote}\nproblem: {f.problem}"
        for f in findings
    )


def ask_author(doc: Document, findings: List[Finding], llm: LLM) -> List[Question]:
    """Questions whose answers resolve the critical and major findings; [] with no model call if there are none."""
    asked = [f for f in findings if f.severity in _ASKED]
    if not asked:
        return []
    prompt = prompts.render("clarify", max_questions=str(MAX_QUESTIONS), findings=_format(asked),
                            document=doc.numbered())
    resp = llm.ask(prompt, QuestionList, system=prompts.render("system"))

    by_id: Dict[str, Finding] = {f.id: f for f in asked}
    questions = []
    for d in resp.questions:
        linked = [by_id[fid] for fid in dict.fromkeys(d.finding_ids) if fid in by_id]
        near = min((f.line for f in linked if f.line), default=None)
        line = grounding.locate(doc, d.quote, near)
        if not linked or line is None or len(d.options) < 2:
            print(f"[clarify] вопрос отброшен: {d.question[:80]!r}", file=sys.stderr)
            continue
        rids = list(dict.fromkeys(r for f in linked for r in f.requirement_ids))
        questions.append(Question(**d.model_dump(exclude={"finding_ids"}), finding_ids=[f.id for f in linked],
                                  line=line, requirement_ids=rids))

    # most severe linked finding first, then document order
    questions.sort(key=lambda q: (min(_SEV_ORDER[by_id[fid].severity] for fid in q.finding_ids), q.line))
    questions = questions[:MAX_QUESTIONS]
    for i, q in enumerate(questions, 1):
        q.id = f"Q-{i:02d}"
    return questions
