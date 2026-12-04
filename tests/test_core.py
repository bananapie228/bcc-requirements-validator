from validator import grounding, loaders, report
from validator.models import Finding, Report, RunInfo, Verdict

DOC = loaders.load("docs/requirements.md")


def test_md_loads_with_title():
    assert DOC.title == "Уведомление о расходах по карте"
    assert any("Ф-3" in line for line in DOC.lines)


def test_locate_ignores_markdown_and_spacing():
    line = grounding.locate(DOC, "Ф-1. Держатель  активной карты KZT")
    assert line is not None and "Ф-1" in DOC.lines[line - 1]


def test_locate_spans_lines_and_rejects_invented_quotes():
    assert grounding.locate(DOC, "Сервис передаёт push на отправку в течение минуты") is not None
    assert grounding.locate(DOC, "Система должна работать быстро") is None


def _finding(quote):
    return Finding(scope="requirement", requirement_ids=["R-01"], criterion="verifiable",
                   severity="critical", quote=quote, problem="p", recommendation="r")


def test_ground_drops_hallucinated_findings():
    kept = grounding.ground(DOC, [_finding("REST type"), _finding("нет такого текста")])
    assert [f.quote for f in kept] == ["REST type"]


def test_report_renders_all_sections():
    f = _finding("REST type")
    f.id, f.line = "F-001", 1
    rep = Report(run=RunInfo(document="d", date="t", model="m", agent_version="v"),
                 requirements=[], findings=[f],
                 verdict=Verdict(ready_for_development=False, ready_for_testing=False, summary="s", top_fixes=[]))
    md = report.render(rep)
    for n in range(1, 7):
        assert f"## {n}." in md
    assert "F-001" in md


def test_ground_drops_unknown_criterion():
    f = _finding("REST type")
    f.criterion = "made_up"
    assert grounding.ground(DOC, [f]) == []


def test_pipeline_end_to_end_with_fake_llm():
    from tests.fakes import FakeLLM
    from validator import pipeline, segmenter
    from validator.models import FindingDraft, FindingList, Option, QuestionDraft, QuestionList

    seg = segmenter.SegmentResponse(requirements=[segmenter.SegmentItem(
        doc_id="Ф-3", section="Функциональные требования",
        text="На карту приходится максимум один такой push за календарный месяц.")])
    real = FindingDraft(requirement_ids=["R-01"], criterion="set_consistent", severity="critical",
                        quote="максимум один такой push за календарный месяц", problem="p", recommendation="r")
    invented = real.model_copy(update={"quote": "push отправляется дважды"})
    llm = FakeLLM({
        segmenter.SegmentResponse: seg,
        FindingList: FindingList(findings=[real, invented]),
        Verdict: Verdict(ready_for_development=True, ready_for_testing=True, summary="s", top_fixes=[]),
        QuestionList: QuestionList(questions=[QuestionDraft(
            finding_ids=["F-001"], quote="максимум один такой push за календарный месяц",
            question="Сбрасывать ли лимит push после смены порога?",
            options=[Option(label="Да → исправить Ф-3", consequence="c1"),
                     Option(label="Нет → исправить Ф-4", consequence="c2")])]),
    })

    rep = pipeline.run("docs/requirements.md", llm)

    assert rep.run.model == "fake"
    assert [r.doc_id for r in rep.requirements] == ["Ф-3"]
    # both passes get [real, invented]: per_req rejects the set-level criterion,
    # grounding drops the invented quote, so one set finding survives
    llm_findings = [f for f in rep.findings if f.source == "llm"]
    assert [(f.id, f.scope) for f in llm_findings] == [("F-001", "set")]
    assert {f.quote for f in llm_findings} == {real.quote}
    assert any(f.source == "rule" for f in rep.findings)  # formal checks run in the same pipeline
    assert not rep.verdict.ready_for_development
    assert [(q.id, q.finding_ids, q.requirement_ids) for q in rep.questions] == [("Q-01", ["F-001"], ["R-01"])]
    md = report.render(rep)
    assert "F-001" in md
    assert "Вопросы автору ТЗ" in md and "Сбрасывать ли лимит push" in md and "Нет → исправить Ф-4" in md
    # «Итог» stays the last section
    assert md.index("Вопросы автору ТЗ") < md.index("Итог")


def test_locate_prefers_match_at_or_after_hint_line():
    first = grounding.locate(DOC, "Да / Нет")
    later = grounding.locate(DOC, "Да / Нет", near=first + 5)
    assert later >= first + 5


def test_dedup_drops_requirement_finding_already_reported_by_set_pass():
    a = _finding("REST type")
    a.line = 1
    b = a.model_copy(update={"scope": "set", "criterion": "set_consistent", "requirement_ids": ["R-01", "R-02"]})
    dup = a.model_copy()
    assert grounding.dedup([a, b, dup]) == [b]


def test_dedup_collapses_set_findings_on_same_place_across_criteria():
    a = _finding("REST type").model_copy(update={"scope": "set", "criterion": "set_consistent", "line": 1})
    b = a.model_copy(update={"criterion": "traceable"})
    assert grounding.dedup([a, b]) == [a]


def test_dedup_collapses_one_contradiction_quoted_from_both_sides():
    a = _finding("REST type").model_copy(update={"scope": "set", "criterion": "set_consistent", "line": 1,
                                                  "requirement_ids": ["R-05", "R-13"]})
    b = a.model_copy(update={"quote": "Authorization", "line": 2, "requirement_ids": ["R-13", "R-05"]})
    unrelated_gap = a.model_copy(update={"criterion": "set_complete", "requirement_ids": [], "quote": "Swagger", "line": 3})
    assert grounding.dedup([a, b, unrelated_gap]) == [a, unrelated_gap]


def test_dedup_rule_finding_yields_to_llm_finding_on_the_same_place():
    """Rules are a safety net: where the LLM already flagged the same quote, its criterion (chosen in context) stays."""
    rule = _finding("Swagger").model_copy(update={"scope": "set", "criterion": "set_complete", "severity": "major",
                                                  "source": "rule", "line": 3, "requirement_ids": []})
    llm = rule.model_copy(update={"criterion": "modifiable", "severity": "minor", "source": "llm"})
    elsewhere = rule.model_copy(update={"quote": "REST type", "line": 1})
    assert grounding.dedup([elsewhere, rule, llm]) == [elsewhere, llm]


def test_pipeline_keeps_the_more_severe_of_duplicate_set_findings():
    from tests.fakes import FakeLLM
    from validator import pipeline, segmenter
    from validator.checks import set_level
    from validator.models import FindingDraft, FindingList

    seg = segmenter.SegmentResponse(requirements=[segmenter.SegmentItem(
        doc_id="Ф-3", section="S", text="На карту приходится максимум один такой push за календарный месяц.")])
    minor = FindingDraft(requirement_ids=["R-01"], criterion="set_consistent", severity="minor",
                         quote="максимум один такой push", problem="minor one", recommendation="r")
    critical = minor.model_copy(update={"severity": "critical", "quote": "за календарный месяц", "problem": "critical one"})

    class PerPass(FakeLLM):  # consistency pass says minor, interactions pass says critical
        def ask(self, prompt, schema, system=""):
            if schema is FindingList:
                self.prompts.append(prompt)
                drafts = [critical] if "scenario" in prompt else [minor] if "acceptance criterion" in prompt else []
                return FindingList(findings=drafts)
            return super().ask(prompt, schema, system)

    from validator.models import QuestionList
    llm = PerPass({segmenter.SegmentResponse: seg, QuestionList: QuestionList(questions=[]),
                   Verdict: Verdict(ready_for_development=True, ready_for_testing=True, summary="s", top_fixes=[])})
    rep = pipeline.run("docs/requirements.md", llm)
    assert [f.problem for f in rep.findings if f.source == "llm"] == ["critical one"]


def test_report_from_before_the_clarification_pass_still_loads_and_renders():
    """The v1.0 report.json has no questions: the demo loads it, and the report must not claim there are none."""
    import json
    data = json.load(open("reports/report.json", encoding="utf-8"))
    for newer in ("questions", "recheck"):  # fields a v1.0 report.json does not have
        data.pop(newer, None)
    rep = Report.model_validate(data)
    assert rep.questions == [] and rep.recheck is None
    md = report.render(rep)
    assert "Вопросы автору ТЗ" not in md and "## 6. Итог" in md
