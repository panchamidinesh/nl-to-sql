"""
Tests for knowledge_graph.py: building the graph, real values, join
paths and the lookup functions Gemini calls. No database needed: a fake
connection answers the catalogue queries, and the realistic fixture
graph comes from the project's own schema files (see fakes.py).

Run from the project folder:  python -m unittest discover -s tests -v
"""

import unittest

from psycopg2 import sql as pg_sql

import fakes
from fakes import fixture_graph, fixture_hints, kg


def render(query):
    """
    Text of a query built with psycopg2.sql. psycopg2 itself needs a live
    connection to quote names, so this test helper does the same simple
    job: identifiers in double quotes, joined with dots.
    """
    if isinstance(query, str):
        return query
    if isinstance(query, pg_sql.Identifier):
        return ".".join(f'"{part}"' for part in query.strings)
    if isinstance(query, pg_sql.SQL):
        return query.string
    if isinstance(query, pg_sql.Literal):
        return repr(query.wrapped)
    return "".join(render(part) for part in query.seq)


class FakeCursor:
    """Answers catalogue queries by recognising a keyword in the SQL."""

    def __init__(self, answers, log):
        self.answers, self.log, self.rows = answers, log, []

    def execute(self, query, params=None):
        text = render(query)
        self.log.append(text)
        for keyword, rows in self.answers:
            if keyword in text:
                self.rows = rows(text) if callable(rows) else rows
                return
        self.rows = []

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeConnection:
    def __init__(self, answers, log):
        self.answers, self.log = answers, log
        self.readonly = None

    def set_session(self, readonly=None, autocommit=None):
        self.readonly = readonly

    def cursor(self):
        return FakeCursor(self.answers, self.log)

    def close(self):
        pass


class GraphBuildTests(unittest.TestCase):

    def test_build_graph_reads_tables_columns_keys_and_comments(self):
        answers = [
            ("information_schema.tables", [("customer", "BASE TABLE"),
                                           ("subscription", "BASE TABLE"),
                                           ("v_profile", "VIEW")]),
            ("information_schema.columns", [
                ("customer", "customer_id", "uuid", "NO", 1),
                ("customer", "region", "text", "NO", 2),
                ("subscription", "subscription_id", "uuid", "NO", 1),
                ("subscription", "customer_id", "uuid", "NO", 2),
                ("v_profile", "customer_name", "text", "YES", 1)]),
            ("PRIMARY KEY", [("customer", "customer_id"), ("subscription", "subscription_id")]),
            ("contype = 'f'", [("subscription", "customer_id", "customer", "customer_id", "fk1")]),
            ("obj_description(c.oid, 'pg_class')\nFROM",
             [("customer", " Customer accounts. ")]),
            ("col_description(c.oid, a.attnum)\nFROM",
             [("customer", "region", "Sales region.")]),
        ]
        log = []
        original = kg.get_connection
        kg.get_connection = lambda password: FakeConnection(answers, log)
        try:
            graph = kg.build_graph("pw")
        finally:
            kg.get_connection = original

        self.assertEqual(set(graph.nodes), {"customer", "subscription", "v_profile"})
        self.assertEqual(graph.nodes["v_profile"]["object_type"], "VIEW")
        self.assertEqual(graph.nodes["customer"]["comment"], "Customer accounts.")
        self.assertEqual(kg.get_column(graph, "customer", "region")["comment"], "Sales region.")
        self.assertTrue(kg.get_column(graph, "customer", "customer_id")["primary_key"])
        # Both directions of the foreign key, in nl_sql_claude's format.
        edges = {(s, t, a["reverse"]) for s, t, a in graph.edges(data=True)}
        self.assertEqual(edges, {("subscription", "customer", False),
                                 ("customer", "subscription", True)})

    def test_value_hints_never_read_personal_columns(self):
        graph = fixture_graph()
        log = []

        def counts(text):
            # every candidate column: 3 distinct values, max length 8
            return [tuple([3, 8] * text.count("COUNT(DISTINCT"))]

        answers = [
            ("pg_get_constraintdef", [("support_ticket",
              "CHECK ((severity = ANY (ARRAY['low'::text, 'high'::text])))")]),
            ("COUNT(DISTINCT", counts),
            ("SELECT DISTINCT", [("a",), ("b",)]),
        ]
        original = kg.get_connection
        kg.get_connection = lambda password: FakeConnection(answers, log)
        try:
            hints = kg.load_value_hints("pw", graph)
        finally:
            kg.get_connection = original

        self.assertEqual(hints["support_ticket.severity"],
                         {"values": ["low", "high"], "source": "allowed", "complete": True})
        self.assertIn("customer.region", hints)
        everything = "\n".join(log)
        for personal in ('"email"', '"phone"', '"full_name"', '"display_name" FROM "public"."app_user"'):
            self.assertNotIn(personal, everything, personal)
        self.assertNotIn("contact.email", hints)
        self.assertNotIn("app_user.display_name", hints)
        # Company names are not personal data, so they may be sampled.
        self.assertIn("customer.display_name", hints)

    def test_tables_without_rows_are_marked(self):
        graph = fixture_graph()
        log = []

        def exists(text):
            # Only customer_order is empty in this fake database.
            return [(False,)] if '"customer_order")' in text else [(True,)]

        answers = [("SELECT EXISTS", exists),
                   ("COUNT(DISTINCT", lambda text: [(0, 0) * text.count("COUNT(DISTINCT")])]
        original = kg.get_connection
        kg.get_connection = lambda password: FakeConnection(answers, log)
        try:
            kg.load_value_hints("pw", graph)
        finally:
            kg.get_connection = original

        self.assertIs(graph.nodes["customer_order"]["has_rows"], False)
        self.assertIs(graph.nodes["customer"]["has_rows"], True)
        text = kg.schema_map(graph, {})
        self.assertIn("customer_order (base table, NO ROWS):", text)
        self.assertIn("customer (base table):", text)
        # EXISTS reads no column values at all.
        self.assertTrue(all("SELECT 1 FROM" in q for q in log if "EXISTS" in q))

    def test_long_or_many_values_are_not_treated_as_categories(self):
        rows = [(3, 8, 50, 8, 4, 200)]   # ok / too many values / too long
        cursor = FakeCursor([("COUNT(DISTINCT", rows), ("SELECT DISTINCT", [("x",)])], [])
        result = dict(kg._read_category_values(cursor, "t", ["ok", "many", "long"]))
        self.assertEqual(list(result), ["ok"])

    def test_parse_check_values(self):
        self.assertEqual(
            kg.parse_check_values("CHECK ((churn_risk = ANY (ARRAY['low'::text, 'it''s'::text])))"),
            {"churn_risk": ["low", "it's"]})


class LookupTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.graph = fixture_graph()
        cls.hints = fixture_hints(cls.graph)

    def test_fixture_is_the_real_schema(self):
        self.assertEqual(self.graph.number_of_nodes(), 37)
        self.assertIn("v_active_issues", self.graph)

    def test_every_comment_in_08_points_to_a_real_table_or_column(self):
        bare = fixture_graph(with_comments=False)
        for kind, target, _ in fakes.comment_statements():
            if kind == "COLUMN":
                self.assertIsNotNone(kg.get_column(bare, *target.split(".")), target)
            else:
                self.assertIn(target, bare, target)

    def test_join_path_follows_foreign_keys(self):
        result = kg.join_path(self.graph, "customer", "support_ticket")
        self.assertEqual(result["tables"], ["customer", "subscription", "support_ticket"])
        self.assertEqual(result["joins"], [
            "subscription.customer_id = customer.customer_id",
            "support_ticket.subscription_id = subscription.subscription_id"])

    def test_join_path_never_uses_audit_links_or_staff_shortcuts(self):
        to_staff = kg.join_path(self.graph, "customer", "app_user")
        self.assertNotIn("created_by", " ".join(to_staff["joins"]))
        self.assertNotIn("updated_by", " ".join(to_staff["joins"]))
        # product and contact are linked only through business tables,
        # never through "the staff member who created both".
        route = kg.join_path(self.graph, "product", "contact")
        self.assertNotIn("app_user", route["tables"])

    def test_join_path_unknown_table(self):
        result = kg.join_path(self.graph, "customers", "support_ticket")
        self.assertIn("customer", result["did_you_mean"]["customers"])

    def test_find_join_path(self):
        self.assertEqual(kg.find_join_path(self.graph, ["customer", "support_ticket"]),
                         ["customer", "subscription", "support_ticket"])
        # A view has no foreign keys, so it cannot be joined to a table.
        self.assertIsNone(kg.find_join_path(self.graph, ["v_active_issues", "customer"]))

    def test_describe_tables(self):
        result = kg.describe_tables(self.graph, self.hints, ["support_ticket", "tickets"])
        ticket = result["tables"][0]
        severity = next(c for c in ticket["columns"] if c["name"] == "severity")
        self.assertEqual(severity["values"], ["low", "medium", "high", "critical"])
        self.assertEqual(ticket["primary_key"], ["ticket_id"])
        self.assertIn("subscription_id -> subscription.subscription_id", ticket["foreign_keys_out"])
        self.assertEqual(result["not_found"][0]["name"], "tickets")
        due = next(c for c in ticket["columns"] if c["name"] == "resolution_due_at")
        self.assertIn("Overdue", due["description"])

    def test_describe_flags_personal_columns(self):
        contact = kg.describe_tables(self.graph, self.hints, ["contact"])["tables"][0]
        flags = {c["name"]: "personal" in c for c in contact["columns"]}
        self.assertTrue(flags["email"] and flags["phone"] and flags["full_name"])
        self.assertFalse(flags["job_title"])

    def test_personal_tag_in_comment(self):
        graph = fixture_graph()
        kg.get_column(graph, "customer", "website")["comment"] = "[personal] test"
        self.assertTrue(kg.is_personal(graph, "customer", "website"))
        self.assertFalse(kg.is_personal(self.graph, "customer", "website"))

    def test_search_schema_matches_names_comments_and_values(self):
        result = kg.search_schema(self.graph, self.hints, ["critical", "CSM"])
        matched = {m["table"]: m["matched"] for m in result["matches"]}
        self.assertIn("values of support_ticket.severity: critical", matched["support_ticket"])
        self.assertIn("column customer.csm_user_id", matched["customer"])
        self.assertIn("error", kg.search_schema(self.graph, self.hints, []))

    def test_schema_map_small_and_large(self):
        text = kg.schema_map(self.graph, self.hints)
        self.assertIn("DATABASE MAP (37 tables and views; complete)", text)
        self.assertIn("severity text [low|medium|high|critical]", text)
        self.assertIn("foreign keys: subscription_id -> subscription.subscription_id", text)
        self.assertNotIn("created_by -> app_user", text)
        original = kg.FULL_MAP_MAX_TABLES
        kg.FULL_MAP_MAX_TABLES = 5
        try:
            text = kg.schema_map(self.graph, self.hints)
        finally:
            kg.FULL_MAP_MAX_TABLES = original
        self.assertIn("the map is NOT complete", text)
        self.assertNotIn("columns:", text)

    def test_run_lookup_dispatch(self):
        self.assertIn("tables", kg.run_lookup(self.graph, self.hints, "list_tables", {}))
        self.assertIn("error", kg.run_lookup(self.graph, self.hints, "drop_table", {}))


class QuestionPreviewTests(unittest.TestCase):
    """The Python-only keyword match shown even when Gemini is unavailable."""

    @classmethod
    def setUpClass(cls):
        cls.graph = fixture_graph()
        cls.hints = fixture_hints(cls.graph)

    def preview(self, question):
        result = kg.question_preview(self.graph, self.hints, question)
        rows = {row["words"]: row for row in result["rows"]}
        return result, rows

    def test_customer_subscription_question(self):
        result, rows = self.preview(
            "Show all customers with their subscription details, including customers "
            "who have no subscription. Return the customer name, customer code, "
            "subscription status, and subscription start date. Sort by customer name.")
        self.assertEqual(result["tables"], ["customer", "subscription"])
        self.assertTrue(result["connected"])
        self.assertIn("customer.customer_code", rows["customer code"]["matches"])
        self.assertIn("customer.display_name", rows["customer name"]["matches"])
        self.assertEqual(rows["subscription status"]["matches"], ["subscription.status"])
        # A column word alone ("start") is listed but chooses no table.
        self.assertEqual(rows["start"]["adds_tables"], [])

    def test_table_name_beats_value_and_plurals(self):
        # 'customer' is also a ticket_event.visibility value: the table wins.
        result, rows = self.preview("Which opportunities does each customer have?")
        self.assertEqual(result["tables"], ["opportunity", "customer"])
        self.assertNotIn("doe", rows)            # "does" is a stop word

    def test_values_two_word_tables_and_connecting_tables(self):
        result, rows = self.preview("Critical support tickets per customer")
        self.assertEqual(rows["critical"]["matches"], ["support_ticket.severity = 'critical'"])
        self.assertEqual(rows["support ticket"]["adds_tables"], ["support_ticket"])
        self.assertEqual(result["bridges"], ["subscription"])

    def test_unknown_words(self):
        result, rows = self.preview("What are the salaries of our employees?")
        self.assertEqual(result["tables"], [])
        self.assertEqual(rows["salary"]["how"], "no match")

    def test_base_form(self):
        for word, base in [("opportunities", "opportunity"), ("status", "status"),
                           ("statuses", "status"), ("tickets", "ticket"), ("does", "does")]:
            self.assertEqual(kg._base_form(word), base)


class KnowledgeFilesTests(unittest.TestCase):
    """graph_settings.md and catalogue_queries.md, read by Python at start."""

    def test_settings_are_read_with_the_right_types(self):
        self.assertEqual((kg.MAX_JOIN_HOPS, kg.VALUE_LIMIT, kg.FULL_MAP_MAX_TABLES), (4, 10, 60))
        self.assertEqual((kg.VALUE_TIMEOUT, kg.PERSONAL_TAG), ("3s", "[personal]"))
        self.assertIn("show", kg.STOP_WORDS)
        # Explanation lines (starting with ">") are not stop words.
        self.assertNotIn("ordinary", kg.STOP_WORDS)

    def test_catalogue_queries_only_read(self):
        for name, query in kg.QUERIES.items():
            self.assertTrue(query.upper().startswith("SELECT"), name)
            self.assertNotRegex(query.upper(),
                                r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|GRANT)\b")

    def test_settings_file_is_generic(self):
        text = (kg.KNOWLEDGE_DIR / "graph_settings.md").read_text(encoding="utf-8").lower()
        for table in fixture_graph().nodes:
            self.assertNotRegex(text, rf"\b{table}\b", table)

    def test_missing_setting_or_query_stops_with_a_clear_message(self):
        import tempfile
        from pathlib import Path
        original = kg.KNOWLEDGE_DIR
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "s.md").write_text("## Settings\n- `max_join_hops` = `4`\n")
            Path(folder, "q.md").write_text("## tables\n```sql\nSELECT 1\n```\n")
            kg.KNOWLEDGE_DIR = Path(folder)
            try:
                with self.assertRaisesRegex(ValueError, "s.md is missing settings: .*value_limit"):
                    kg._load_settings("s.md")
                with self.assertRaisesRegex(ValueError, "q.md is missing queries: .*columns"):
                    kg._load_queries("q.md")
            finally:
                kg.KNOWLEDGE_DIR = original


if __name__ == "__main__":
    unittest.main()
