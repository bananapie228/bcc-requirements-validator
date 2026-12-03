from tests.fakes import FakeLLM
from validator import clarify, loaders
from validator.models import Finding, Option, QuestionDraft, QuestionList

DOC = loaders.load("docs/requirements.md")
F2 = "Месяц определяется по дате совершения покупки в Алматы."  # line 38
AC2 = "Покупка 31 января в 23:58 на 4 000 ₸"  # line 64


def _finding(fid, severity, rids, quote, criterion="set_consistent"):
    return Finding(id=fid, scope="set", requirement_ids=rids, criterion=criterion, severity=severity,
                   quote=quote, problem=f"problem {fid}", recommendation="r", line=None)


def _question(fids, quote, n_options=2):
    return QuestionDraft(finding_ids=fids, quote=quote, question="По какой дате считать месяц?",
                         options=[Option(label=f"вариант {i}", consequence="исправить строку 64")
                                  for i in range(n_options)])


FINDINGS = [
    _finding("F-001", "critical", ["R-05", "R-13"], F2),
    _finding("F-002", "major", ["R-07"], "Если она ниже нового порога", criterion="unambiguous"),
    _finding("F-003", "minor", ["R-02"], "Карты → Расходы → Уведомления", criterion="singular"),
]


def test_question_gets_id_line_and_requirements_from_its_findings():
    llm = FakeLLM({QuestionList: QuestionList(questions=[_question(["F-001"], AC2)])})
    [q] = clarify.ask_author(DOC, FINDINGS, llm)

    assert q.id == "Q-01"
    assert "31 января" in DOC.lines[q.line - 1]
    assert q.requirement_ids == ["R-05", "R-13"]  # derived by code, not by the model


def test_drops_questions_with_unknown_findings_invented_quotes_or_too_few_options():
    llm = FakeLLM({QuestionList: QuestionList(questions=[
        _question(["F-999"], AC2),
        _question(["F-001"], "такой фразы в документе нет"),
        _question(["F-001"], AC2, n_options=1),
        _question(["F-002", "F-404"], "Если она ниже нового порога"),
    ])})
    qs = clarify.ask_author(DOC, FINDINGS, llm)
    assert [q.finding_ids for q in qs] == [["F-002"]]


def test_questions_on_critical_findings_come_first():
    llm = FakeLLM({QuestionList: QuestionList(questions=[
        _question(["F-002"], "Если она ниже нового порога"),
        _question(["F-001"], AC2),
    ])})
    assert [q.finding_ids for q in clarify.ask_author(DOC, FINDINGS, llm)] == [["F-001"], ["F-002"]]


def test_only_critical_and_major_findings_are_sent_to_the_model():
    llm = FakeLLM({QuestionList: QuestionList(questions=[])})
    clarify.ask_author(DOC, FINDINGS, llm)
    assert "F-001" in llm.prompts[0] and "F-002" in llm.prompts[0]
    assert "F-003" not in llm.prompts[0]


def test_no_model_call_without_critical_or_major_findings():
    llm = FakeLLM()
    assert clarify.ask_author(DOC, [FINDINGS[2]], llm) == []
    assert llm.prompts == []


def test_question_count_is_capped():
    llm = FakeLLM({QuestionList: QuestionList(questions=[_question(["F-001"], AC2)] * 20)})
    assert len(clarify.ask_author(DOC, FINDINGS, llm)) == clarify.MAX_QUESTIONS


def test_repeated_finding_ids_are_listed_once():
    llm = FakeLLM({QuestionList: QuestionList(questions=[_question(["F-001", "F-001"], AC2)])})
    assert clarify.ask_author(DOC, FINDINGS, llm)[0].finding_ids == ["F-001"]
