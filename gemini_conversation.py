"""
gemini_conversation.py - one conversation between Gemini and the
Knowledge Graph per user question, with Python enforcing the rules.

Gemini understands the question and writes the SQL; knowledge_graph
answers its lookups; this module checks every answer, works out the
status and makes sure SQL passes validate_sql before it is executed.

Reads knowledge/instructions.md, check_question.md, suggestions.md and
tools.md. Full explanation: docs/gemini_conversation_guide.md.
"""

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import psycopg2
from google import genai
from google.genai import types

import knowledge_graph as kg
from database import execute_read_query
from sql_validation import Problem, ValidationResult, validate_sql


MODEL_NAME = "gemini-3.5-flash-lite"
TEMPERATURE = 0.2

# Gemini replies per user message; on the last one only submit_answer is allowed.
MAX_TURNS = 8

# Times an answer may be sent back for fixing (all kinds of problems together).
MAX_CORRECTIONS = 2

# Follow-up questions: how many of Gemini's suggestions are tried (each is
# validated and run read-only), and how many that return data are shown.
FOLLOW_UP_CANDIDATES = 5
MAX_FOLLOW_UPS = 4

# Each request is abandoned after GEMINI_TIMEOUT_SECONDS; "server busy"
# answers and timeouts are retried, GEMINI_ATTEMPTS attempts in total.
GEMINI_TIMEOUT_SECONDS = 30000
GEMINI_ATTEMPTS = 3

KNOWLEDGE_DIR = Path(__file__).resolve().parent / "knowledge"


def make_client(api_key):
    """The Gemini client used by the app, with the limits above."""
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=GEMINI_TIMEOUT_SECONDS * 1000,      # milliseconds
            retry_options=types.HttpRetryOptions(
                attempts=GEMINI_ATTEMPTS,
                initial_delay=2.0,
                max_delay=10.0,
                http_status_codes=[408, 429, 500, 502, 503, 504],
            ),
        ),
    )

STATUSES = ("supported", "ambiguous", "partially_supported", "unsupported")


# ============================================================
# 1. INSTRUCTION FILES
# ============================================================

def load_instructions(name):
    """Text of knowledge/<name>.md without its leading <!-- note -->."""
    path = KNOWLEDGE_DIR / f"{name}.md"
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise FileNotFoundError(f"Cannot read {path}: {error}") from error
    if text.startswith("<!--") and "-->" in text:
        text = text.split("-->", 1)[1]
    return text.strip()


# ============================================================
# 2. THE FUNCTIONS GEMINI MAY CALL (from knowledge/tools.md)
# ============================================================

TOOL_NAMES = ["list_tables", "search_schema", "describe_tables", "join_path",
              "submit_answer"]
FIELD_LINE = re.compile(r"^- (\w+) \(([^)]*)\):\s*(.*)$")


def _tool_blocks(text):
    """{name: (description, [(field, kind, description)])} per '## name'."""
    blocks = {}
    for chunk in re.split(r"^## ", text, flags=re.MULTILINE)[1:]:
        name, *lines = chunk.splitlines()
        description, fields = [], []
        for line in lines:
            match = FIELD_LINE.match(line)
            if match:
                fields.append(list(match.groups()))
            elif line.startswith("  ") and fields:      # continued description
                fields[-1][2] = f"{fields[-1][2]} {line.strip()}".strip()
            elif line.strip() and not fields:
                description.append(line.strip())
            elif line.strip():
                raise ValueError(f"knowledge/tools.md, '{name.strip()}': "
                                 f"cannot read the line '{line.strip()}'.")
        blocks[name.strip()] = (" ".join(description), fields)
    return blocks


def _object_schema(fields, object_types):
    """OBJECT schema for a list of (field, kind, description)."""
    properties, required = {}, []
    for name, kind, description in fields:
        kind, *options = [part.strip() for part in kind.split(";")]
        if kind == "text":
            schema = {"type": "STRING"}
        elif kind == "list of text":
            schema = {"type": "ARRAY", "items": {"type": "STRING"}}
        elif kind.startswith("list of ") and kind[8:] in object_types:
            schema = {"type": "ARRAY",
                      "items": _object_schema(object_types[kind[8:]][1], object_types)}
        else:
            raise ValueError(f"knowledge/tools.md: unknown kind '{kind}' of field '{name}'.")
        for option in options:
            if option.startswith("one of:"):
                schema["enum"] = [v.strip() for v in option[7:].split(",")]
            elif option == "required":
                required.append(name)
        if description:
            schema["description"] = description
        properties[name] = schema
    result = {"type": "OBJECT", "properties": properties}
    if required:
        result["required"] = required
    return result


def load_tools():
    """Gemini's tool menu (function declarations) from knowledge/tools.md."""
    text = load_instructions("tools")
    parts = re.split(r"^# (Functions|Types)\s*$", text, flags=re.MULTILINE)
    groups = {parts[i]: _tool_blocks(parts[i + 1]) for i in range(1, len(parts), 2)}
    functions, object_types = groups.get("Functions", {}), groups.get("Types", {})
    missing = [name for name in TOOL_NAMES if name not in functions]
    if missing:
        raise ValueError(f"knowledge/tools.md is missing functions: {', '.join(missing)}")
    return types.Tool(function_declarations=[
        types.FunctionDeclaration(
            name=name, description=functions[name][0],
            parameters=_object_schema(functions[name][1], object_types))
        for name in TOOL_NAMES
    ])


TOOLS = load_tools()


# ============================================================
# 3. CHECKING GEMINI'S ANSWER (grounding + status derivation)
# ============================================================

@dataclass
class Answer:
    """Gemini's submit_answer after Python's review."""

    understood: str = ""
    items: list = field(default_factory=list)
    status: str = "unsupported"         # derived by Python, see derive_status
    explanation: str = ""
    clarification_question: str = ""
    options: list = field(default_factory=list)
    alternatives: list = field(default_factory=list)
    follow_ups: list = field(default_factory=list)   # checked questions (shown)
    follow_up_candidates: list = field(default_factory=list)  # {question, sql}
    follow_ups_checked: bool = False
    sql: str = ""
    problems: list = field(default_factory=list)   # sent back to Gemini
    notes: list = field(default_factory=list)      # shown to the user

    @property
    def mapped(self):
        """Found items in the format validate_sql expects."""
        return [
            {"phrase": i["phrase"], "table": i["table"], "column": i.get("column") or None}
            for i in self.items if i["status"] == "found" and i.get("table")
        ]

    @property
    def tables(self):
        return sorted({m["table"] for m in self.mapped})


def derive_status(items):
    """Overall status from the items: ambiguous > supported > partial > unsupported."""
    statuses = {item["status"] for item in items}
    if "ambiguous" in statuses:
        return "ambiguous"
    if "found" in statuses and "missing" not in statuses:
        return "supported"
    if "found" in statuses:
        return "partially_supported"
    return "unsupported"


def _clean_text(value):
    return str(value or "").strip()


def _clean_list(values, limit=5):
    seen = []
    for value in values or []:
        text = _clean_text(value)
        if text and text not in seen:
            seen.append(text)
    return seen[:limit]


def _strip_sql(text):
    """Remove ```sql fences Gemini sometimes adds."""
    text = _clean_text(text)
    for prefix in ("```sql", "```"):
        text = text.removeprefix(prefix)
    return text.removesuffix("```").strip()


def _clean_follow_ups(values):
    """Gemini's follow_ups as [{"question", "sql"}]: both filled, no repeats."""
    cleaned, seen = [], set()
    for value in values or []:
        if not isinstance(value, dict):
            continue
        question, sql = _clean_text(value.get("question")), _strip_sql(value.get("sql"))
        key = question.lower()
        if question and sql and key not in seen:
            seen.add(key)
            cleaned.append({"question": question, "sql": sql})
    return cleaned[:FOLLOW_UP_CANDIDATES]


def _normalise_item(raw):
    """Tidy one item; accepts 'table.column' written in the column field."""
    item = {key: raw.get(key) for key in (
        "phrase", "role", "status", "table", "column", "value", "reason")}
    item = {k: _clean_text(v) for k, v in item.items()}
    item["status"] = item["status"].lower()
    item["candidates"] = [
        {k: _clean_text(c.get(k)) for k in ("table", "column", "meaning")}
        for c in (raw.get("candidates") or []) if isinstance(c, dict)
    ]
    if "." in item["column"] and not item["table"]:
        item["table"], item["column"] = item["column"].split(".", 1)
    elif item["column"].startswith(item["table"] + ".") and item["table"]:
        item["column"] = item["column"].split(".", 1)[1]
    return item


def _check_reference(graph, table, column, label):
    """Problem text if table/column does not exist in the graph, else None."""
    if table not in graph:
        close = kg._did_you_mean(table, graph.nodes)
        return (f"{label}: table '{table}' does not exist"
                + (f" (did you mean {', '.join(close)}?)" if close else "") + ".")
    if column and not kg.get_column(graph, table, column):
        names = [c["name"] for c in graph.nodes[table]["columns"]]
        close = kg._did_you_mean(column, names)
        return (f"{label}: column '{table}.{column}' does not exist"
                + (f" (did you mean {', '.join(close)}?)" if close else "") + ".")
    return None


def review_answer(args, graph, hints):
    """
    Turn submit_answer's arguments into an Answer and check the facts:
    grounding, joins, status, completeness. Problems go to answer.problems.
    """
    answer = Answer(
        understood=_clean_text(args.get("understood")),
        explanation=_clean_text(args.get("explanation")),
        clarification_question=_clean_text(args.get("clarification_question")),
        options=_clean_list(args.get("options"), 4),
        alternatives=_clean_list(args.get("alternatives"), 5),
        follow_up_candidates=_clean_follow_ups(args.get("follow_ups")),
        sql=_strip_sql(args.get("sql")),
    )

    for raw in args.get("items") or []:
        if not isinstance(raw, dict):
            continue
        item = _normalise_item(raw)
        if item["status"] not in ("found", "missing", "ambiguous"):
            answer.problems.append(
                f"Item '{item['phrase']}': status must be found, missing or ambiguous."
            )
            continue
        answer.items.append(item)

        label = f"Item '{item['phrase']}'"
        if item["status"] == "found":
            if not item["table"]:
                answer.problems.append(f"{label}: a found item needs a table.")
                continue
            problem = _check_reference(graph, item["table"], item["column"], label)
            if problem:
                answer.problems.append(problem)
                continue
            hint = hints.get(f"{item['table']}.{item['column']}")
            if (item["value"] and hint and hint.get("complete")
                    and item["value"] not in hint["values"]):
                answer.problems.append(
                    f"{label}: '{item['value']}' is not a stored value of "
                    f"{item['table']}.{item['column']}. Known values: "
                    f"{', '.join(hint['values'])}. Use one of them, or mark the "
                    f"item missing."
                )
        elif item["status"] == "ambiguous":
            for candidate in item["candidates"]:
                if candidate["table"]:
                    problem = _check_reference(
                        graph, candidate["table"], candidate["column"], label)
                    if problem:
                        answer.problems.append(problem)
            if len(item["candidates"]) < 2:
                answer.problems.append(
                    f"{label}: an ambiguous item needs at least two candidates."
                )

    # Joins: only meaningful once the names are known to exist.
    if not answer.problems and len(answer.tables) > 1:
        if kg.find_join_path(graph, answer.tables) is None:
            answer.problems.append(
                "The tables " + ", ".join(answer.tables) + " cannot be connected "
                "through foreign keys. Use join_path, choose tables that are "
                "linked, or mark the unreachable information as missing."
            )

    answer.status = derive_status(answer.items)

    if answer.status == "ambiguous" and (
            not answer.clarification_question or len(answer.options) < 2):
        answer.problems.append(
            "The question is ambiguous: provide clarification_question and at "
            "least two options."
        )

    if answer.status == "supported" and not answer.sql:
        answer.problems.append("Every item is found: write the SQL.")

    # Follow-ups are only offered after a fully answerable question. Their
    # SQL is checked and run later (check_follow_ups), once the main query
    # has run; a clicked follow-up is still asked as a new question.
    if answer.status != "supported":
        answer.follow_up_candidates = []

    if answer.status != "supported" and answer.sql:
        answer.sql = ""
        answer.notes.append(
            f"SQL from Gemini was discarded because the status is {answer.status}."
        )

    return answer


# ============================================================
# 4. VALIDATING AND RUNNING SQL (the final gate)
# ============================================================

@dataclass
class RunResult:
    """What happened when one SQL text went through the gate."""

    sql: str
    validation: ValidationResult
    columns: list = None
    rows: list = None
    feedback: str = ""   # fixable problems, to send back to Gemini
    blocked: str = ""    # unfixable problem: stop, nothing runs

    @property
    def ok(self):
        return self.rows is not None


def make_sql_runner(graph, hints, db_password, validate=None, execute=None):
    """run_sql(sql, mapped): the ONLY path to execution; validates every time."""

    def run_sql(sql, mapped):
        check = validate or validate_sql
        execute_query = execute or execute_read_query
        validation = check(sql, graph, hints, {"mapped": mapped}, db_password)

        if validation.blocked:
            return RunResult(sql, validation, blocked=" ".join(
                p.message for p in validation.problems if not p.fixable))

        if not validation.ok:
            return RunResult(sql, validation, feedback=validation.feedback())

        try:
            columns, rows = execute_query(db_password, sql)
        except psycopg2.Error as error:
            message = (getattr(error, "pgerror", None) or str(error)).strip()
            # With an SQLSTATE code the query was at fault (Gemini may fix
            # it); without one the database is unreachable.
            validation.problems.append(Problem(
                "explain", f"PostgreSQL error while running: {message}",
                fixable=bool(getattr(error, "pgcode", None))))
            if getattr(error, "pgcode", None):
                return RunResult(sql, validation, feedback=validation.feedback())
            return RunResult(sql, validation, blocked=message)

        return RunResult(sql, validation, columns=columns, rows=rows)

    return run_sql


def _has_data(rows):
    """True when some cell holds a real value (not empty, NULL or zero)."""
    for row in rows or []:
        for value in row:
            if value is None or value == "":
                continue
            if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool) \
                    and value == 0:
                continue
            return True
    return False


def check_follow_ups(candidates, run_sql):
    """
    Questions whose SQL passes validate_sql (through run_sql, the only path
    to execution) and returns data. Nothing is sent back to Gemini; the
    rows are only looked at, never shown or stored.
    """
    kept = []
    for candidate in candidates:
        if len(kept) >= MAX_FOLLOW_UPS:
            break
        try:
            # No mapped items: the validator then also refuses personal columns.
            result = run_sql(candidate["sql"], [])
        except Exception:  # noqa: BLE001 - a follow-up must never break the answer
            continue
        if result.ok and _has_data(result.rows):
            kept.append(candidate["question"])
    return kept


# ============================================================
# 5. THE CONVERSATION
# ============================================================

@dataclass
class Outcome:
    """Result of one user action: answered, ready, ambiguous, partially_supported, unsupported or failed."""

    state: str
    answer: Answer = None
    message: str = ""
    columns: list = None
    rows: list = None


class GeminiError(RuntimeError):
    """Gemini returned nothing usable."""


class Conversation:
    """One Gemini conversation about one question (plus clarifications)."""

    def __init__(self, client, graph, hints, instructions=None,
                 check_instructions=None):
        self.client = client
        self.graph = graph
        self.hints = hints
        self.instructions = instructions or load_instructions("instructions")
        self.database_map = kg.schema_map(graph, hints)
        self._check_instructions = check_instructions   # read on first check
        self.check_mode = False
        self.history = []        # every message so far (types.Content)
        self.lookups = []        # log of Gemini's lookups, for display
        self.attempts = []       # RunResult of each SQL version this action
        self.gemini_calls = 0
        self.corrections = 0
        self.answer = None       # latest reviewed Answer
        self.broken = False      # True after an API error: start a new one
        self._open_call = None   # submit_answer call still waiting for a reply
        self._open_extra = []    # lookup replies from the same turn

    @property
    def system_text(self):
        """instructions.md + check_question.md (checks only) + database map."""
        parts = [self.instructions]
        if self.check_mode:
            if self._check_instructions is None:
                self._check_instructions = load_instructions("check_question")
            parts.append(self._check_instructions)
        parts.append(self.database_map)
        return "\n\n".join(parts)

    # ---- public actions ------------------------------------------------

    def ask(self, text, run_sql=None):
        """Send the question, or the user's reply; run_sql=None means a check."""
        self.check_mode = run_sql is None
        self.corrections, self.attempts = 0, []
        parts = self._reply_to_open_answer({"result": "shown to the user"})
        parts.append(types.Part.from_text(text=text))
        return self._converse(parts, run_sql)

    def run_current(self, run_sql):
        """Validate and run the current supported answer's SQL (no new Gemini call)."""
        self.check_mode = False
        self.corrections, self.attempts = 0, []
        if not self.answer or self.answer.status != "supported":
            return self._outcome()
        feedback = self._check_answer(run_sql)
        if feedback is None:
            return self._outcome(run_sql)
        return self._send_back(feedback, run_sql)

    # ---- the function-calling loop ---------------------------------------

    def _converse(self, parts, run_sql):
        """Answer Gemini's lookups until it submits an accepted answer (or limits)."""
        for turn in range(1, MAX_TURNS + 1):
            reply = self._call_gemini(parts, only_submit=(turn == MAX_TURNS))
            calls = [p.function_call for p in reply.parts or [] if p.function_call]

            if not calls:
                # Should not happen with mode="ANY", but never loop on text.
                parts = [types.Part.from_text(
                    text="Reply by calling a function; finish with submit_answer.")]
                continue

            lookup_replies, submitted = [], None
            for call in calls:
                if call.name == "submit_answer" and submitted is None:
                    submitted = call
                elif call.name == "submit_answer":
                    lookup_replies.append(_function_reply(
                        call, {"error": "Submit only one answer at a time."}))
                else:
                    lookup_replies.append(self._run_lookup(call))

            if submitted is None:
                parts = lookup_replies     # Gemini only looked things up
                continue

            self.answer = review_answer(dict(submitted.args or {}), self.graph, self.hints)
            self._open_call, self._open_extra = submitted, lookup_replies

            feedback = self._check_answer(run_sql)
            if feedback is None:
                return self._outcome(run_sql)
            if self.corrections >= MAX_CORRECTIONS:
                return self._give_up(feedback)
            self.corrections += 1
            parts = self._reply_to_open_answer(feedback)

        return Outcome("failed", self.answer, message=(
            f"Gemini did not finish within {MAX_TURNS} steps. Try a more "
            "specific question."))

    def _send_back(self, feedback, run_sql):
        """Send fixable problems to Gemini and continue the loop."""
        if self.corrections >= MAX_CORRECTIONS:
            return self._give_up(feedback)
        self.corrections += 1
        parts = self._reply_to_open_answer(feedback) or [
            types.Part.from_text(text=json.dumps(feedback))]
        return self._converse(parts, run_sql)

    def _check_answer(self, run_sql):
        """None = stop and show the result; else feedback for Gemini."""
        answer = self.answer
        if answer.problems:
            return {"accepted": False, "problems": answer.problems}
        if answer.status != "supported" or run_sql is None:
            return None

        result = run_sql(answer.sql, answer.mapped)
        self.attempts.append(result)
        if result.feedback:
            return {"accepted": False, "problems": result.feedback}
        return None

    def _give_up(self, feedback):
        problems = feedback["problems"]
        if isinstance(problems, list):
            problems = " ".join(problems)
        return Outcome("failed", self.answer, message=(
            f"The answer did not pass the checks after {self.corrections} "
            f"correction(s), so no query was run: {problems}"))

    def _outcome(self, run_sql=None):
        """Build the Outcome for the current answer (checks follow-ups once answered)."""
        answer = self.answer
        if answer.status != "supported":
            return Outcome(answer.status, answer)
        if not self.attempts:
            return Outcome("ready", answer)
        last = self.attempts[-1]
        if last.blocked:
            return Outcome("failed", answer, message=last.blocked)
        if run_sql is not None and not answer.follow_ups_checked:
            answer.follow_ups = check_follow_ups(answer.follow_up_candidates, run_sql)
            answer.follow_ups_checked = True
        return Outcome("answered", answer, columns=last.columns, rows=last.rows)

    # ---- talking to Gemini -----------------------------------------------

    def _call_gemini(self, parts, only_submit=False):
        """Send the history + `parts`; store Gemini's reply exactly as received."""
        self.history.append(types.Content(role="user", parts=parts))
        config = types.GenerateContentConfig(
            system_instruction=self.system_text,
            temperature=TEMPERATURE,
            tools=[TOOLS],
            tool_config=types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(
                    mode="ANY",
                    allowed_function_names=["submit_answer"] if only_submit else None,
                )
            ),
            # We run the functions ourselves; the SDK must not run anything.
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        try:
            response = self.client.models.generate_content(
                model=MODEL_NAME, contents=self.history, config=config)
        except Exception:
            # The history ends with an unanswered message: cannot continue.
            self.broken = True
            raise
        self.gemini_calls += 1

        candidates = getattr(response, "candidates", None) or []
        content = candidates[0].content if candidates else None
        if content is None or not content.parts:
            self.broken = True
            raise GeminiError("Gemini returned an empty response.")
        self.history.append(content)
        return content

    def _run_lookup(self, call):
        """Answer one lookup from the Knowledge Graph and log it."""
        args = dict(call.args or {})
        result = kg.run_lookup(self.graph, self.hints, call.name, args)
        self.lookups.append({"function": call.name, "arguments": args,
                             "result": _short(result)})
        return _function_reply(call, result)

    def _reply_to_open_answer(self, payload):
        """Parts answering the pending submit_answer call ([] if none)."""
        if self._open_call is None:
            return []
        parts = self._open_extra + [_function_reply(self._open_call, payload)]
        self._open_call, self._open_extra = None, []
        return parts


def _function_reply(call, result):
    """A function_response part answering `call` (matched by name and id)."""
    return types.Part(function_response=types.FunctionResponse(
        id=call.id, name=call.name, response=result))


def _short(result, limit=300):
    """Compact text version of a lookup result, for the on-screen log."""
    text = json.dumps(result, default=str)
    return text if len(text) <= limit else text[:limit] + " ..."


# ============================================================
# 6. EXAMPLE QUESTIONS ("Not sure what to ask?")
# ============================================================

def suggest_questions(client, graph, hints, count=5):
    """Example questions from Gemini (suggestions.md + schema map); may be empty."""
    prompt = (load_instructions("suggestions").replace("{count}", str(count))
              + "\n\n" + kg.schema_map(graph, hints))
    response = client.models.generate_content(
        model=MODEL_NAME, contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json", temperature=TEMPERATURE),
    )
    try:
        data = json.loads(response.text or "{}")
    except json.JSONDecodeError:
        return []
    questions = data.get("questions", []) if isinstance(data, dict) else data
    return _clean_list(
        [q.get("question") if isinstance(q, dict) else q for q in questions or []],
        count,
    )
