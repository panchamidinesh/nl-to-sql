# PATHFINDER NL-to-SQL — v2 (LLM-driven)

A Streamlit app that answers business questions about the Pathfinder
PostgreSQL database. It was rebuilt around one idea:

> **Gemini explores, the Knowledge Graph supplies facts, Python enforces.**

The previous version is untouched in `../nl_sql_claude`.

## How a question is answered

```
 You type a question
        │
        ▼
 Python keyword match (knowledge_graph.question_preview) ── NO Gemini call
   which words match tables / columns / known values → diagram of those
   tables, shown at once and kept even if Gemini fails (e.g. 503)
        │
        ▼
 app.py ── starts a Conversation (gemini_conversation.py)
        │   system instruction = knowledge/instructions.md
        │                        + live database map (knowledge_graph.schema_map)
        ▼
 Gemini ◀──── function calls ────▶ Knowledge Graph (knowledge_graph.py)
   list_tables · search_schema · describe_tables · join_path
   (Gemini asks; Python answers from the live schema; nothing is invented)
        │
        ▼
 Gemini calls submit_answer: every requested item marked
 found / missing / ambiguous, plus the SQL when everything is found
        │
        ▼
 Python reviews the answer (gemini_conversation.review_answer)
   • found tables/columns/values really exist          ┐ problems go back to
   • the tables can be joined through foreign keys      │ Gemini in the same
   • status worked out from the items                   │ conversation
   • answer complete for that status                    ┘ (max 2 corrections)
        │
        ├─ ambiguous / partial / unsupported → explanation, clarification
        │     options or alternative questions; NO SQL is kept or run.
        │     Your reply continues the same conversation.
        ▼
 supported → sql_validation.validate_sql (all 7 checks) ─ fixable → back to Gemini
        │                                               └ blocked → stop
        ▼
 database.execute_read_query (read-only session, 10 s timeout, rollback)
        ▼
 Results + what was understood + lookups + SQL checks + graph diagram
 + "Explore further": follow-up questions Gemini wrote in the same answer
   (no extra call), each with its SQL. Python validates and runs every
   follow-up SQL read-only and shows only those that return data (max 4).
   "Ask this" runs one as a NEW question through the whole flow above;
   "Edit before asking" only fills the question box.
```

How the status is decided (Python, from Gemini's evidence):

| Items | Status | What happens |
|---|---|---|
| all found | supported | SQL validated, then executed |
| any ambiguous | ambiguous | clarification question + options |
| some found, some missing | partially supported | what can/can't be answered + alternatives |
| nothing found | unsupported | why + alternatives |

## Files

| File | Responsibility |
|---|---|
| `app.py` | Streamlit screen: sidebar, buttons, starting/continuing conversations, displaying results. No question-understanding logic. |
| `gemini_conversation.py` | Builds the function declarations from `knowledge/tools.md`, the Gemini conversation loop, `review_answer` (grounding + status), `make_sql_runner` (the only path to execution), example questions. |
| `knowledge_graph.py` | Builds the graph from PostgreSQL's catalogue (tables, columns, keys, **comments**), reads real category values, computes join paths, answers Gemini's lookups, detects schema changes. |
| `sql_validation.py` | The final gate. **Unchanged copy** from nl_sql_claude. |
| `sql_safety.py` | Read-only safety check. **Unchanged copy.** |
| `database.py` | `get_connection` (unchanged) + `execute_read_query` (moved here from the old app.py, same behaviour). |
| `knowledge/instructions.md` | Generic instructions for Gemini: how to analyse, when to ask, SQL rules. No table names. |
| `knowledge/check_question.md` | Extra instructions added **only** for "Check question" (and replies during a check): restate the request, list assumptions, still prepare the SQL. Generic, no table names. |
| `knowledge/suggestions.md` | Prompt for "Not sure what to ask?". |
| `knowledge/tools.md` | The functions Gemini may call (names, descriptions, fields). **Sent to Gemini** as its tool menu with every request. Generic, no table names. |
| `docs/gemini_conversation_guide.md` | Full explanation of `gemini_conversation.py`, for people. Not used by the app. |
| `knowledge/graph_settings.md` | Settings of `knowledge_graph.py` (limits, personal-data tag, stop words). Read by Python, **not** sent to Gemini. |
| `knowledge/catalogue_queries.md` | The read-only catalogue SQL `knowledge_graph.py` runs to read the database structure. Read by Python, **not** sent to Gemini. |
| `knowledge/knowledge_graph_guide.md` | Full explanation of `knowledge_graph.py` with examples, for people. Not used by the app. |
| `sql/08_comments.sql` | Business descriptions as PostgreSQL comments. **Not applied yet** — see below. |
| `tests/` | 85 automated tests (fake Gemini, fake database) + `live_check.py` for the real services. |

**When Gemini is busy.** Each Gemini request is limited to 60 seconds
and retried up to 3 times on "server busy" answers (408/429/5xx) —
`GEMINI_TIMEOUT_SECONDS` / `GEMINI_ATTEMPTS` in `gemini_conversation.py`.
If it still fails, the screen keeps the keyword match, Gemini's lookups
so far and the diagram; no SQL is generated or run.

## Running

Docker container with PostgreSQL running (port 5433), then:

```
cd C:\Users\ADMIN\OneDrive\Desktop\PROJECTS\PATHFINDERS\nl_to_sql_postgres\diff_sql_claude
..\venv\Scripts\activate
python -m streamlit run app.py
```

Enter the Gemini API key and the PostgreSQL password in the sidebar, as before.

## Business descriptions (`sql/08_comments.sql`)

The Knowledge Graph reads `COMMENT ON TABLE/COLUMN` from the database, so
business meaning is maintained with the schema rather than in Markdown.
The file has **not** been run. Each comment is labelled:

- `[SCHEMA]` – follows from the schema itself (CHECK constraints, view definitions).
- `[CONFIRM]` – carried over from nl_sql_claude's `table_descriptions.md`
  (written during development, never reviewed by a business owner).
- `[PERSONAL]` – marks personal data.

After reviewing it:

```
docker exec -i pathfinder-postgres psql -U pathfinder_user -d pathfinder_db < sql/08_comments.sql
```

The app works without it, but Gemini then only sees names, types, keys
and values. The app notices the new comments automatically (schema
signature) — no restart or reload needed.

## Tests

```
cd diff_sql_claude
python -m unittest discover -s tests -v
```

| Suite | Tests | What it proves |
|---|---|---|
| `test_knowledge_graph.py` | 26 | tables without rows are marked in the map; graph built from the catalogue; personal columns never read; join paths avoid audit/staff shortcuts; lookups; every comment in 08 refers to a real table/column; settings and queries read correctly from the MD files |
| `test_gemini_conversation.py` | 37 | status derivation; follow-ups kept only for supported answers and only when their SQL passes the checks and returns data; grounding; corrections in the same conversation; give-up after 2; blocked SQL never runs; check→run without Gemini; function-calling protocol (ids, history, forced submit on the last turn) |
| `test_sql_validation.py` | 7 | the gate is byte-identical to nl_sql_claude and works on the new graph |
| `test_app.py` | 15 | full Streamlit flows: ask, follow-ups (Ask this runs the full flow, Edit only fills the box, none without an answer), ask again (0 Gemini calls, re-validated), check→ask, clarification option and typed reply, partial with alternatives, schema change, suggestions, Gemini error (word match + diagram still shown) |

`python tests/live_check.py` runs five questions against the **real**
Gemini and database (asks for both credentials). Do this first: function
calling with `gemini-3.8-flash` has not yet been tried against the real API.

## Compared with nl_sql_claude

Kept: same sidebar inputs, model and temperature; Check question / Ask
Gemini / Not sure what to ask?; question-specific graph diagram and table
details; SQL checks per version; up to 2 corrections; read-only execution;
asking again re-validates without a new Gemini call; reload button.

Changed:
- Understanding, relevance, ambiguity and clarification are decided by
  Gemini; Python checks facts only. About 30 functions of word matching,
  table ranking, catalogue building, understanding validation and
  suggestion validation are gone. The function count itself fell less
  (75 → 68 including the unchanged validator), because the new code is
  split into small, single-purpose helpers: lookups, display and the
  conversation loop.
- Clarification replies continue the same Gemini conversation.
- Suggested questions are not pre-validated — they go through the full
  flow when you ask them.
- Category values are found from the data (≤ 10 short values) instead of
  a list of column-name patterns.
- Schema changes are detected automatically.
- Table descriptions come from database comments, not Markdown.

Removed: curated fallback questions (`sample_questions.md`); if Gemini
cannot produce examples, the app says so.

Code size (lines of code, excluding comments, docstrings and blank lines):

| | nl_sql_claude | v2 |
|---|---|---|
| app.py | 1,703 | 325 |
| other modules (excl. unchanged `sql_validation.py`) | 223 | 947 |
| sql_validation.py | 367 | 367 |
| **total** | **2,293** | **1,639** |
| Markdown | 8 files, 532 lines | 2 files, 109 lines |

## Known limitations

- Not yet run against the real Gemini API or the real database.
- Each lookup round is one more Gemini call (typically 1–3 per question
  with the full map; more for large schemas).
- Python cannot verify that a real column was used with the right
  *meaning*, or that Gemini listed every item — "what I understood" and
  the mapping table are shown so the user can see it.
- A view and a table cannot be combined in one query (views have no
  foreign keys) — same as before.
- Category values are read once per graph; use "Reload database
  structure" after the data changes.
