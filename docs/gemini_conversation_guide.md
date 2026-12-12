# How gemini_conversation.py works

Explanation for people. **Not read by the app and never sent to Gemini.**
Table names below are only examples from the Pathfinder database.

`gemini_conversation.py` runs one conversation between Gemini and the
Knowledge Graph per user question, with Python enforcing the rules.

| Who | Does |
|---|---|
| Gemini | understands the question, decides which tables and columns are relevant, spots ambiguity, writes the clarification question and the SQL |
| `knowledge_graph.py` | answers Gemini's lookups with verified facts |
| `gemini_conversation.py` | runs the conversation, checks Gemini's answer against the graph, works out the status, and makes sure every SQL query passes `sql_validation.validate_sql` before it is executed |

Files it reads from `knowledge/`:

| File | Sent to Gemini | When |
|---|---|---|
| `instructions.md` | as its instructions | every request |
| `check_question.md` | added to the instructions | only while a question is being checked |
| `suggestions.md` | as the prompt | "Not sure what to ask?" |
| `tools.md` | as the function declarations (the "tool menu") | every request of a conversation |

## Settings (top of the file)

- `MODEL_NAME`, `TEMPERATURE` - the Gemini model and its temperature.
- `MAX_TURNS` - Gemini replies per user message; each lookup round is one
  reply. On the last allowed reply Gemini may only call `submit_answer`.
- `MAX_CORRECTIONS` - times an answer may be sent back for fixing
  (grounding problems, SQL validation problems and PostgreSQL errors together).
- `GEMINI_TIMEOUT_SECONDS`, `GEMINI_ATTEMPTS` - limits for each request.
  Without them a busy Gemini server can keep one request waiting for many
  minutes (a 20-minute wait ending in "503 UNAVAILABLE: Deadline expired"
  was seen in testing). Each attempt is abandoned after the timeout;
  "server busy" answers (408, 429, 500, 502, 503, 504) and timeouts are
  retried up to `GEMINI_ATTEMPTS` times, waiting 2 s, 4 s, ... (at most 10 s).

## How Gemini function calling works

We describe five "functions" to Gemini (from `knowledge/tools.md`): four
lookups and `submit_answer`. Gemini cannot run them; instead of text it
replies with a request such as

```
function_call: describe_tables(names=["support_ticket"])
```

Python runs `knowledge_graph.describe_tables(...)` and sends the result
back as a "function_response". Gemini reads it and either asks for more,
or calls `submit_answer(...)` with its final, structured answer. The whole
exchange is kept in `history`, so Gemini remembers what it already looked
up - and the user's clarification answers continue the SAME conversation.

`mode="ANY"` forces Gemini to always reply with a function call, so its
final answer always arrives through `submit_answer` in a fixed format
(never as free text that Python would have to interpret).

Gemini 3 models attach hidden "thought signatures" to function calls; the
API requires them to be sent back unchanged, so Gemini's replies are
stored in the history exactly as received. Every function call must be
answered: the reply to the latest `submit_answer` is sent at the start of
the next message (`_reply_to_open_answer`).

## One question, step by step

1. `ask(question)` - user message + schema map sent to Gemini.
2. Gemini makes lookups - `_run_lookup()` answers each one from the graph.
3. Gemini calls `submit_answer` - `review_answer()` checks it:
   1. every table/column/value Gemini "found" must exist (grounding);
   2. the found tables must be joinable through foreign keys;
   3. the status is derived from Gemini's item-by-item evidence;
   4. the answer must be complete for that status.

   Problems are sent back to Gemini in the same conversation (max 2).
4. Status "supported" and running allowed: `run_sql(sql)` - `validate_sql`
   (all 7 checks) - execute. A fixable problem goes back to Gemini (counts
   towards the same max 2); a blocked one stops, nothing runs.
5. Otherwise the explanation / clarification question is shown, and the
   user's reply goes back into the same conversation.

## Checking Gemini's answer - `review_answer`

Python does NOT re-decide what the user meant. It only checks facts that
can be verified against the live database:

- **Grounding** - every "found" table/column exists; a filter value on a
  column with a complete value list is one of those values; every
  ambiguous candidate exists. Catches invented names before any SQL is
  written or run. Unknown names come back with "did you mean" suggestions.
- **Joins** - all found tables can be connected through foreign keys
  (`knowledge_graph.find_join_path`). A question needing unrelated tables
  cannot be answered by one query.
- **Status** - `derive_status(items)`:

  | Items | Status |
  |---|---|
  | any ambiguous | ambiguous |
  | all found | supported |
  | some found, some missing | partially_supported |
  | nothing found (or no items) | unsupported |

  Example: "Show customers with their NPS score" - customers found, NPS
  score missing - partially_supported.
- **Complete** - ambiguous answers need a question + 2 options; supported
  answers need SQL. SQL attached to any other status is discarded:
  incomplete SQL is never kept.

`_normalise_item` tidies each item first: it accepts "table.column" written
in the column field (a common slip) and lower-case statuses.

`Answer.mapped` gives the found items in the format `validate_sql`
expects, e.g. `[{"phrase": "severity", "table": "support_ticket",
"column": "severity"}]`. The validator uses it to check that the SQL uses
everything the user asked for (no silently partial answers) and that
personal columns appear only when they were asked for.

## Follow-up questions - `Answer.follow_ups`

When every item is found, Gemini also fills `follow_ups` in
`submit_answer`: 4-5 questions that go one step further (a breakdown, a
time period, a comparison, a ranking, a linked table), EACH WITH ITS SQL.
The rules are in `knowledge/instructions.md` ("FOLLOW-UP QUESTIONS").
They arrive in the same reply, so they cost no extra Gemini call.

So that every suggestion has an answer in the data:
1. The database map marks tables and views that hold no rows ("NO ROWS",
   found by `knowledge_graph.load_value_hints` with a cheap EXISTS check),
   and known values come from the data, so Gemini can avoid empty data.
2. `review_answer` keeps up to `FOLLOW_UP_CANDIDATES` (question + SQL).
3. After the main query has run, `check_follow_ups` sends each follow-up
   SQL through `run_sql` - the same path as every query: `validate_sql`
   (all 7 checks, personal columns refused), then read-only execution.
   A question is kept only if its query returns real data (not only
   empty, NULL or zero values); at most `MAX_FOLLOW_UPS` are kept. The
   rows are only looked at, never shown, stored or sent to Gemini.
4. The app shows the kept questions under the results as "Explore
   further". A chosen one is still asked as a NEW question and goes
   through the whole flow and every check again.

Follow-ups are checked once per answer (not again when the same question
is asked again) and never after "Check question", because nothing runs then.

## Validating and running SQL - `make_sql_runner`

`run_sql(sql, mapped)` is the ONLY way this app executes SQL. Every call
validates the SQL immediately before executing it - fresh, corrected or
remembered from an earlier run. Nothing is ever stored as "already approved".

`validate_sql` runs the 7 checks of `sql_validation.py`: safety, tables/
columns exist, joins follow foreign keys, filter values, personal data,
everything requested is used, EXPLAIN.

A PostgreSQL error with an SQLSTATE code (e.g. division by zero, timeout)
means the query was at fault, so Gemini may fix it. Without a code the
database is unreachable and retrying cannot help, so it stops.

## The conversation - `Conversation`

```python
conversation = Conversation(client, graph, hints)
outcome = conversation.ask("Which customers are in EMEA?", run_sql)
# later, if Gemini asked something:
outcome = conversation.ask("I mean the ordered amount", run_sql)
# or, after "Check question", run the prepared SQL:
outcome = conversation.run_current(run_sql)
```

Pass `run_sql=None` to understand the question without running anything.

**Check mode.** `ask(..., run_sql=None)` is a check ("Check question", or
a reply to a clarification asked during a check). Only then the extra
instructions of `knowledge/check_question.md` are added. Any action that
may run SQL (`ask` with `run_sql`, `run_current`) switches back to the
normal instructions. Gemini receives the instructions with every
request, so the switch takes effect immediately, within the same
conversation.

**`run_current`** runs the SQL of the current supported answer (after
"Check question", or when the same question is asked again). No Gemini
call is needed unless validation finds something to fix - but the SQL is
always validated again first.

**Outcome states** shown by the app:

| State | Meaning |
|---|---|
| answered | SQL passed every check and ran; columns/rows are set |
| ready | supported, SQL prepared but not run ("Check question") |
| ambiguous | Gemini asks a clarification question |
| partially_supported / unsupported | explanation + alternatives |
| failed | could not be answered safely; `message` says why |

After an API error the conversation is marked `broken` (its history ends
with an unanswered message) and the app starts a new one.

## Example questions - `suggest_questions`

One plain call (no functions): `suggestions.md` + the schema map. The
questions are not pre-approved - a clicked suggestion goes through the
full conversation and every check like any typed question.
