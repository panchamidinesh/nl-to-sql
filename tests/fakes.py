"""
Shared test helpers: a realistic Knowledge Graph without a database, and
a scripted fake Gemini. No test needs PostgreSQL or a Gemini API key.

1. fixture_graph()
   Builds the graph from the project's real schema files
   (nl_to_sql_postgres/sql/01-06, read only) in the same format as
   knowledge_graph.build_graph(), and applies the comments from
   sql/08_comments.sql of this project - so the tests check the real
   37 tables/views, their foreign keys and the proposed comments.

2. fixture_hints(graph)
   Allowed values from the CHECK (... IN (...)) constraints, plus a few
   sample values, like knowledge_graph.load_value_hints() produces.

3. FakeClient
   Stands in for google.genai.Client. Each question has a script: a list
   of Gemini "turns", each turn a list of function calls, e.g.
       {"Which customers are in EMEA?": [
           [("describe_tables", {"names": ["customer"]})],     # turn 1
           [("submit_answer", {...})],                          # turn 2
       ]}
   The fake finds the latest user text in the conversation and replies
   with the next turn of that text's script. It records every request.
"""

import json
import re
import sys
from pathlib import Path

import networkx as nx
import sqlglot
from google.genai import types
from sqlglot import exp

PROJECT_DIR = Path(__file__).resolve().parents[1]
ORIGINAL_SQL_DIR = PROJECT_DIR / "sql"   # schema files 01-07 are copied into sql/
sys.path.insert(0, str(PROJECT_DIR))

import knowledge_graph as kg  # noqa: E402

TYPE_MAP = {
    "UUID": "uuid", "TEXT": "text", "TIMESTAMPTZ": "timestamp with time zone",
    "NUMERIC": "numeric", "CHAR": "character", "BOOLEAN": "boolean",
    "DATE": "date", "INTEGER": "integer", "BIGINT": "bigint",
    "JSONB": "jsonb", "TSVECTOR": "tsvector",
}

COLUMN_LINE = re.compile(
    r"^([a-z_][a-z0-9_]*)\s+(UUID|TEXT|TIMESTAMPTZ|NUMERIC|CHAR|BOOLEAN|DATE|"
    r"INTEGER|BIGINT|JSONB|TSVECTOR)\b(.*)$")


def _ddl():
    return "\n".join(p.read_text(encoding="utf-8")
                     for p in sorted(ORIGINAL_SQL_DIR.glob("0[1-5]*.sql")))


def _tables():
    """(table, body) for every CREATE TABLE in sql/01-05."""
    return re.findall(r"CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\n\);", _ddl(), re.DOTALL)


def fixture_graph(with_comments=True):
    graph = nx.MultiDiGraph()
    graph.graph["schema"] = "public"
    fks = []

    for table, body in _tables():
        graph.add_node(table, object_type="BASE TABLE", comment="", columns=[])
        last = None
        for raw in body.splitlines():
            line = raw.strip()
            match = COLUMN_LINE.match(line)
            if match:
                name, typ, rest = match.groups()
                graph.nodes[table]["columns"].append({
                    "name": name, "type": TYPE_MAP[typ],
                    "nullable": "NO" if ("NOT NULL" in rest or "PRIMARY KEY" in rest) else "YES",
                    "ordinal_position": len(graph.nodes[table]["columns"]) + 1,
                    "comment": "", "primary_key": "PRIMARY KEY" in rest,
                })
                last, line = name, rest
            ref = re.search(r"REFERENCES (\w+)\((\w+)\)", line)
            if ref and last:
                fks.append((table, last, ref.group(1), ref.group(2)))

    for source, scol, target, tcol in fks:
        kg.add_foreign_key(graph, source, scol, target, tcol, f"{source}_{scol}_fkey")

    # Views: column names are the SELECT aliases in 06_bot_views.sql.
    views = (ORIGINAL_SQL_DIR / "06_bot_views.sql").read_text(encoding="utf-8")
    for statement in sqlglot.parse(views, read="postgres"):
        if isinstance(statement, exp.Create) and statement.kind == "VIEW":
            name = statement.this.name
            select = statement.expression
            graph.add_node(name, object_type="VIEW", comment="", columns=[
                {"name": e.alias_or_name, "type": "text", "nullable": "YES",
                 "ordinal_position": i, "comment": "", "primary_key": False}
                for i, e in enumerate(select.expressions, 1)])

    if with_comments:
        apply_comments(graph)
    return graph


COMMENT_PATTERN = re.compile(
    r"COMMENT ON (TABLE|VIEW|COLUMN) ([a-z_0-9.]+) IS '((?:[^']|'')*)';")


def comment_statements():
    """(kind, target, text) for every COMMENT ON in sql/08_comments.sql."""
    text = (PROJECT_DIR / "sql" / "08_comments.sql").read_text(encoding="utf-8")
    return [(k, t, c.replace("''", "'")) for k, t, c in COMMENT_PATTERN.findall(text)]


def apply_comments(graph):
    for kind, target, text in comment_statements():
        if kind == "COLUMN":
            table, column = target.split(".")
            info = kg.get_column(graph, table, column)
            if info is not None:
                info["comment"] = text
        elif target in graph:
            graph.nodes[target]["comment"] = text


def fixture_hints(graph):
    hints = {}
    for table, body in _tables():
        for match in re.finditer(r"(\w+)\s+IN\s*\(([^)]*)\)", body, re.DOTALL):
            column = match.group(1)
            if kg.get_column(graph, table, column):
                hints[f"{table}.{column}"] = {
                    "values": re.findall(r"'([^']*)'", match.group(2)),
                    "source": "allowed", "complete": True}
    hints["customer.region"] = {"values": ["APAC", "EMEA", "NA"], "source": "sample", "complete": True}
    hints["subscription.status"] = {"values": ["active", "cancellation_scheduled", "cancelled"],
                                    "source": "sample", "complete": True}
    return hints


# ------------------------------------------------------------
# Fake Gemini
# ------------------------------------------------------------

def _response(parts):
    return types.GenerateContentResponse(candidates=[types.Candidate(
        content=types.Content(role="model", parts=parts))])


class FakeModels:
    def __init__(self, scripts, suggestions=None, fail=False):
        self.scripts = scripts
        self.suggestions = suggestions or []
        self.fail = fail
        self.requests = []      # (contents, config) of every call
        self._ids = 0

    def generate_content(self, model, contents, config=None):
        if self.fail:
            raise RuntimeError("network down")
        self.requests.append((list(contents) if isinstance(contents, list) else contents, config))

        if isinstance(contents, str):   # suggest_questions: one plain prompt
            return _response([types.Part.from_text(
                text=json.dumps({"questions": [{"question": q} for q in self.suggestions]}))])

        # The latest user message that contains text, and how many Gemini
        # replies came after it = the turn number in its script.
        index, text = None, None
        for i, content in enumerate(contents):
            texts = [p.text for p in content.parts or [] if p.text]
            if content.role == "user" and texts:
                index, text = i, texts[-1]
        turn = sum(1 for c in contents[index + 1:] if c.role == "model")
        script = self.scripts[text]
        step = script[min(turn, len(script) - 1)]

        parts = []
        for name, args in step:
            self._ids += 1
            parts.append(types.Part(function_call=types.FunctionCall(
                id=f"call-{self._ids}", name=name, args=args)))
        return _response(parts)


class FakeClient:
    def __init__(self, scripts, suggestions=None, fail=False):
        self.models = FakeModels(scripts, suggestions, fail)


def found(phrase, table, column="", role="value", value=""):
    """Shorthand for one found item in a scripted submit_answer."""
    item = {"phrase": phrase, "role": role, "status": "found", "table": table,
            "column": column, "reason": "test"}
    if value:
        item["value"] = value
    return item


def missing(phrase, role="value"):
    return {"phrase": phrase, "role": role, "status": "missing", "reason": "not stored"}


def submit(items, sql="", **extra):
    args = {"understood": "test question", "items": items, **extra}
    if sql:
        args["sql"] = sql
    return [("submit_answer", args)]
