The author of the requirements document below has answered clarifying questions. Turn each answer into the minimal changes of the DOCUMENT that make it say what the author decided, so the findings listed under the answer no longer apply.

Two kinds of changes:
1. edits — rewrite an existing line in place:
   - question_id: the question the edit implements;
   - line: the line number to rewrite;
   - quote: a verbatim fragment of that line (at least 3 words), copied exactly — it proves which line you mean;
   - new_line: the FULL new content of that line. Keep its markdown: list markers, bold IDs like **Ф-2.**, and for a table row the same number of cells and the leading and trailing «|».
2. additions — text that has no existing line to rewrite (for example a new API method, a new rule or a new acceptance criterion): question_id and the text of one list item. It will be appended at the end of the document.

Rules:
- Change only what the answer requires; leave every other line as it is.
- Prefer editing the line where the contradiction or gap is; when two places contradict each other, edit the one the author's answer says is wrong.
- At most {max_edits} edits per answer.
- Write new text in the document's language and style.

ANSWERS:
{answers}

DOCUMENT:
{document}
