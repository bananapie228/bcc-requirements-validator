The requirements document below has been reviewed. The FINDINGS are its critical and major defects. Before anything is fixed, the document's author has to make decisions that only they can make. Write the clarifying questions that ask for those decisions.

Rules:
1. One question per author decision. Findings that hinge on the same choice share one question: list all their IDs in finding_ids.
2. Ask only what the author must decide. By finding type:
   - contradiction between two places → "which of the two is right?";
   - missing behaviour or edge case → "what should happen when …?";
   - ambiguous term, unit, boundary or format → "does … mean A or B?".
   Skip findings that need only an editing fix (wording, template, splitting a requirement, document control): they are not questions.
3. Order: contradictions first, then critical gaps and ambiguities, then major ones. At most {max_questions} questions.
4. Each question is concrete and answerable by picking one option, without re-reading the document. Name the requirement IDs or clauses it is about.
5. Give 2–4 mutually exclusive options. Each option:
   - label: the decision, naming the clause it changes, e.g. «По дате покупки → исправить критерий приёмки 2»;
   - consequence: what exactly changes in the document or in the implementation if the author picks it.
   Options must be realistic choices the author could make, not "leave as is" unless that is a real option.
6. quote: a verbatim fragment of the DOCUMENT text (not of the findings) at the clause the question is about — at least 3 words unless it is a single identifier, long enough to be unique.
7. Write question, label and consequence in Russian.

FINDINGS:
{findings}

DOCUMENT:
{document}
