"""python -m validator <document> <report.md> [--model ID] [--no-cache] [--answers answers.yaml]"""
import argparse
import sys
from pathlib import Path

from . import answers, config, pipeline, report
from .llm import Gemini


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m validator", description="Проверка документа требований")
    ap.add_argument("input", help="документ требований: .pdf, .docx, .md, .txt")
    ap.add_argument("output", help="куда записать отчёт (.md); рядом ляжет .json")
    ap.add_argument("--model", default=config.MODEL, help=f"ID модели Gemini (по умолчанию {config.MODEL})")
    ap.add_argument("--no-cache", action="store_true", help="не брать ответы LLM из кэша")
    ap.add_argument("--answers", help="ответы автора на вопросы из прошлого отчёта (yaml): "
                                      "агент внесёт правки в документ и проверит его заново")
    a = ap.parse_args()
    llm = Gemini(a.model, config.API_KEY, use_cache=not a.no_cache, fallbacks=config.FALLBACK_MODELS)

    out = Path(a.output)
    stage = lambda s: print(f"→ {s}", file=sys.stderr)  # noqa: E731
    if a.answers:
        rep = answers.apply_and_recheck(a.input, a.answers, out, llm, on_stage=stage)
    else:
        rep = pipeline.run(a.input, llm, on_stage=stage)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report.render(rep), encoding="utf-8")
    out.with_suffix(".json").write_text(rep.model_dump_json(indent=2), encoding="utf-8")
    print(f"Отчёт: {out}  (требований {len(rep.requirements)}, нарушений {len(rep.findings)})", file=sys.stderr)


if __name__ == "__main__":
    main()
