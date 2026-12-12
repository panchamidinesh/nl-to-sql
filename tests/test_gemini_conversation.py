"""
Tests for gemini_conversation.py with a scripted fake Gemini (fakes.py).

They prove the rules that matter most:
  - Python works out the status from Gemini's item-by-item evidence;
  - invented tables, columns, values and unjoinable tables are sent back;
  - SQL is executed only for "supported" answers, and ONLY after
    validate_sql passed - including corrected and remembered SQL;
  - clarifications continue the same Gemini conversation;
  - the function-calling protocol is followed (every call answered,
    ids matched, Gemini's own messages kept unchanged).
"""

import re
import unittest

import psycopg2

import gemini_conversation as gc
import sql_validation
from fakes import (FakeClient, fixture_graph, fixture_hints, found, missing,
                   submit)

GOOD_SQL = ("SELECT c.display_name, c.region FROM customer c "
            "WHERE c.region = 'EMEA' LIMIT 100")
EMEA_ITEMS = [found("customers", "customer", "display_name", "record"),
              found("EMEA", "customer", "region", "filter", "EMEA")]


class Recorder:
    """A fake run_sql that records what it was asked to run."""

    def __init__(self, results):
        self.results = list(results)   # "ok", "fix" or "block", in order
        self.calls = []

    def __call__(self, sql, mapped):
        self.calls.append((sql, mapped))
        kind = self.results.pop(0) if self.results else "ok"
        validation = sql_validation.ValidationResult()
        if kind == "ok":
            return gc.RunResult(sql, validation, columns=["a"], rows=[(1,)])
        if kind == "fix":
            validation.problems.append(sql_validation.Problem("joins", "bad join"))
            return gc.RunResult(sql, validation, feedback=validation.feedback())
        validation.problems.append(sql_validation.Problem("safety", "unsafe", False))
        return gc.RunResult(sql, validation, blocked="unsafe")


class ReviewTests(unittest.TestCase):
    """review_answer and derive_status: Python's deterministic checks."""

    @classmethod
    def setUpClass(cls):
        cls.graph = fixture_graph()
        cls.hints = fixture_hints(cls.graph)

    def review(self, items, **extra):
        return gc.review_answer({"understood": "x", "items": items, **extra},
                                self.graph, self.hints)

    def test_derive_status(self):
        f, m = {"status": "found"}, {"status": "missing"}
        a = {"status": "ambiguous"}
        self.assertEqual(gc.derive_status([f, f]), "supported")
        self.assertEqual(gc.derive_status([f, m]), "partially_supported")
        self.assertEqual(gc.derive_status([m]), "unsupported")
        self.assertEqual(gc.derive_status([]), "unsupported")
        self.assertEqual(gc.derive_status([f, a, m]), "ambiguous")

    def test_supported_answer_passes(self):
        answer = self.review(EMEA_ITEMS, sql=GOOD_SQL)
        self.assertEqual((answer.status, answer.problems), ("supported", []))
        self.assertEqual(answer.mapped[1], {"phrase": "EMEA", "table": "customer",
                                            "column": "region"})

    def test_invented_column_is_rejected_with_suggestion(self):
        answer = self.review([found("revenue", "customer", "revenu")], sql="SELECT 1")
        self.assertIn("column 'customer.revenu' does not exist", answer.problems[0])
        answer = self.review([found("tickets", "tickets")], sql="SELECT 1")
        self.assertIn("did you mean", answer.problems[0])

    def test_unknown_filter_value_is_rejected(self):
        answer = self.review([found("urgent", "support_ticket", "severity", "filter", "urgent")],
                             sql="SELECT 1")
        self.assertIn("'urgent' is not a stored value", answer.problems[0])
        self.assertIn("critical", answer.problems[0])

    def test_table_dot_column_in_column_field_is_accepted(self):
        item = found("region", "", "customer.region")
        answer = self.review([item], sql="SELECT 1")
        self.assertEqual(answer.problems, [])
        self.assertEqual(answer.mapped[0]["table"], "customer")

    def test_unjoinable_tables_are_rejected(self):
        answer = self.review([found("issues", "v_active_issues"),
                              found("customers", "customer")], sql="SELECT 1")
        self.assertIn("cannot be connected", answer.problems[0])

    def test_partial_answer_never_keeps_sql(self):
        answer = self.review([found("customers", "customer"), missing("NPS score")],
                             sql="SELECT 1", explanation="NPS is not stored",
                             alternatives=["Show customers with their churn risk"])
        self.assertEqual(answer.status, "partially_supported")
        self.assertEqual(answer.sql, "")
        self.assertIn("discarded", answer.notes[0])

    def test_ambiguous_needs_question_and_options(self):
        item = {"phrase": "revenue", "role": "value", "status": "ambiguous", "candidates": [
            {"table": "customer_order_line", "column": "unit_price", "meaning": "ordered"},
            {"table": "opportunity", "column": "estimated_value", "meaning": "pipeline"}]}
        self.assertIn("clarification_question", self.review([item]).problems[0])
        ok = self.review([item], clarification_question="Which revenue?",
                         options=["Ordered amount", "Pipeline value"])
        self.assertEqual((ok.status, ok.problems), ("ambiguous", []))

    def test_follow_up_candidates_kept_only_for_supported_answers(self):
        follow_ups = [{"question": " Customers per region? ", "sql": "```sql\nSELECT 1\n```"},
                      {"question": "customers per region?", "sql": "SELECT 2"},  # repeat
                      {"question": "No SQL given", "sql": ""},
                      "just text, no SQL"] + [
                     {"question": f"q{n}", "sql": "SELECT 1"} for n in range(9)]
        answer = self.review(EMEA_ITEMS, sql=GOOD_SQL, follow_ups=follow_ups)
        self.assertEqual(answer.follow_up_candidates[0],
                         {"question": "Customers per region?", "sql": "SELECT 1"})
        self.assertEqual(len(answer.follow_up_candidates), gc.FOLLOW_UP_CANDIDATES)
        self.assertEqual(answer.follow_ups, [])          # nothing shown before checking
        partial = self.review([found("customers", "customer"), missing("NPS score")],
                              explanation="NPS is not stored",
                              follow_ups=[{"question": "x", "sql": "SELECT 1"}])
        self.assertEqual(partial.follow_up_candidates, [])

    def test_check_follow_ups_keeps_only_validated_questions_with_data(self):
        results = {
            "ok": gc.RunResult("ok", sql_validation.ValidationResult(),
                               columns=["n"], rows=[("Acme", 3)]),
            "zero": gc.RunResult("zero", sql_validation.ValidationResult(),
                                 columns=["n"], rows=[(0,), (None,)]),
            "empty": gc.RunResult("empty", sql_validation.ValidationResult(),
                                  columns=["n"], rows=[]),
            "rejected": gc.RunResult("rejected", sql_validation.ValidationResult(),
                                     feedback="bad join"),
        }
        seen = []

        def run_sql(sql, mapped):
            seen.append((sql, mapped))
            if sql == "boom":
                raise RuntimeError("database down")
            return results[sql]

        candidates = [{"question": q, "sql": s} for q, s in [
            ("A", "ok"), ("B", "zero"), ("C", "empty"), ("D", "rejected"),
            ("E", "boom"), ("F", "ok"), ("G", "ok"), ("H", "ok"), ("I", "ok")]]
        kept = gc.check_follow_ups(candidates, run_sql)
        self.assertEqual(kept, ["A", "F", "G", "H"])      # at most MAX_FOLLOW_UPS
        self.assertTrue(all(mapped == [] for _, mapped in seen))  # no personal data allowed
        self.assertEqual(len(seen), 8)                    # stops once 4 are kept

    def test_supported_without_sql_must_write_it(self):
        self.assertIn("write the SQL", self.review(EMEA_ITEMS).problems[0])


class ConversationTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.graph = fixture_graph()
        cls.hints = fixture_hints(cls.graph)

    def conversation(self, scripts):
        client = FakeClient(scripts)
        return gc.Conversation(client, self.graph, self.hints), client.models

    def test_follow_ups_checked_once_after_the_answer_runs(self):
        q = "Which customers are in EMEA?"
        follow_ups = [{"question": "Customers per region?", "sql": "SELECT region"}]
        conv, _ = self.conversation({q: [submit(EMEA_ITEMS, GOOD_SQL, follow_ups=follow_ups)]})
        checked = conv.ask(q, None)                       # "Check question": nothing runs
        self.assertEqual((checked.state, checked.answer.follow_ups), ("ready", []))
        runner = Recorder(["ok", "ok", "ok"])
        outcome = conv.run_current(runner)
        self.assertEqual(outcome.answer.follow_ups, ["Customers per region?"])
        self.assertEqual([c[0] for c in runner.calls], [GOOD_SQL, "SELECT region"])
        conv.run_current(runner)                          # asked again: not re-checked
        self.assertEqual([c[0] for c in runner.calls][-1], GOOD_SQL)

    def test_supported_question_one_call_validated_and_run(self):
        q = "Which customers are in EMEA?"
        conv, models = self.conversation({q: [submit(EMEA_ITEMS, GOOD_SQL)]})
        runner = Recorder(["ok"])
        outcome = conv.ask(q, runner)
        self.assertEqual(outcome.state, "answered")
        self.assertEqual(conv.gemini_calls, 1)
        self.assertEqual(runner.calls[0][0], GOOD_SQL)
        # The system instruction = instructions.md + the live schema map.
        config = models.requests[0][1]
        self.assertIn("DATABASE MAP", config.system_instruction)
        self.assertIn("SQL RULES", config.system_instruction)
        self.assertEqual(str(config.tool_config.function_calling_config.mode),
                         "FunctionCallingConfigMode.ANY")

    def test_lookups_are_answered_from_the_graph(self):
        q = "Which critical tickets are open?"
        conv, models = self.conversation({q: [
            [("search_schema", {"terms": ["critical", "ticket"]}),
             ("describe_tables", {"names": ["support_ticket"]})],
            [("join_path", {"from_table": "customer", "to_table": "support_ticket"})],
            submit([found("critical", "support_ticket", "severity", "filter", "critical")],
                   "SELECT t.ticket_number FROM support_ticket t WHERE t.severity = 'critical'"),
        ]})
        outcome = conv.ask(q, None)
        self.assertEqual(outcome.state, "ready")
        self.assertEqual([l["function"] for l in conv.lookups],
                         ["search_schema", "describe_tables", "join_path"])
        # Turn 2 request: both lookups answered, ids matching the calls.
        contents = models.requests[1][0]
        calls = [p.function_call for p in contents[1].parts]
        replies = [p.function_response for p in contents[2].parts]
        self.assertEqual([c.id for c in calls], [r.id for r in replies])
        self.assertIn("support_ticket", str(replies[1].response))
        # Gemini's own message is sent back exactly as received.
        self.assertEqual(contents[1].role, "model")

    def test_grounding_problem_goes_back_and_is_fixed(self):
        q = "Customers by region"
        conv, models = self.conversation({q: [
            submit([found("region", "customer", "regions")], "SELECT 1"),
            submit([found("region", "customer", "region")],
                   "SELECT c.region FROM customer c"),
        ]})
        outcome = conv.ask(q, None)
        self.assertEqual((outcome.state, conv.gemini_calls, conv.corrections), ("ready", 2, 1))
        sent_back = models.requests[1][0][-1].parts[-1].function_response.response
        self.assertFalse(sent_back["accepted"])
        self.assertIn("regions", sent_back["problems"][0])

    def test_validation_problem_is_corrected_in_the_same_conversation(self):
        q = "Which customers are in EMEA?"
        conv, models = self.conversation({q: [
            submit(EMEA_ITEMS, "SELECT bad"), submit(EMEA_ITEMS, GOOD_SQL)]})
        runner = Recorder(["fix", "ok"])
        outcome = conv.ask(q, runner)
        self.assertEqual(outcome.state, "answered")
        self.assertEqual([c[0] for c in runner.calls], ["SELECT bad", GOOD_SQL])
        self.assertEqual(len(conv.attempts), 2)
        feedback = models.requests[1][0][-1].parts[-1].function_response.response
        self.assertIn("bad join", feedback["problems"])

    def test_gives_up_after_two_corrections_without_running(self):
        q = "Which customers are in EMEA?"
        conv, _ = self.conversation({q: [submit(EMEA_ITEMS, "SELECT bad")]})
        runner = Recorder(["fix", "fix", "fix", "ok"])
        outcome = conv.ask(q, runner)
        self.assertEqual(outcome.state, "failed")
        self.assertIn("after 2 correction(s)", outcome.message)
        self.assertEqual(len(runner.calls), 3)          # every version validated
        self.assertIsNone(outcome.rows)

    def test_blocked_query_stops_immediately(self):
        q = "Which customers are in EMEA?"
        conv, _ = self.conversation({q: [submit(EMEA_ITEMS, GOOD_SQL)]})
        outcome = conv.ask(q, Recorder(["block"]))
        self.assertEqual((outcome.state, outcome.message, conv.gemini_calls),
                         ("failed", "unsafe", 1))

    def test_clarification_continues_the_same_conversation(self):
        q, reply = "Show revenue by customer", "Total ordered amount"
        ambiguous = {"phrase": "revenue", "role": "aggregation", "status": "ambiguous",
                     "candidates": [
                         {"table": "customer_order_line", "column": "unit_price", "meaning": "a"},
                         {"table": "opportunity", "column": "estimated_value", "meaning": "b"}]}
        sql = ("SELECT c.display_name, SUM(l.unit_price * l.quantity) AS total "
               "FROM customer c JOIN customer_order o ON o.customer_id = c.customer_id "
               "JOIN customer_order_line l ON l.order_id = o.order_id GROUP BY c.display_name")
        conv, models = self.conversation({
            q: [submit([found("customer", "customer", "display_name"), ambiguous],
                       clarification_question="Which revenue do you mean?",
                       options=["Total ordered amount", "Open pipeline value"],
                       sql="SELECT 1")],
            reply: [submit([found("customer", "customer", "display_name"),
                            found("revenue", "customer_order_line", "unit_price", "aggregation")],
                           sql)],
        })
        runner = Recorder(["ok"])
        first = conv.ask(q, runner)
        self.assertEqual(first.state, "ambiguous")
        self.assertEqual(first.answer.sql, "")          # SQL discarded
        self.assertEqual(runner.calls, [])              # nothing ran

        second = conv.ask(reply, runner)
        self.assertEqual(second.state, "answered")
        history = models.requests[1][0]
        self.assertIn(q, history[0].parts[0].text)      # same conversation
        # The open submit_answer was answered before the user's reply.
        last = history[-1].parts
        self.assertEqual(last[0].function_response.name, "submit_answer")
        self.assertEqual(last[1].text, reply)

    def test_check_then_run_needs_no_gemini_call_but_is_validated(self):
        q = "Which customers are in EMEA?"
        conv, _ = self.conversation({q: [submit(EMEA_ITEMS, GOOD_SQL)]})
        self.assertEqual(conv.ask(q, None).state, "ready")
        runner = Recorder(["ok", "ok"])
        self.assertEqual(conv.run_current(runner).state, "answered")
        self.assertEqual(conv.run_current(runner).state, "answered")   # asked again
        self.assertEqual(conv.gemini_calls, 1)
        self.assertEqual(len(runner.calls), 2)          # validated every time

    def test_run_current_correction_continues_the_conversation(self):
        q = "Which customers are in EMEA?"
        conv, models = self.conversation({q: [submit(EMEA_ITEMS, "SELECT bad"),
                                              submit(EMEA_ITEMS, GOOD_SQL)]})
        conv.ask(q, None)
        runner = Recorder(["fix", "ok"])
        outcome = conv.run_current(runner)
        self.assertEqual((outcome.state, conv.gemini_calls), ("answered", 2))
        self.assertEqual(runner.calls[-1][0], GOOD_SQL)
        # The check used check_question.md; the correction while running
        # (same conversation) uses the normal instructions again.
        first, second = (request[1].system_instruction for request in models.requests)
        self.assertIn("CHECK MODE", first)
        self.assertNotIn("CHECK MODE", second)

    def test_check_question_md_only_for_checks(self):
        q = "Which customers are in EMEA?"
        check, check_models = self.conversation({q: [submit(EMEA_ITEMS, GOOD_SQL)]})
        check.ask(q, None)                                   # Check question
        ask, ask_models = self.conversation({q: [submit(EMEA_ITEMS, GOOD_SQL)]})
        ask.ask(q, Recorder(["ok"]))                         # Ask Gemini
        checked = check_models.requests[0][1].system_instruction
        asked = ask_models.requests[0][1].system_instruction
        self.assertIn("CHECK MODE", checked)
        self.assertNotIn("CHECK MODE", asked)
        # Order: general rules, then the check rules, then the database map.
        self.assertLess(checked.index("SQL RULES"), checked.index("CHECK MODE"))
        self.assertLess(checked.index("CHECK MODE"), checked.index("DATABASE MAP ("))
        # The editor's note at the top of the file is never sent.
        self.assertNotIn("<!--", checked)

    def test_check_question_md_is_generic(self):
        # No table or column names: database facts come from the graph only.
        text = gc.load_instructions("check_question").lower()
        words = set(re.findall(r"[a-z_]+", text))
        names = set(self.graph.nodes) | {c["name"] for t in self.graph.nodes
                                         for c in self.graph.nodes[t]["columns"]}
        self.assertEqual(words & {n for n in names if "_" in n or len(n) > 6}, set())

    def test_tools_md_gives_the_five_functions(self):
        declarations = {d.name: d for d in gc.TOOLS.function_declarations}
        self.assertEqual(list(declarations), gc.TOOL_NAMES)
        submit_schema = declarations["submit_answer"].parameters
        self.assertEqual(submit_schema.required, ["understood", "items"])
        item = submit_schema.properties["items"].items
        self.assertEqual(item.properties["status"].enum, ["found", "missing", "ambiguous"])
        self.assertEqual(item.required, ["phrase", "role", "status"])
        # A description continued on the next line is joined with a space.
        self.assertEqual(item.properties["column"].description,
                         "Column where it was found; empty when the whole "
                         "record/table is meant.")

    def test_tools_md_is_generic(self):
        # Table names, and column names like 'customer_code'. Plain English
        # words such as "description" may also be a column name; they are
        # part of the original tool texts and are fine.
        text = gc.load_instructions("tools").lower()
        words = set(re.findall(r"[a-z_]+", text))
        names = set(self.graph.nodes) | {c["name"] for t in self.graph.nodes
                                         for c in self.graph.nodes[t]["columns"]
                                         if "_" in c["name"]}
        self.assertEqual(words & names, set())

    def test_broken_tools_md_stops_with_a_clear_message(self):
        import tempfile
        from pathlib import Path
        original = gc.KNOWLEDGE_DIR
        others = "".join(f"## {name}\nText.\n" for name in gc.TOOL_NAMES[1:])
        cases = [
            ("# Functions\n## list_tables\nList.\n", "missing functions: search_schema"),
            ("# Functions\n## list_tables\nList.\n- x (number): y\n" + others,
             "unknown kind 'number'"),
        ]
        with tempfile.TemporaryDirectory() as folder:
            gc.KNOWLEDGE_DIR = Path(folder)
            try:
                for text, message in cases:
                    Path(folder, "tools.md").write_text(text)
                    with self.assertRaisesRegex(ValueError, message):
                        gc.load_tools()
            finally:
                gc.KNOWLEDGE_DIR = original

    def test_unsupported_question_runs_nothing(self):
        q = "Show employee salaries"
        conv, _ = self.conversation({q: [submit(
            [missing("salaries")], "SELECT salary FROM app_user",
            explanation="Salaries are not stored.",
            alternatives=["How many staff members are in each team?"])]})
        runner = Recorder(["ok"])
        outcome = conv.ask(q, runner)
        self.assertEqual((outcome.state, runner.calls), ("unsupported", []))
        self.assertEqual(outcome.answer.alternatives, ["How many staff members are in each team?"])

    def test_last_turn_only_allows_submit_answer(self):
        q = "Endless lookups"
        conv, models = self.conversation({q: [[("list_tables", {})]] * (gc.MAX_TURNS - 1)
                                          + [submit([missing("x")])]})
        conv.ask(q, None)
        configs = [r[1] for r in models.requests]
        self.assertEqual(len(configs), gc.MAX_TURNS)
        self.assertIsNone(configs[0].tool_config.function_calling_config.allowed_function_names)
        self.assertEqual(configs[-1].tool_config.function_calling_config.allowed_function_names,
                         ["submit_answer"])

    def test_api_error_marks_conversation_broken(self):
        conv = gc.Conversation(FakeClient({}, fail=True), self.graph, self.hints)
        with self.assertRaises(RuntimeError):
            conv.ask("anything", None)
        self.assertTrue(conv.broken)

    def test_suggest_questions(self):
        client = FakeClient({}, suggestions=["How many customers per region?", "", "x", "x"])
        self.assertEqual(gc.suggest_questions(client, self.graph, self.hints),
                         ["How many customers per region?", "x"])

    def test_client_has_time_limit_and_retries(self):
        # No network call: only the client's settings are inspected.
        options = gc.make_client("not-a-real-key")._api_client._http_options
        self.assertEqual(options.timeout, gc.GEMINI_TIMEOUT_SECONDS * 1000)
        self.assertEqual(options.retry_options.attempts, gc.GEMINI_ATTEMPTS)
        self.assertIn(503, options.retry_options.http_status_codes)


class SqlRunnerTests(unittest.TestCase):
    """make_sql_runner with the REAL validate_sql (only EXPLAIN is faked)."""

    @classmethod
    def setUpClass(cls):
        cls.graph = fixture_graph()
        cls.hints = fixture_hints(cls.graph)

    def setUp(self):
        self.executed = []
        self.original_explain = sql_validation.run_explain
        sql_validation.run_explain = lambda password, sql: None

    def tearDown(self):
        sql_validation.run_explain = self.original_explain

    def runner(self, error=None):
        def execute(password, sql):
            if error:
                raise error
            self.executed.append(sql)
            return ["x"], [(1,)]
        return gc.make_sql_runner(self.graph, self.hints, "pw", execute=execute)

    def mapped(self):
        return gc.review_answer({"items": EMEA_ITEMS, "sql": GOOD_SQL},
                                self.graph, self.hints).mapped

    def test_valid_sql_runs(self):
        result = self.runner()(GOOD_SQL, self.mapped())
        self.assertTrue(result.ok)
        self.assertEqual(self.executed, [GOOD_SQL])

    def test_unsafe_sql_is_blocked_and_never_executed(self):
        result = self.runner()("DELETE FROM customer", self.mapped())
        self.assertTrue(result.blocked)
        self.assertEqual(self.executed, [])

    def test_invalid_join_is_sent_back_not_executed(self):
        sql = ("SELECT c.display_name, c.region FROM customer c JOIN contact p "
               "ON p.created_by = c.customer_id WHERE c.region = 'EMEA'")
        result = self.runner()(sql, self.mapped())
        self.assertIn("not a declared foreign-key", result.feedback)
        self.assertEqual(self.executed, [])

    def test_partial_sql_fails_the_coverage_check(self):
        result = self.runner()("SELECT c.display_name FROM customer c", self.mapped())
        self.assertIn("must use customer.region", result.feedback)

    def test_postgres_error_with_code_is_fixable(self):
        class DivisionByZero(psycopg2.Error):
            pgcode = "22012"          # set by PostgreSQL in real errors
            pgerror = "ERROR:  division by zero"

        result = self.runner(DivisionByZero())(GOOD_SQL, self.mapped())
        self.assertIn("division by zero", result.feedback)

    def test_connection_error_blocks(self):
        result = self.runner(psycopg2.OperationalError("server closed"))(GOOD_SQL, self.mapped())
        self.assertIn("server closed", result.blocked)


if __name__ == "__main__":
    unittest.main()
