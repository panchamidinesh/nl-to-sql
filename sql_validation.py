"""
Validation gate for generated SQL (Phase 2a).

Every query is checked here immediately before it is executed: fresh,
corrected or otherwise. Nothing is cached as "already approved".

Checks, in order:
  1. Read-only safety          sql_safety.is_safe_read_query (unchanged)
  2. Structure                 one parsable SELECT; tables and columns exist
  3. Joins                     every join follows a declared foreign key;
                               no audit (created_by/updated_by) joins unless
                               staff records were requested; no unlinked
                               tables (accidental "every combination" joins)
  4. Filter values             = / <> / IN on columns with a complete list
                               of known values must use one of those values
  5. Personal columns          returned only when the question asked for them
  6. Requested information     everything the question was mapped to must be
                               used by the query (no silently partial answer)
  7. PostgreSQL EXPLAIN        syntax, types and planning only. EXPLAIN does
                               not prove the query answers the question.

Checks 2-6 read the query's structure with sqlglot. Problems found by
checks 2-7 are "fixable": they are sent back to the SQL-correction step.
A failed safety check, or a database that cannot be reached, blocks the
query without any correction attempt.
"""

import re
from dataclasses import dataclass, field

import psycopg2
import sqlglot
from sqlglot import exp
from sqlglot.errors import OptimizeError, ParseError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

from database import get_connection
from sql_safety import is_safe_read_query


# Foreign keys that only record who edited a row. Never valid for joining
# business records unless staff (app_user) information was requested.
AUDIT_JOIN_COLUMNS = {"created_by", "updated_by"}

STAFF_TABLE = "app_user"

# Personal information about people (contacts and staff). Company names
# are not personal data in this business-to-business database.
#   Contact details: returned only when that exact column was requested.
#   Person names:    returned when that column, or its record, was requested.
PERSONAL_CONTACT_PATTERN = re.compile(r"(^|_)(email|phone|mobile)($|_)")

PERSONAL_NAME_COLUMNS = {
    "contact.full_name",
    "app_user.display_name",
    "v_customer_profile.account_owner",
    "v_customer_profile.customer_success_manager",
    "v_active_issues.assigned_agent",
    "v_open_opportunities.opportunity_owner",
}

PERSONAL_NAME_PATTERN = re.compile(r"(^|_)(full_name|first_name|last_name)$")

EXPLAIN_TIMEOUT = "3s"

CHECK_LABELS = {
    "safety": "Read-only safety",
    "structure": "Tables and columns exist",
    "joins": "Joins follow foreign keys",
    "values": "Filter values are known values",
    "personal": "Personal data only when requested",
    "coverage": "All requested information is used",
    "explain": "PostgreSQL accepts the query (EXPLAIN)",
}


@dataclass
class Problem:
    check: str
    message: str
    fixable: bool = True


@dataclass
class ValidationResult:
    problems: list = field(default_factory=list)
    passed: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.problems

    @property
    def blocked(self):
        return any(not p.fixable for p in self.problems)

    def feedback(self):
        """Text for the SQL-correction prompt."""
        lines = [
            "The query was rejected by validation and was NOT executed. "
            "Fix every problem below. Keep everything the user asked for, "
            "and use only the tables, columns, values and FOREIGN-KEY "
            "RELATIONSHIPS in the schema."
        ]
        lines += [f"- {p.message}" for p in self.problems]
        return "\n".join(lines)

    def summary(self):
        """Plain-language list of the checks for display."""
        failed = {p.check for p in self.problems}
        rows = []
        for check, label in CHECK_LABELS.items():
            if check in failed:
                rows.append(("failed", label))
            elif check in self.passed:
                rows.append(("passed", label))
            else:
                rows.append(("not run", label))
        return rows


# ------------------------------------------------------------
# Database access (EXPLAIN only)
# ------------------------------------------------------------

def run_explain(db_password, sql):
    """
    EXPLAIN (never ANALYZE) in a read-only session with a short timeout.
    Returns None when PostgreSQL accepts the query, otherwise a Problem.
    """

    try:
        conn = get_connection(db_password)
    except psycopg2.Error as error:
        return Problem("explain", f"Database unavailable: {error}", False)

    try:
        conn.set_session(readonly=True, autocommit=True)

        with conn.cursor() as cursor:
            cursor.execute("SET statement_timeout = %s", (EXPLAIN_TIMEOUT,))
            cursor.execute("EXPLAIN " + sql)
            cursor.fetchall()

        return None

    except psycopg2.Error as error:
        message = (error.pgerror or str(error)).strip()
        # Errors with an SQLSTATE are problems in the query itself.
        return Problem(
            "explain",
            f"PostgreSQL rejected the query: {message}",
            fixable=bool(error.pgcode),
        )

    finally:
        conn.close()


# ------------------------------------------------------------
# Helpers
# ------------------------------------------------------------

def _graph_schema(graph):
    """{table: {column: type}} for sqlglot. Types are not needed."""
    return {
        table: {col["name"]: "text" for col in attrs.get("columns", [])}
        for table, attrs in graph.nodes(data=True)
    }


def _foreign_key_pairs(graph):
    """Set of frozenset({(table, column), (table, column)}) pairs."""
    pairs = set()
    for source, target, attrs in graph.edges(data=True):
        if attrs.get("reverse", False):
            continue
        pairs.add(frozenset({
            (source, attrs["source_column"]),
            (target, attrs["target_column"]),
        }))
    return pairs


def _is_view(graph, table):
    return graph.nodes[table].get("object_type") == "VIEW"


def _string_literal(node):
    """The text of a string literal (also inside casts), else None."""
    while isinstance(node, (exp.Cast, exp.Paren)):
        node = node.this
    if isinstance(node, exp.Literal) and node.is_string:
        return node.this
    return None


class _Resolver:
    """Maps qualified columns to (table, column) or derived sources."""

    def __init__(self, scopes):
        self.scope_by_select = {
            id(scope.expression): scope for scope in scopes
        }

    def scope_of(self, node):
        select = node.find_ancestor(exp.Select)
        while select is not None:
            scope = self.scope_by_select.get(id(select))
            if scope is not None:
                return scope
            select = select.find_ancestor(exp.Select)
        return None

    def source(self, column):
        """
        Returns ("table", alias, table_name, scope),
        ("derived", alias, None, scope) or None.
        """
        alias = column.table
        scope = self.scope_of(column)
        while scope is not None:
            source = scope.sources.get(alias)
            if isinstance(source, exp.Table):
                return ("table", alias, source.name, scope)
            if source is not None:
                return ("derived", alias, None, scope)
            scope = scope.parent
        return None

    def real_column(self, column):
        found = self.source(column)
        if found and found[0] == "table":
            return found[2], column.name
        return None


def _allowed_personal(graph, result):
    """Columns the question asked for, and records asked for."""
    columns, tables = set(), set()
    for item in (result or {}).get("mapped", []):
        if item.get("column"):
            columns.add(f"{item['table']}.{item['column']}")
        else:
            tables.add(item["table"])
    return columns, tables


def _personal_kind(table, column):
    ref = f"{table}.{column}"
    if PERSONAL_CONTACT_PATTERN.search(column):
        return "contact"
    if ref in PERSONAL_NAME_COLUMNS or PERSONAL_NAME_PATTERN.search(column):
        return "name"
    return None


# ------------------------------------------------------------
# Main entry point
# ------------------------------------------------------------

def validate_sql(sql, graph, hints, result, db_password, explain=None):
    """
    Run all checks on `sql`. `result` is the validated understanding
    result (its "mapped" list says what the question asked for).
    `explain` can replace run_explain (used by tests).
    """

    outcome = ValidationResult()
    problems = outcome.problems

    # 1. Safety ------------------------------------------------------
    if not is_safe_read_query(sql):
        problems.append(Problem(
            "safety",
            "The generated query failed the read-only safety check and "
            "was not executed.",
            fixable=False,
        ))
        return outcome
    outcome.passed.append("safety")

    # 2. Structure -----------------------------------------------------
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s]
    except ParseError as error:
        problems.append(Problem("structure", f"SQL syntax error: {error}"))
        return outcome

    if len(statements) != 1 or not isinstance(
        statements[0], (exp.Select, exp.Union, exp.Intersect, exp.Except)
    ):
        problems.append(Problem(
            "structure", "The query must be exactly one SELECT statement."
        ))
        return outcome

    tree = statements[0]

    cte_names = {cte.alias_or_name for cte in tree.find_all(exp.CTE)}

    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            continue  # table functions such as generate_series()
        name = table.name
        if table.db and table.db != "public":
            problems.append(Problem(
                "structure", f"Only the public schema may be used ({table.db}.{name})."
            ))
        elif name not in graph and name not in cte_names:
            problems.append(Problem(
                "structure", f"Table '{name}' does not exist."
            ))

    if problems:
        return outcome

    try:
        tree = qualify(
            tree,
            schema=_graph_schema(graph),
            dialect="postgres",
            quote_identifiers=False,
            identify=False,
        )
        scopes = traverse_scope(tree)
    except OptimizeError as error:
        problems.append(Problem("structure", f"{error}."))
        return outcome
    except Exception as error:  # noqa: BLE001 - unknown constructs
        problems.append(Problem(
            "structure",
            "The query could not be checked automatically "
            f"({type(error).__name__}: {error}). Use a simpler query.",
        ))
        return outcome

    outcome.passed.append("structure")

    resolver = _Resolver(scopes)
    fk_pairs = _foreign_key_pairs(graph)
    mapped_tables = {m["table"] for m in (result or {}).get("mapped", [])}
    staff_requested = STAFF_TABLE in mapped_tables

    # 3. Joins -----------------------------------------------------------
    join_problems = []
    links = {}  # id(scope) -> list of (alias, alias)

    for eq in tree.find_all(exp.EQ):

        left, right = eq.this, eq.expression

        if not (isinstance(left, exp.Column) and isinstance(right, exp.Column)):
            continue

        a, b = resolver.source(left), resolver.source(right)

        if a is None or b is None or a[1] == b[1] and a[3] is b[3]:
            continue

        # Record the link for the connectivity check (same scope only).
        if a[3] is b[3]:
            links.setdefault(id(a[3]), []).append((a[1], b[1]))

        if a[0] != "table" or b[0] != "table":
            continue  # joins to derived results are checked inside them

        pair = frozenset({(a[2], left.name), (b[2], right.name)})
        text = f"{a[2]}.{left.name} = {b[2]}.{right.name}"

        if pair not in fk_pairs:
            join_problems.append(
                f"Invalid join {text}: these columns are not a declared "
                f"foreign-key relationship."
            )
        elif (left.name in AUDIT_JOIN_COLUMNS
              or right.name in AUDIT_JOIN_COLUMNS) and not staff_requested:
            join_problems.append(
                f"Invalid join {text}: created_by/updated_by only record "
                f"who edited a row; do not use them to link records."
            )

    for scope in scopes:
        tables = {
            alias: source.name
            for alias, source in scope.sources.items()
            if isinstance(source, exp.Table)
        }
        if len(scope.sources) < 2 or len(tables) < 1:
            continue

        parent = {alias: alias for alias in scope.sources}

        def find(alias):
            while parent[alias] != alias:
                alias = parent[alias]
            return alias

        for x, y in links.get(id(scope), []):
            if x in parent and y in parent:
                parent[find(x)] = find(y)

        groups = {find(alias) for alias in tables}
        if len(groups) > 1:
            join_problems.append(
                "Some tables are not linked to each other by a key ("
                + ", ".join(sorted(set(tables.values())))
                + "); every table must be joined through a foreign key."
            )

    for message in dict.fromkeys(join_problems):
        problems.append(Problem("joins", message))
    if not join_problems:
        outcome.passed.append("joins")

    # 4. Filter values -------------------------------------------------
    value_problems = []

    def check_value(column, literal):
        real = resolver.real_column(column)
        if real is None or literal is None:
            return
        hint = hints.get(f"{real[0]}.{real[1]}")
        if not hint or not hint.get("complete"):
            return
        if literal not in hint["values"]:
            value_problems.append(
                f"'{literal}' is not a value of {real[0]}.{real[1]}. "
                f"Known values: {', '.join(hint['values'])}."
            )

    for node in tree.find_all(exp.EQ, exp.NEQ):
        for col, other in ((node.this, node.expression),
                           (node.expression, node.this)):
            if isinstance(col, exp.Column):
                check_value(col, _string_literal(other))

    for node in tree.find_all(exp.In):
        if isinstance(node.this, exp.Column):
            for item in node.expressions:
                check_value(node.this, _string_literal(item))

    for message in dict.fromkeys(value_problems):
        problems.append(Problem("values", message))
    if not value_problems:
        outcome.passed.append("values")

    # 5. Personal columns ------------------------------------------------
    allowed_columns, allowed_tables = _allowed_personal(graph, result)
    personal_problems = []

    for scope in scopes:
        select = scope.expression
        if not isinstance(select, exp.Select):
            continue
        for projection in select.expressions:
            for column in projection.find_all(exp.Column):
                if resolver.scope_of(column) is not scope:
                    continue
                real = resolver.real_column(column)
                if real is None:
                    continue
                table, name = real
                kind = _personal_kind(table, name)
                ref = f"{table}.{name}"
                if kind is None or ref in allowed_columns:
                    continue
                if kind == "name" and table in allowed_tables:
                    continue
                personal_problems.append(
                    f"Do not return {ref}: it is personal information "
                    f"that the question did not ask for."
                )

    for message in dict.fromkeys(personal_problems):
        problems.append(Problem("personal", message))
    if not personal_problems:
        outcome.passed.append("personal")

    # 6. Requested information is used ------------------------------------
    used_columns, used_tables = set(), set()
    for column in tree.find_all(exp.Column):
        real = resolver.real_column(column)
        if real:
            used_columns.add(real)
    for scope in scopes:
        for source in scope.sources.values():
            if isinstance(source, exp.Table):
                used_tables.add(source.name)

    coverage_problems = []

    for item in (result or {}).get("mapped", []):
        table, column = item["table"], item.get("column")
        if table not in graph:
            continue
        if column:
            covered = (table, column) in used_columns or any(
                name == column and (_is_view(graph, t) or _is_view(graph, table))
                for t, name in used_columns
            )
            if not covered:
                coverage_problems.append(
                    f"The query must use {table}.{column} "
                    f"(the user asked for: {item.get('phrase', column)})."
                )
        elif table not in used_tables:
            coverage_problems.append(
                f"The query must use table {table} "
                f"(the user asked for: {item.get('phrase', table)})."
            )

    for message in dict.fromkeys(coverage_problems):
        problems.append(Problem("coverage", message))
    if not coverage_problems:
        outcome.passed.append("coverage")

    # 7. EXPLAIN (only when the structure is acceptable) -------------------
    if problems:
        return outcome

    problem = (explain or run_explain)(db_password, sql)
    if problem is not None:
        problems.append(problem)
    else:
        outcome.passed.append("explain")

    return outcome
