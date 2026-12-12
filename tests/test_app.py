"""
End-to-end tests of the Streamlit app (app.py) with Streamlit's AppTest.

The database and Gemini are replaced by fakes; everything else is real:
app.py, gemini_conversation.py, knowledge_graph.py lookups, and the
unchanged sql_validation.validate_sql (only its EXPLAIN step is faked).
Each test clicks through the app like a user and checks what was sent
to Gemini, what was validated and what was executed.
"""

import os
import unittest

os.environ.setdefault("MPLBACKEND", "Agg")   # no GUI windows from matplotlib

import google.genai  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402

import gemini_conversation as gc  # noqa: E402
import knowledge_graph as kg  # noqa: E402
import sql_validation  # noqa: E402
from fakes import (PROJECT_DIR, FakeClient, fixture_graph, fixture_hints,  # noqa: E402
                   found, missing, submit)

GOOD_SQL = ("SELECT c.display_name, c.region FROM customer c "
            "WHERE c.region = 'EMEA' LIMIT 100")
REVENUE_SQL = ("SELECT c.display_name, SUM(l.unit_price * l.quantity) AS total "
               "FROM customer c JOIN customer_order o ON o.customer_id = c.customer_id "
               "JOIN customer_order_line l ON l.order_id = o.order_id "
               "GROUP BY c.display_name")
AMBIGUOUS = {"phrase": "revenue", "role": "aggregation", "status": "ambiguous", "candidates": [
    {"table": "customer_order_line", "column": "unit_price", "meaning": "ordered amount"},
    {"table": "opportunity", "column": "estimated_value", "meaning": "pipeline value"}]}

REGION_SQL = "SELECT c.region, COUNT(c.customer_id) AS customers FROM customer c GROUP BY c.region"
EMPTY_SQL = "SELECT c.display_name FROM customer c WHERE c.employee_count < 0 LIMIT 100"
FOLLOW_UPS = [
    {"question": "Which EMEA customers ordered the most?", "sql": REVENUE_SQL},
    {"question": "list customers in EMEA", "sql": GOOD_SQL},   # same as asked: hidden
    {"question": "Which customers have a negative size?", "sql": EMPTY_SQL},  # no data
    {"question": "Remove all customers", "sql": "DELETE FROM customer"},     # blocked
    {"question": "How many customers are there per region?", "sql": REGION_SQL},
]

SCRIPTS = {
    "Which customers are in EMEA?": [
        [("search_schema", {"terms": ["customer", "EMEA"]})],
        submit([found("customers", "customer", "display_name", "record"),
                found("EMEA", "customer", "region", "filter", "EMEA")], GOOD_SQL)],
    "List customers in EMEA": [
        submit([found("customers", "customer", "display_name", "record"),
                found("EMEA", "customer", "region", "filter", "EMEA")], GOOD_SQL,
               follow_ups=FOLLOW_UPS)],
    "Show revenue by customer": [
        submit([found("customer", "customer", "display_name"), AMBIGUOUS],
               clarification_question="Which revenue do you mean?",
               options=["Total ordered amount", "Open pipeline value"],
               follow_ups=[{"question": "Never shown for an ambiguous question",
                            "sql": GOOD_SQL}])],
    "Total ordered amount": [
        submit([found("customer", "customer", "display_name"),
                found("revenue", "customer_order_line", "unit_price", "aggregation")],
               REVENUE_SQL)],
    "Which EMEA customers ordered the most?": [
        submit([found("customer", "customer", "display_name"),
                found("ordered", "customer_order_line", "unit_price", "aggregation")],
               REVENUE_SQL)],
    "Show customers with their NPS score": [
        submit([found("customers", "customer", "display_name"), missing("NPS score")],
               "SELECT 1", explanation="NPS is not stored.",
               alternatives=["Show customers with their churn risk"])],
}


class World:
    """Fakes for the database and Gemini, installed for the whole class."""

    def install(self):
        self.signature = "schema-v1"
        self.graph_builds = 0
        self.explained, self.executed = [], []
        self.client = FakeClient(SCRIPTS, suggestions=["How many customers per region?"])
        self.saved = (kg.schema_signature, kg.build_graph, kg.load_value_hints,
                      sql_validation.run_explain, gc.execute_read_query, google.genai.Client)

        def build_graph(password):
            self.graph_builds += 1
            return fixture_graph()

        def explain(password, sql):
            self.explained.append(sql)

        def execute(password, sql):
            self.executed.append(sql)
            if "employee_count < 0" in sql:
                return ["customer"], []          # a query that finds nothing
            return ["customer", "value"], [("Acme", "EMEA")]

        kg.schema_signature = lambda password: self.signature
        kg.build_graph = build_graph
        kg.load_value_hints = lambda password, graph: fixture_hints(graph)
        sql_validation.run_explain = explain
        gc.execute_read_query = execute
        google.genai.Client = lambda api_key=None, **options: self.client

    def uninstall(self):
        (kg.schema_signature, kg.build_graph, kg.load_value_hints,
         sql_validation.run_explain, gc.execute_read_query, google.genai.Client) = self.saved

    @property
    def gemini_calls(self):
        return len(self.client.models.requests)


class AppTests(unittest.TestCase):

    def setUp(self):
        self.world = World()
        self.world.install()
        self.at = AppTest.from_file(str(PROJECT_DIR / "app.py"), default_timeout=60)
        self.at.run()

    def tearDown(self):
        self.world.uninstall()

    # ---- helpers -----------------------------------------------------------

    def login(self):
        self.at.sidebar.text_input[0].input("api-key")
        self.at.sidebar.text_input[1].input("db-password")
        self.at.run()

    def click(self, label):
        for button in self.at.button:
            if button.label == label:
                button.click()
                self.at.run()
                return
        self.fail(f"No button '{label}'. Buttons: {[b.label for b in self.at.button]}")

    def ask(self, question, button="Ask Gemini"):
        self.at.text_area(key="question_input").input(question)
        self.click(button)

    def page(self):
        parts = []
        for kind in ("success", "warning", "error", "info", "markdown", "caption"):
            parts += [str(element.value) for element in getattr(self.at, kind)]
        return "\n".join(parts)

    # ---- tests -------------------------------------------------------------

    def test_sidebar_inputs_unchanged(self):
        inputs = self.at.sidebar.text_input
        self.assertEqual([t.label for t in inputs], ["Gemini API key", "PostgreSQL password"])
        self.assertTrue(all(t.proto.type == type(t.proto).PASSWORD for t in inputs))
        self.assertFalse(self.at.exception)

    def test_credentials_required(self):
        self.ask("Which customers are in EMEA?")
        self.assertIn("Enter the Gemini API key", self.page())
        self.assertEqual(self.world.gemini_calls, 0)

    def test_supported_question_is_validated_then_executed(self):
        self.login()
        self.ask("Which customers are in EMEA?")
        self.assertFalse(self.at.exception)
        self.assertEqual(self.world.executed, [GOOD_SQL])
        self.assertEqual(self.world.explained, [GOOD_SQL])   # validated first
        self.assertIn("Query completed: 1 row(s) returned.", self.page())
        self.assertIn("Gemini calls: 2", self.page())       # 1 lookup round + answer
        self.assertEqual(len(self.at.dataframe), 4)  # mapping, word match, customer columns, results

    def test_same_question_again_reruns_validation_without_gemini(self):
        self.login()
        self.ask("Which customers are in EMEA?")
        calls = self.world.gemini_calls
        self.click("Ask Gemini")
        self.assertEqual(self.world.gemini_calls, calls)
        self.assertEqual(self.world.executed, [GOOD_SQL, GOOD_SQL])
        self.assertEqual(self.world.explained, [GOOD_SQL, GOOD_SQL])
        self.assertIn("Gemini calls: 0", self.page())

    def test_check_then_ask(self):
        self.login()
        self.ask("Which customers are in EMEA?", button="Check question")
        self.assertEqual(self.world.executed, [])
        self.assertIn("Click **Ask Gemini** to run it", self.page())
        calls = self.world.gemini_calls
        self.click("Ask Gemini")
        self.assertEqual((self.world.gemini_calls, self.world.executed), (calls, [GOOD_SQL]))

    def test_clarification_option_continues_and_runs(self):
        self.login()
        self.ask("Show revenue by customer")
        self.assertIn("Which revenue do you mean?", self.page())
        self.assertIn("No query was run.", self.page())
        self.assertEqual(self.world.executed, [])
        self.click("Total ordered amount")
        self.assertFalse(self.at.exception)
        self.assertEqual(self.world.executed, [REVENUE_SQL])
        # The reply went into the same conversation (history kept).
        last_request = self.world.client.models.requests[-1][0]
        self.assertIn("Show revenue by customer", last_request[0].parts[0].text)

    def test_typed_reply(self):
        self.login()
        self.ask("Show revenue by customer")
        self.at.text_input(key="reply_input").input("Total ordered amount")
        self.click("Send reply")
        self.assertEqual(self.world.executed, [REVENUE_SQL])

    def test_partial_question_shows_alternatives_and_runs_nothing(self):
        self.login()
        self.ask("Show customers with their NPS score")
        self.assertIn("Only part of your question", self.page())
        self.assertIn("NPS is not stored.", self.page())
        self.assertEqual((self.world.executed, self.world.explained), ([], []))
        self.click("Show customers with their churn risk")
        self.assertEqual(self.at.text_area(key="question_input").value,
                         "Show customers with their churn risk")

    def test_answer_offers_follow_ups_and_ask_this_runs_full_flow(self):
        self.login()
        self.ask("List customers in EMEA")
        self.assertFalse(self.at.exception)
        # Shown: only follow-ups whose SQL passed every check AND returned data.
        box = self.at.selectbox[0]
        self.assertEqual(box.options, ["Which EMEA customers ordered the most?",
                                       "How many customers are there per region?"])
        # Each follow-up SQL was validated (EXPLAIN) before it ran; the
        # unsafe one never reached the database.
        self.assertEqual(self.world.executed,
                         [GOOD_SQL, REVENUE_SQL, GOOD_SQL, EMPTY_SQL, REGION_SQL])
        self.assertEqual(self.world.explained, self.world.executed)
        calls = self.world.gemini_calls
        self.click("Ask this")
        self.assertFalse(self.at.exception)
        self.assertEqual(self.at.text_area(key="question_input").value,
                         "Which EMEA customers ordered the most?")
        # A new question: new Gemini conversation, validated, then executed.
        self.assertEqual(self.world.gemini_calls, calls + 1)
        self.assertEqual(self.world.explained[-1], REVENUE_SQL)
        self.assertEqual(self.world.executed[-1], REVENUE_SQL)

    def test_edit_follow_up_fills_box_without_asking(self):
        self.login()
        self.ask("List customers in EMEA")
        self.at.selectbox[0].select("How many customers are there per region?")
        self.at.run()
        calls, executed = self.world.gemini_calls, list(self.world.executed)
        self.click("Edit before asking")
        self.assertEqual(self.at.text_area(key="question_input").value,
                         "How many customers are there per region?")
        self.assertEqual((self.world.gemini_calls, self.world.executed), (calls, executed))

    def test_no_follow_ups_without_an_answer(self):
        self.login()
        self.ask("List customers in EMEA", button="Check question")
        self.assertEqual(len(self.at.selectbox), 0)        # checked, not run
        self.assertEqual(self.world.executed, [])          # follow-ups not run either
        self.ask("Show revenue by customer")
        self.assertEqual(len(self.at.selectbox), 0)        # ambiguous
        self.assertNotIn("Explore further", [s.value for s in self.at.subheader])

    def test_schema_change_rebuilds_graph_and_starts_fresh(self):
        self.login()
        self.ask("Which customers are in EMEA?")
        self.assertEqual(self.world.graph_builds, 1)
        calls = self.world.gemini_calls
        self.world.signature = "schema-v2"    # e.g. a new column was added
        self.click("Ask Gemini")
        self.assertEqual(self.world.graph_builds, 2)
        self.assertEqual(self.world.gemini_calls, calls + 2)   # new conversation

    def test_suggestions(self):
        self.login()
        self.click("Not sure what to ask?")
        self.click("How many customers per region?")
        self.assertEqual(self.at.text_area(key="question_input").value,
                         "How many customers per region?")

    def test_gemini_error_is_shown_not_crashing(self):
        self.login()
        self.world.client.models.fail = True
        self.ask("Which customers are in EMEA?")
        self.assertFalse(self.at.exception)
        self.assertIn("network down", "\n".join(str(e.value) for e in self.at.error))
        self.assertEqual(self.world.executed, [])

    def test_gemini_failure_still_shows_word_match_and_graph(self):
        self.login()
        self.world.client.models.fail = True
        self.ask("Show customers with their subscription status")
        self.assertFalse(self.at.exception)
        # The Python word match is on screen...
        labels = [e.label for e in self.at.expander]
        self.assertTrue(any("Python keyword match" in label for label in labels), labels)
        words = self.at.dataframe[0].value
        self.assertIn("subscription status", list(words["Your words"]))
        self.assertIn("Tables from your words: customer, subscription", self.page())
        # ...and so is the diagram of those tables, without any Gemini answer.
        self.assertIn("Tables matched from your words by Python", self.page())
        self.assertEqual(len(self.at.get("image")), 1)
        self.assertEqual(self.world.executed, [])


if __name__ == "__main__":
    unittest.main()
