import pytest

from tests.fakes import FakeLLM
from validator import answers, loaders
from validator.models import Finding, Option, Question, Report, RunInfo, Verdict

DOC = loaders.load("docs/requirements.md")
L38, L64 = DOC.lines[37], DOC.lines[63]  # Ф-2; acceptance criterion 2 (a table row)


def _q(qid, fids, line, n_options=2):
    return Question(id=qid, finding_ids=fids, quote="q", question=f"вопрос {qid}", line=line,
                    options=[Option(label=f"вариант {i}", consequence=f"последствие {i}") for i in range(1, n_options + 1)])


def _f(fid, line, criterion="set_consistent", severity="critical"):
    return Finding(id=fid, scope="set", requirement_ids=[], criterion=criterion, severity=severity,
                   quote="q", problem=f"problem {fid}", recommendation="r", line=line)


PREV = Report(run=RunInfo(document="d", date="t", model="m", agent_version="v1.1"),
              requirements=[], verdict=Verdict(ready_for_development=False, ready_for_testing=False,
                                               summary="s", top_fixes=[]),
              findings=[_f("F-001", 38), _f("F-002", 52, "set_complete", "major")],
              questions=[_q("Q-01", ["F-001"], 64), _q("Q-02", ["F-002"], 52)])


def _write(tmp_path, body):
    (tmp_path / "prev.json").write_text(PREV.model_dump_json(), encoding="utf-8")
    p = tmp_path / "answers.yaml"
    p.write_text(f"report: {tmp_path / 'prev.json'}\nanswers:\n{body}", encoding="utf-8")
    return str(p)


# --- reading answers.yaml -------------------------------------------------

def test_option_number_and_free_text_answers_are_read(tmp_path):
    prev, given = answers.load(_write(tmp_path, '  Q-01: 2\n  Q-02: "Добавить метод GET /alerts/limit"\n'))
    assert prev.run.agent_version == "v1.1"
    assert [(a.question.id, a.option, a.text) for a in given] == [
        ("Q-01", 2, "вариант 2 — последствие 2"),
        ("Q-02", None, "Добавить метод GET /alerts/limit"),
    ]


@pytest.mark.parametrize("body, error", [
    ("  Q-99: 1\n", "Q-99"),
    ("  Q-01: 3\n", "1–2"),
    ("  Q-01: 0\n", "1–2"),
    ('  Q-01: "   "\n', "Q-01"),
])
def test_bad_answers_stop_before_any_model_call(tmp_path, body, error):
    with pytest.raises(SystemExit, match=error):
        answers.load(_write(tmp_path, body))


# --- turning answers into document edits ----------------------------------

def _revise(edits=(), additions=()):
    resp = answers.RevisionResponse(edits=[answers.LineEdit(**e) for e in edits],
                                    additions=[answers.Addition(**a) for a in additions])
    prev, given = PREV, [answers.Answer(question=PREV.questions[0], option=1, text="по дате совершения")]
    return answers.revise(DOC, given, FakeLLM({answers.RevisionResponse: resp}))


def test_verified_line_edit_replaces_the_line_and_keeps_numbering():
    new_row = L64.replace("Февральский", "Январский")
    revised, applied = _revise(edits=[{"question_id": "Q-01", "line": 64, "quote": "Февральский счётчик вырос",
                                       "new_line": new_row}])
    assert len(revised.lines) == len(DOC.lines)
    assert revised.lines[63] == new_row
    assert [(e.line, e.before, e.after) for e in applied["Q-01"].edits] == [(64, L64, new_row)]


def test_edits_with_wrong_quote_wrong_line_or_broken_table_row_are_dropped():
    revised, applied = _revise(edits=[
        {"question_id": "Q-01", "line": 64, "quote": "такой фразы нет", "new_line": "x"},
        {"question_id": "Q-01", "line": 38, "quote": "Февральский счётчик вырос", "new_line": "x"},  # quote is on 64
        {"question_id": "Q-01", "line": 64, "quote": "Февральский счётчик вырос", "new_line": "| one cell |"},
        {"question_id": "Q-77", "line": 38, "quote": "Месяц определяется по дате", "new_line": "x"},  # not answered
    ])
    assert revised.lines == DOC.lines
    assert applied["Q-01"].edits == []


def test_additions_go_to_the_end_under_one_heading():
    revised, applied = _revise(additions=[{"question_id": "Q-01", "text": "Метод GET /alerts/limit возвращает порог."}])
    assert revised.lines[:len(DOC.lines)] == DOC.lines
    tail = "\n".join(revised.lines[len(DOC.lines):])
    assert "Дополнения по ответам автора" in tail and "(Q-01) Метод GET /alerts/limit" in tail
    assert applied["Q-01"].additions == ["Метод GET /alerts/limit возвращает порог."]


def test_at_most_three_edits_per_answer():
    edits = [{"question_id": "Q-01", "line": n, "quote": DOC.lines[n - 1].strip("* ")[:30], "new_line": DOC.lines[n - 1] + " ✓"}
             for n in (37, 38, 39, 40)]
    _, applied = _revise(edits=edits)
    assert len(applied["Q-01"].edits) == answers.MAX_EDITS_PER_ANSWER == 3


# --- re-check status (pure function) --------------------------------------

def _applied(qid, edited_lines=(), additions=()):
    return answers.Applied(edits=[answers.AppliedEdit(line=n, before="b", after="a") for n in edited_lines],
                           additions=list(additions))


def test_status_closed_when_nothing_with_the_same_criterion_remains_on_affected_lines():
    given = [answers.Answer(question=PREV.questions[0], option=1, text="t")]
    after = [_f("F-010", 90)]  # unrelated place
    [res] = answers.recheck(PREV, given, {"Q-01": _applied("Q-01", [64])}, after)
    assert (res.status, res.remaining_finding_ids, res.new_finding_ids) == ("closed", [], [])
    assert res.original_finding_ids == ["F-001"]


def test_status_remaining_and_other_issues_on_edited_lines():
    given = [answers.Answer(question=PREV.questions[0], option=1, text="t")]
    # same criterion on 38 -> left over; another criterion on edited 64, quoting text the edit kept -> not caused by it
    after = [_f("F-001", 38), _f("F-002", 64, "verifiable", "major")]
    [res] = answers.recheck(PREV, given, {"Q-01": _applied("Q-01", [64])}, after)
    assert (res.status, res.remaining_finding_ids, res.new_finding_ids, res.other_finding_ids) == (
        "remaining", ["F-001"], [], ["F-002"])


def test_status_not_applied_without_edits_or_additions():
    given = [answers.Answer(question=PREV.questions[0], option=1, text="t")]
    [res] = answers.recheck(PREV, given, {"Q-01": _applied("Q-01")}, [])
    assert res.status == "not_applied"


# --- end to end: answers → revised document → full re-check → report section ---

def test_apply_and_recheck_end_to_end(tmp_path):
    from validator import report, segmenter
    from validator.models import FindingList, QuestionList

    prev = PREV.model_copy(update={"run": PREV.run.model_copy(update={"document": "Уведомление (requirements.md)"})})
    (tmp_path / "prev.json").write_text(prev.model_dump_json(), encoding="utf-8")
    ans = tmp_path / "answers.yaml"
    ans.write_text(f"report: {tmp_path / 'prev.json'}\nanswers:\n  Q-01: 1\n", encoding="utf-8")

    new_row = L64.replace("Февральский", "Январский")
    llm = FakeLLM({
        answers.RevisionResponse: answers.RevisionResponse(
            edits=[answers.LineEdit(question_id="Q-01", line=64, quote="Февральский счётчик вырос", new_line=new_row)],
            additions=[]),
        segmenter.SegmentResponse: segmenter.SegmentResponse(requirements=[]),
        FindingList: FindingList(findings=[]),
        QuestionList: QuestionList(questions=[]),
        Verdict: Verdict(ready_for_development=True, ready_for_testing=True, summary="s", top_fixes=[]),
    })
    out = tmp_path / "answered.md"
    rep = answers.apply_and_recheck("docs/requirements.md", str(ans), out, llm)

    revised = (tmp_path / "answered.revised.md").read_text(encoding="utf-8").splitlines()
    assert revised[63] == new_row and len(revised) == len(DOC.lines)
    assert rep.run.document.endswith("(answered.revised.md)")
    [res] = rep.recheck.results
    assert (res.question_id, res.status) == ("Q-01", "closed")
    assert rep.recheck.before == {"critical": 1, "major": 1, "minor": 0} and rep.recheck.after["critical"] == 0

    md = report.render(rep)
    assert "Ответы автора и перепроверка" in md and "закрыто" in md and "Январский счётчик" in md
    assert md.index("Ответы автора") < md.index("Итог")


def test_answers_for_another_document_are_rejected(tmp_path):
    ans = _write(tmp_path, "  Q-01: 1\n")  # PREV.run.document is "d", not this input
    with pytest.raises(SystemExit, match="другому документу"):
        answers.apply_and_recheck("docs/requirements.md", ans, tmp_path / "o.md", FakeLLM())


def test_markdown_heading_marks_are_stripped_from_additions():
    _, applied = _revise(additions=[{"question_id": "Q-01", "text": "#### Метод GET /alerts/getLimit — чтение порога"}])
    assert applied["Q-01"].additions == ["Метод GET /alerts/getLimit — чтение порога"]


def test_finding_quoting_the_new_text_of_an_edited_line_is_a_new_issue_not_a_leftover():
    given = [answers.Answer(question=PREV.questions[0], option=1, text="t")]
    done = answers.Applied(edits=[answers.AppliedEdit(line=64, before="Февральский счётчик вырос",
                                                      after="Январский счётчик вырос, тело — JSON")])
    caused = _f("F-009", 64).model_copy(update={"quote": "тело — JSON"})  # same criterion as F-001, new text
    [res] = answers.recheck(PREV, given, {"Q-01": done}, [caused])
    assert (res.status, res.remaining_finding_ids, res.new_finding_ids) == ("closed", [], ["F-009"])


def test_example_answers_match_their_frozen_report():
    prev, given = answers.load("samples/answers.example.yaml")
    assert prev.run.agent_version == "v1.1"
    assert {a.question.id for a in given} == {"Q-02", "Q-04", "Q-05", "Q-06", "Q-07", "Q-09"}


def test_findings_on_appended_text_are_linked_to_the_answer_that_added_it():
    revised, applied = _revise(additions=[{"question_id": "Q-01", "text": "Метод GET /alerts/limit возвращает порог."}])
    added_line = len(DOC.lines) + 4  # blank, heading, blank, then the item
    assert revised.lines[added_line - 1].startswith("- (Q-01)")
    assert applied["Q-01"].addition_lines == [added_line]

    given = [answers.Answer(question=PREV.questions[0], option=1, text="t")]
    on_addition = _f("F-020", added_line, "complete", "major")
    [res] = answers.recheck(PREV, given, applied, [on_addition])
    assert res.new_finding_ids == ["F-020"]
