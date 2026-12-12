"""
Tests for the validation gate (sql_validation.py and sql_safety.py).

These two files are copied UNCHANGED from nl_sql_claude. The tests check
that they are still byte-identical, and that the gate works on the graph
built by the new knowledge_graph.py (which adds "comment" and
"primary_key" to each column - attributes the validator simply ignores).
EXPLAIN is faked so no database is needed.
"""

import hashlib
import unittest

import sql_validation
from fakes import PROJECT_DIR, fixture_graph, fixture_hints

ORIGINAL_DIR = PROJECT_DIR.parent / "nl_sql_claude"


def md5(path):
    return hashlib.md5(path.read_bytes()).hexdigest()


class ValidationTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.graph = fixture_graph()
        cls.hints = fixture_hints(cls.graph)

    def setUp(self):
        self.original_explain = sql_validation.run_explain
        sql_validation.run_explain = lambda password, sql: None

    def tearDown(self):
        sql_validation.run_explain = self.original_explain

    def check(self, sql, mapped):
        return sql_validation.validate_sql(sql, self.graph, self.hints,
                                           {"mapped": mapped}, "pw")

    def test_files_are_unchanged_copies(self):
        for name in ("sql_validation.py", "sql_safety.py"):
            original = ORIGINAL_DIR / name
            if not original.exists():
                self.skipTest("nl_sql_claude not found next to this project")
            self.assertEqual(md5(PROJECT_DIR / name), md5(original), name)

    def test_valid_query_passes_all_seven_checks(self):
        result = self.check(
            "SELECT c.display_name, COUNT(t.ticket_id) AS tickets FROM customer c "
            "JOIN subscription s ON s.customer_id = c.customer_id "
            "JOIN support_ticket t ON t.subscription_id = s.subscription_id "
            "WHERE t.severity = 'critical' GROUP BY c.display_name",
            [{"phrase": "customers", "table": "customer", "column": "display_name"},
             {"phrase": "critical", "table": "support_ticket", "column": "severity"}])
        self.assertTrue(result.ok, result.problems)
        self.assertEqual(len(result.passed), 7)

    def test_write_statement_is_blocked(self):
        result = self.check("UPDATE customer SET region = 'EMEA'", [])
        self.assertTrue(result.blocked)

    def test_unknown_column(self):
        result = self.check("SELECT c.revenue FROM customer c", [])
        self.assertEqual(result.problems[0].check, "structure")

    def test_unknown_filter_value(self):
        result = self.check("SELECT t.ticket_number FROM support_ticket t WHERE t.severity = 'urgent'",
                            [{"phrase": "urgent", "table": "support_ticket", "column": "severity"}])
        self.assertIn("values", {p.check for p in result.problems})

    def test_personal_column_not_requested(self):
        result = self.check("SELECT p.full_name, p.email FROM contact p",
                            [{"phrase": "contacts", "table": "contact", "column": None}])
        messages = " ".join(p.message for p in result.problems if p.check == "personal")
        self.assertIn("contact.email", messages)
        self.assertNotIn("contact.full_name", messages)   # names allowed: record requested

    def test_requested_column_missing_from_query(self):
        result = self.check("SELECT c.display_name FROM customer c",
                            [{"phrase": "region", "table": "customer", "column": "region"}])
        self.assertEqual([p.check for p in result.problems], ["coverage"])


if __name__ == "__main__":
    unittest.main()
