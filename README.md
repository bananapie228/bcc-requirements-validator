# Requirements Validator Agent

**English** · [Русский](README.ru.md)

An AI agent that statically reviews a software requirements document against ISO/IEC/IEEE 29148:2018
(§5.2.5, §5.2.6) and IEEE Std 830-1998 (§4.3). It splits the document into individual requirements,
checks each one and the set as a whole, asks the document's author clarifying questions, applies the
author's answers as edits and re-checks the result. Every finding quotes the document verbatim, and the
code (not the model) verifies that the quote exists and anchors it to a line.

Built by a team of three at the BCC-HUB × MNU FinTech Hackathon (November 2026) and extended afterwards.
Case: https://github.com/BCC-HUB/ai-requirements-validator-task

> The case document and the generated reports are in Russian, as the case required. Code, comments and
> commits are in English.

## Results

On the case document (a card spending notification feature plus its REST API spec), compared with a
single-prompt baseline on the same model (`gemini-3.6-flash`):

| | Agent | Baseline: whole document, one prompt |
| :--- | :--- | :--- |
| Reference defects found (`eval/golden.yaml`, 29 from manual review) | **25 / 29 (86%)** | 5 / 29 (17%) |
| Key contradictions found | **5 / 5** | 2 / 5 |
| Findings with a quote that is not in the document | 0 (dropped by code) | — |

Key contradictions include an acceptance criterion that contradicts the rule it tests, two requirements
that conflict only in a specific sequence of events, a "save" endpoint defined as `GET`, and a `200`
response carrying an error that the spec elsewhere assigns to `400`.

- **Report on the case document:** [reports/report.md](reports/report.md) (agent `v1.3`): 42 requirements,
  42 findings, 10 questions to the author. The report submitted at the hackathon (agent `v1.0`) is at
  [commit c4d8e36](https://github.com/bananapie228/bcc-requirements-validator/blob/c4d8e36/reports/report.md).
- **Author's answers applied and re-checked:** [reports/report-answered.md](reports/report-answered.md)
  and the revised document [reports/report-answered.revised.md](reports/report-answered.revised.md).
- **Slides** (for `v1.0`, in Russian): [docs/presentation.pdf](docs/presentation.pdf).

## How it works

```
document → read (numbered lines) → split into requirements (LLM)
         → formal checks (no LLM) → per-requirement review (LLM, batches of 8)
         → set review (LLM, 3 narrow passes: contradictions │ scenarios │ completeness)
         → grounding: a finding without a verbatim quote is dropped; the line comes from the match
         → dedup (after sorting by severity)
         → questions to the author (LLM) → verdict (LLM) → Markdown + JSON report
```

Design decisions that made the difference:

- **The model never sets facts the code can check.** The LLM answers only through a structured schema
  (pydantic → JSON schema). IDs, line numbers, scope and source are set by code; unknown criteria and
  quotes that are not in the document are rejected.
- **Three narrow set-level passes instead of one broad one.** Contradictions (every acceptance criterion
  and example is run against the requirements), scenarios (requirements that govern one behaviour are
  walked through concrete event chains: a setting changed mid-period, a refund, a boundary value) and
  completeness. The scenario pass is what catches conflicts no single sentence shows.
- **A hard rule in the verdict.** Any critical finding means "not ready for development", whatever the
  model says; the model is told the rule so its text does not contradict the flags.
- **Formal checks as a safety net** (`validator/checks/rules.py`): unticked checklists, empty tables
  (e.g. an approvers block nobody signed), placeholders instead of content (TBD, "to be filled in by
  testers"), "—" as a field value, vague words in requirements ("quickly", "if possible", "etc.").
  Where the LLM already flagged the same place, its finding stays.
- **One LLM seam.** Modules get an object with `ask(prompt, schema)`: a `Gemini` adapter in production
  (retries, fallback models, on-disk cache) and `FakeLLM` in tests, so the whole pipeline is tested
  offline.

### Questions to the author

The agent asks about decisions only the author can make: which of two conflicting statements is right,
what should happen in an uncovered case, what an ambiguous term means. Each question cites the clause
and line (the quote is verified by code), links the findings it resolves and offers 2–4 answers, each
naming the clause it would change.

### Answers and re-check

The author answers in a YAML file, by option number or in free text
(example: [samples/answers.example.yaml](samples/answers.example.yaml)):

```bash
python -m validator docs/requirements.md reports/report-answered.md --answers samples/answers.example.yaml
```

The agent turns the answers into document edits. An edit replaces a line in place only if the code can
verify it: the quoted text is on that line, and a table row keeps its number of cells. New content is
appended, so line numbers never shift. The revised document then goes through the full pipeline again,
and the report shows each edit (before → after), whether the linked findings are closed, and which new
findings the edits themselves introduced. In the example, five of six answers closed their findings,
and the re-check caught an issue the edits created: a `POST` body that no longer matched the parameter
table.

## Quick start

Python 3.9+ (3.11+ recommended).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # set GEMINI_API_KEY
python -m validator docs/requirements.md reports/report.md
```

**API key.** Get a free key at https://aistudio.google.com/ (Get API key) and put it into `.env`
(`GEMINI_API_KEY=`). The model is set there (`GEMINI_MODEL`) or with `--model`. If the main model is
overloaded or unavailable, the agent falls back to `GEMINI_FALLBACK_MODELS`; the report records the model
that actually answered.

**Free tier.** Google allows 20 requests per day per model per project. A run makes about 12 requests
(about 13 more for the answers re-check). Repeated runs on the same input are served from the `.cache/llm`
cache and use no quota; `--no-cache` disables it.

**Input formats:** PDF, DOCX, MD, TXT. **Output:** the Markdown report at the given path and a `.json`
with the same data next to it.

## Project layout

| Module | Purpose |
| :--- | :--- |
| `validator/models.py` | data contract: Requirement, Finding, Question, Verdict, Report |
| `validator/criteria.py` | 29148 / IEEE 830 criteria |
| `validator/loaders.py` | PDF / DOCX / MD / TXT reading |
| `validator/llm.py` | LLM seam: Gemini adapter (JSON schema, retries, fallback, cache) |
| `validator/segmenter.py` | splitting into requirements |
| `validator/checks/` | `rules` (no LLM), `per_req`, `set_level` |
| `validator/grounding.py` | anchoring quotes to lines, dropping invented ones, dedup |
| `validator/clarify.py` | questions to the author with answer options |
| `validator/answers.py` | author's answers: document edits and re-check |
| `validator/verdict.py` | verdict: can development start |
| `validator/report.py` | report from `templates/report.md.j2` |
| `app.py` | Streamlit web demo on the same pipeline |

Architecture decision records (in Russian):
[ADR-0001](docs/adr/0001-pipeline-architecture.md), pipeline design and what the runs showed;
[ADR-0002](docs/adr/0002-models-and-free-tier.md), model choice and working within the free tier.

## Tests and evaluation

```bash
pytest -q                                  # offline, LLM replaced by FakeLLM
python eval/score.py reports/report.json   # share of reference defects found
```

`eval/golden.yaml` lists 29 reference defects of `docs/requirements.md` from a manual review, 5 of them
key contradictions. A finding counts for a defect by line number plus a marker word. Baseline comparison:

```bash
python eval/baseline.py docs/requirements.md reports/baseline.json
python eval/score.py reports/report.json reports/baseline.json
```

`samples/` has the same document as PDF and DOCX and a second document from another domain
(`samples/password-reset.md`), to check that the agent is not tuned to one file.

## Web demo

```bash
streamlit run app.py
```

Upload a PDF / DOCX / MD / TXT file and press «Проверить» (Check): the page shows the pipeline stages,
findings by severity and the verdict, and lets you download the report as `.md` and `.json`.

## License

The agent's code is under the [MIT License](LICENSE). The case document `docs/requirements.md` and its
derivatives (PDF/DOCX in `samples/`, reports in `reports/`) belong to the organisers of the BCC-HUB × MNU
FinTech Hackathon and are not covered by the MIT License.
