from validator import grounding
from validator.checks import rules
from validator.models import Document, Requirement


def _doc(text):
    return Document(path="t.md", title="t", lines=text.strip("\n").splitlines())


def _found(doc, reqs=()):
    """Rule findings as they reach the report: grounded, so every quote must exist in the document."""
    findings = rules.check(doc, list(reqs))
    grounded = grounding.ground(doc, [f.model_copy() for f in findings], list(reqs))
    assert len(grounded) == len(findings), "a rule quoted text that is not in the document"
    return grounded


def test_unticked_checklist_is_one_finding_pointing_at_its_first_row():
    doc = _doc("""
| Проверка | Создано | Проверено |
| :--- | :--- | :--- |
| Требование покрывает бизнес-требование | Да / Нет | Да / Нет |
| Требование может быть протестировано | Да / Нет / Не требуется | Да / Нет / Не требуется |
""")
    [f] = _found(doc)
    assert (f.source, f.scope, f.line) == ("rule", "set", 3)
    assert "2" in f.problem  # how many rows are left unticked


def test_table_with_only_empty_rows_points_at_its_header():
    doc = _doc("""
### Блок согласующих

| Подразделение | ФИО ответственного | Подпись |
| :--- | :--- | :--- |
| | | |
""")
    [f] = _found(doc)
    assert (f.source, f.line) == ("rule", 3)


def test_placeholder_text_is_reported_at_its_line():
    doc = _doc("""
### Требования к тестированию
заполняются тестировщиками

### Нефункциональные требования
Время ответа: TBD. Доступность 99,9%.
""")
    found = _found(doc)
    assert [(f.source, f.line) for f in found] == [("rule", 2), ("rule", 5)]
    assert found[1].quote == "Время ответа: TBD."  # the sentence, not the whole line


def test_dash_instead_of_a_value_in_a_field_table():
    doc = _doc("""
| Поле | Значение |
| :--- | :--- |
| **Controller** | AlertsController |
| **Swagger** | — |

| Parameter | Format | DB field |
| :--- | :--- | :--- |
| `result` | string | — |
""")
    # a field/value table asks for a value; in a wider table «—» is a legitimate «not applicable»
    assert [(f.source, f.line) for f in _found(doc)] == [("rule", 4)]


def test_vague_words_in_a_requirement_make_it_unverifiable():
    doc = _doc("""
* **Ф-1.** Порог задаётся от 1 000 до 1 000 000 ₸.
* **Ф-2.** Экран открывается. Уведомление приходит быстро и, по возможности, без задержек.
""")
    reqs = [Requirement(rid="R-01", doc_id="Ф-1", section="S", text=doc.lines[0].strip("* "), line=1),
            Requirement(rid="R-02", doc_id="Ф-2", section="S", text=doc.lines[1].strip("* "), line=2)]
    [f] = _found(doc, reqs)
    assert (f.source, f.scope, f.requirement_ids, f.line) == ("rule", "requirement", ["R-02"], 2)
    assert f.quote == "Уведомление приходит быстро и, по возможности, без задержек."
    assert "быстро" in f.problem and "по возможности" in f.problem


def test_ordinary_requirements_about_filling_fields_are_not_placeholders():
    doc = _doc("""
Если поле «Порог» не заполнено, вернуть 400. Дата операции заполняется автоматически.
""")
    assert rules.check(doc, []) == []


def test_yes_no_as_allowed_values_in_a_parameter_table_is_not_a_checklist():
    doc = _doc("""
| Parameter | Format | Values |
| :--- | :--- | :--- |
| `cardId` | string | 1–64 символа |
| `amount` | integer | 1 000–1 000 000 |
| `enabled` | string | Да / Нет |
""")
    assert rules.check(doc, []) == []


def test_banking_terms_with_vague_stems_are_not_vague():
    doc = _doc("""
* **Ф-5.** Перевод через Систему быстрых платежей проводится, если достаточно средств на счёте.
""")
    reqs = [Requirement(rid="R-01", doc_id="Ф-5", section="S", text=doc.lines[0].strip("* "), line=1)]
    assert rules.check(doc, reqs) == []


def test_a_stray_pipe_line_is_not_a_table():
    doc = _doc("""
| Примечание: порог хранится в тенге.
""")
    assert rules.check(doc, []) == []


def test_repeated_short_placeholders_keep_their_own_lines():
    doc = _doc("""
| Поле | Значение |
| :--- | :--- |
| Swagger | TBD |
| Prod URL | TBD |
""")
    assert sorted(f.line for f in _found(doc)) == [3, 4]


def test_ticked_checklist_is_fine():
    doc = _doc("""
| Проверка | Создано | Проверено |
| :--- | :--- | :--- |
| Требование покрывает бизнес-требование | Да | Нет |
""")
    assert rules.check(doc, []) == []


def test_case_document_formal_defects():
    from validator import loaders
    doc = loaders.load("docs/requirements.md")
    # 57 «заполняются тестировщиками», 72 unticked review checklist, 89 empty approvers block, 110 «Swagger | —»
    reqs = [Requirement(rid=f"R-0{n}", section="S", text=doc.lines[n - 1].strip("* "), line=n) for n in range(37, 41)]
    assert sorted(f.line for f in _found(doc, reqs)) == [57, 72, 89, 110]  # Ф-1..Ф-4 have no vague words
