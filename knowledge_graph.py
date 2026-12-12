"""
knowledge_graph.py - verified facts about the live PostgreSQL database.

"Gemini explores, the Knowledge Graph supplies facts, Python enforces."
Everything here is deterministic: it reads PostgreSQL's own catalogue and
never guesses. Gemini only sees what these functions return.

Companion files in knowledge/ (none of them is sent to Gemini):
    graph_settings.md         limits, personal-data tag, stop words
    catalogue_queries.md      the read-only catalogue SQL
    knowledge_graph_guide.md  full explanation with examples (for people)
"""

import difflib
import re
from pathlib import Path

import networkx as nx
import psycopg2
from psycopg2 import sql as pg_sql

from database import get_connection

# Shared with the SQL validator, so the join-path search here and the
# join check on generated SQL follow exactly the same rules.
from sql_validation import (
    AUDIT_JOIN_COLUMNS,
    PERSONAL_CONTACT_PATTERN,
    PERSONAL_NAME_COLUMNS,
    PERSONAL_NAME_PATTERN,
    STAFF_TABLE,
)


# ============================================================
# 0. SETTINGS AND QUERIES FROM knowledge/*.md
# ============================================================

KNOWLEDGE_DIR = Path(__file__).resolve().parent / "knowledge"


def _read_knowledge(filename):
    """Text of knowledge/<filename> without its leading <!-- note -->."""
    path = KNOWLEDGE_DIR / filename
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise FileNotFoundError(f"Cannot read {path}: {error}") from error
    if text.startswith("<!--") and "-->" in text:
        text = text.split("-->", 1)[1]
    return text


def _sections(text):
    """{'heading': body} for every '## heading' of a Markdown text."""
    parts = re.split(r"^##\s+(.+?)\s*$", text, flags=re.MULTILINE)
    return {parts[i].strip().lower(): parts[i + 1] for i in range(1, len(parts), 2)}


def _require(found, needed, filename, what):
    missing = sorted(set(needed) - set(found))
    if missing:
        raise ValueError(f"knowledge/{filename} is missing {what}: {', '.join(missing)}")


def _load_settings(filename="graph_settings.md"):
    """Settings ('- `name` = `value`' lines) and the stop words."""
    sections = _sections(_read_knowledge(filename))
    settings = {
        name: int(value) if value.isdigit() else value
        for name, value in re.findall(r"^-\s*`([a-z_]+)`\s*=\s*`([^`]+)`",
                                      sections.get("settings", ""), re.MULTILINE)
    }
    _require(settings, ["max_join_hops", "value_limit", "value_max_length",
                        "value_timeout", "full_map_max_tables", "max_describe_tables",
                        "max_search_results", "personal_tag",
                        "preview_max_tables_per_word"], filename, "settings")
    words_text = "\n".join(line for line in sections.get("stop words", "").splitlines()
                           if not line.lstrip().startswith(">"))
    return settings, frozenset(re.findall(r"[a-z0-9]+", words_text.lower()))


def _load_queries(filename="catalogue_queries.md"):
    """{name: SQL} - the ```sql block under each '## name' heading."""
    queries = {}
    for name, body in _sections(_read_knowledge(filename)).items():
        match = re.search(r"```sql[ \t]*\n(.*?)```", body, re.DOTALL)
        if match:
            queries[name] = match.group(1).strip()
    _require(queries, ["schema_signature", "tables", "columns", "primary_keys",
                       "foreign_keys", "table_comments", "column_comments",
                       "check_constraints"], filename, "queries")
    return queries


SETTINGS, STOP_WORDS = _load_settings()
QUERIES = _load_queries()

MAX_JOIN_HOPS = SETTINGS["max_join_hops"]
VALUE_LIMIT = SETTINGS["value_limit"]
VALUE_MAX_LENGTH = SETTINGS["value_max_length"]
VALUE_TIMEOUT = SETTINGS["value_timeout"]
FULL_MAP_MAX_TABLES = SETTINGS["full_map_max_tables"]
MAX_DESCRIBE_TABLES = SETTINGS["max_describe_tables"]
MAX_SEARCH_RESULTS = SETTINGS["max_search_results"]
PERSONAL_TAG = SETTINGS["personal_tag"]
PREVIEW_MAX_TABLES_PER_WORD = SETTINGS["preview_max_tables_per_word"]

TEXT_TYPES = {"text", "character varying", "character"}

# CHECK (column IN ('a', 'b')) as PostgreSQL returns it:
#     ((column = ANY (ARRAY['a'::text, ...])))
CHECK_VALUES_PATTERN = re.compile(
    r"\(*\s*([a-z_][a-z0-9_]*)\s*\)*(?:::[a-z ]+)?\s*=\s*ANY\s*"
    r"\(\s*\(*\s*ARRAY\s*\[(.*?)\]",
    re.IGNORECASE | re.DOTALL,
)
LITERAL_PATTERN = re.compile(r"'((?:[^']|'')*)'")


# ============================================================
# 1. READING THE LIVE SCHEMA
# ============================================================

def schema_signature(db_password):
    """Fingerprint of the structure; changes when the schema changes."""
    conn = get_connection(db_password)
    try:
        conn.set_session(readonly=True, autocommit=True)
        with conn.cursor() as cursor:
            cursor.execute(QUERIES["schema_signature"])
            return cursor.fetchone()[0] or ""
    finally:
        conn.close()


def build_graph(db_password):
    """Build the Knowledge Graph from the live database (read-only)."""
    graph = nx.MultiDiGraph()
    graph.graph["schema"] = "public"

    conn = get_connection(db_password)
    try:
        conn.set_session(readonly=True, autocommit=True)
        with conn.cursor() as cursor:

            cursor.execute(QUERIES["tables"])
            for table, table_type in cursor.fetchall():
                graph.add_node(table, object_type=table_type, comment="", columns=[])

            cursor.execute(QUERIES["columns"])
            for table, column, data_type, nullable, position in cursor.fetchall():
                if table in graph:
                    graph.nodes[table]["columns"].append({
                        "name": column,
                        "type": data_type,
                        "nullable": nullable,
                        "ordinal_position": position,
                        "comment": "",
                        "primary_key": False,
                    })

            cursor.execute(QUERIES["primary_keys"])
            for table, column in cursor.fetchall():
                info = get_column(graph, table, column)
                if info:
                    info["primary_key"] = True

            cursor.execute(QUERIES["foreign_keys"])
            for source, source_col, target, target_col, name in cursor.fetchall():
                if source in graph and target in graph:
                    add_foreign_key(graph, source, source_col, target, target_col, name)

            cursor.execute(QUERIES["table_comments"])
            for table, comment in cursor.fetchall():
                if table in graph:
                    graph.nodes[table]["comment"] = comment.strip()

            cursor.execute(QUERIES["column_comments"])
            for table, column, comment in cursor.fetchall():
                info = get_column(graph, table, column)
                if info:
                    info["comment"] = comment.strip()
    finally:
        conn.close()

    return graph


def add_foreign_key(graph, source, source_col, target, target_col, name):
    """One foreign-key column pair as two edges (declared + mirrored)."""
    common = {"constraint": name, "relationship_type": "FOREIGN KEY"}
    graph.add_edge(source, target, source_column=source_col,
                   target_column=target_col, reverse=False, **common)
    graph.add_edge(target, source, source_column=target_col,
                   target_column=source_col, reverse=True, **common)


def get_column(graph, table, column):
    """The column's attribute dict, or None if the table/column is unknown."""
    if table not in graph:
        return None
    for info in graph.nodes[table].get("columns", []):
        if info["name"] == column:
            return info
    return None


def is_personal(graph, table, column):
    """Personal data: tagged in the comment, or caught by the validator's name rules."""
    info = get_column(graph, table, column) or {}
    if PERSONAL_TAG in info.get("comment", "").lower():
        return True
    return bool(
        PERSONAL_CONTACT_PATTERN.search(column)
        or f"{table}.{column}" in PERSONAL_NAME_COLUMNS
        or PERSONAL_NAME_PATTERN.search(column)
    )


def foreign_keys(graph, table):
    """(outgoing, incoming) foreign keys of `table` as text; audit links left out."""
    outgoing, incoming = [], []
    for _, target, attrs in graph.out_edges(table, data=True):
        if attrs["reverse"]:
            # Mirrored edge: `target` holds the foreign key pointing here.
            if attrs["target_column"] in AUDIT_JOIN_COLUMNS:
                continue
            incoming.append(
                f"{target}.{attrs['target_column']} -> {attrs['source_column']}"
            )
        elif attrs["source_column"] not in AUDIT_JOIN_COLUMNS:
            outgoing.append(
                f"{attrs['source_column']} -> {target}.{attrs['target_column']}"
            )
    return sorted(set(outgoing)), sorted(set(incoming))


# ============================================================
# 2. REAL COLUMN VALUES ("HINTS")
# ============================================================

def parse_check_values(definition):
    """{column: [allowed values]} from one CHECK constraint definition."""
    result = {}
    for match in CHECK_VALUES_PATTERN.finditer(definition or ""):
        values = [v.replace("''", "'") for v in LITERAL_PATTERN.findall(match.group(2))]
        if values:
            result[match.group(1)] = values
    return result


def load_value_hints(db_password, graph):
    """
    Real values of category-like columns; personal columns are never read.
    Also marks every table/view with has_rows (True/False, None if unknown),
    which schema_map shows so Gemini avoids empty tables.
    """
    hints = {}
    conn = get_connection(db_password)
    try:
        conn.set_session(readonly=True, autocommit=True)
        with conn.cursor() as cursor:
            cursor.execute("SET statement_timeout = %s", (VALUE_TIMEOUT,))

            # Step 0: does each table/view hold any rows? EXISTS stops at
            # the first row and reads no column values.
            for table in graph.nodes:
                graph.nodes[table]["has_rows"] = _has_rows(cursor, table)

            # Step 1: complete value lists from CHECK constraints.
            cursor.execute(QUERIES["check_constraints"])
            for table, definition in cursor.fetchall():
                for column, values in parse_check_values(definition).items():
                    if get_column(graph, table, column):
                        hints[f"{table}.{column}"] = {
                            "values": values, "source": "allowed", "complete": True,
                        }

            # Step 2: short category columns, decided by the data.
            for table, attrs in graph.nodes(data=True):
                if attrs.get("object_type") != "BASE TABLE":
                    continue
                candidates = [
                    col["name"] for col in attrs["columns"]
                    if col["type"] in TEXT_TYPES
                    and f"{table}.{col['name']}" not in hints
                    and not is_personal(graph, table, col["name"])
                ]
                if not candidates:
                    continue
                for column, values in _read_category_values(cursor, table, candidates):
                    hints[f"{table}.{column}"] = {
                        "values": values, "source": "sample", "complete": True,
                    }
    finally:
        conn.close()

    return hints


def _has_rows(cursor, table):
    """True/False whether `table` has at least one row; None if it cannot be read."""
    query = pg_sql.SQL("SELECT EXISTS (SELECT 1 FROM {})").format(
        pg_sql.Identifier("public", table))
    try:
        cursor.execute(query)
        row = cursor.fetchone()
    except psycopg2.Error:
        return None
    return bool(row[0]) if row else None


def _kind_label(attrs):
    """'table', 'view', or 'table, NO ROWS' for the map."""
    label = attrs["object_type"].lower()
    return label + (", NO ROWS" if attrs.get("has_rows") is False else "")


def _read_category_values(cursor, table, columns):
    """Yield (column, values) for the short category columns of one table."""
    # psycopg2.sql quotes the names safely (no string formatting).
    measures = pg_sql.SQL(", ").join(
        pg_sql.SQL("COUNT(DISTINCT {c}), MAX(LENGTH({c}))").format(c=pg_sql.Identifier(c))
        for c in columns
    )
    table_id = pg_sql.Identifier("public", table)

    try:
        cursor.execute(pg_sql.SQL("SELECT {} FROM {}").format(measures, table_id))
        row = cursor.fetchone()
    except psycopg2.Error:
        return

    for index, column in enumerate(columns):
        distinct, longest = row[2 * index], row[2 * index + 1]
        if not distinct or distinct > VALUE_LIMIT or (longest or 0) > VALUE_MAX_LENGTH:
            continue
        query = pg_sql.SQL(
            "SELECT DISTINCT {c} FROM {t} WHERE {c} IS NOT NULL ORDER BY 1"
        ).format(c=pg_sql.Identifier(column), t=table_id)
        try:
            cursor.execute(query)
            yield column, [r[0] for r in cursor.fetchall()]
        except psycopg2.Error:
            continue


# ============================================================
# 3. JOIN PATHS (computed here, never invented by Gemini)
# ============================================================

def _join_graph(graph, endpoints):
    """Weighted, undirected copy for path finding (no audit links, no staff shortcut)."""
    join_graph = nx.Graph()
    join_graph.add_nodes_from(graph.nodes)

    for source, target, attrs in graph.edges(data=True):
        if attrs["reverse"] or source == target:
            continue
        if attrs["source_column"] in AUDIT_JOIN_COLUMNS:
            continue
        column = get_column(graph, source, attrs["source_column"]) or {}
        weight = 1.5 if column.get("nullable") == "YES" else 1.0
        condition = (
            f"{source}.{attrs['source_column']} = {target}.{attrs['target_column']}"
        )
        existing = join_graph.get_edge_data(source, target)
        if existing is None or weight < existing["weight"]:
            join_graph.add_edge(source, target, weight=weight, condition=condition)

    if STAFF_TABLE not in endpoints and STAFF_TABLE in join_graph:
        join_graph.remove_node(STAFF_TABLE)

    return join_graph


def find_join_path(graph, tables):
    """Tables needed to connect all `tables`, or None if impossible."""
    ordered = [t for t in dict.fromkeys(tables) if t]
    if not ordered or any(t not in graph for t in ordered):
        return None
    if len(ordered) == 1:
        return ordered

    join_graph = _join_graph(graph, ordered)
    connected = {ordered[0]}

    for target in ordered[1:]:
        if target in connected:
            continue
        try:
            _, path = nx.multi_source_dijkstra(
                join_graph, connected, target=target, weight="weight"
            )
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None
        if len(path) - 1 > MAX_JOIN_HOPS:
            return None
        connected.update(path)

    return sorted(connected)


# ============================================================
# 4. LOOKUP FUNCTIONS GEMINI CAN CALL
# ============================================================
# Each returns a plain dictionary (sent to Gemini as JSON). Unknown names
# come back with "did_you_mean" suggestions instead of an error.

def _did_you_mean(name, choices):
    return difflib.get_close_matches(str(name), list(choices), n=3, cutoff=0.5)


def _table_summary(graph, table):
    """One line describing a table: its comment, or its first column names."""
    attrs = graph.nodes[table]
    if attrs.get("comment"):
        return attrs["comment"]
    names = [c["name"] for c in attrs["columns"][:8]]
    return "(no description) columns: " + ", ".join(names)


def list_tables(graph):
    """LOOKUP list_tables(): every table and view with a one-line description."""
    return {"tables": [
        {"name": t, "type": graph.nodes[t]["object_type"].lower(),
         "description": _table_summary(graph, t)}
        for t in sorted(graph.nodes)
    ]}


def search_schema(graph, hints, terms):
    """LOOKUP search_schema(terms): tables/columns/values containing the words."""
    words = [_singular(str(t).lower().strip()) for t in (terms or []) if str(t).strip()]
    if not words:
        return {"error": "Pass at least one search term."}

    results = []
    for table in sorted(graph.nodes):
        attrs = graph.nodes[table]
        matched = []
        if any(w in table for w in words) or _contains(attrs.get("comment", ""), words):
            matched.append(f"table {table}")
        for col in attrs["columns"]:
            name = col["name"]
            hint = hints.get(f"{table}.{name}", {})
            value_hits = [v for v in hint.get("values", []) if _contains(v, words)]
            if any(w in name for w in words) or _contains(col.get("comment", ""), words):
                matched.append(f"column {table}.{name}")
            if value_hits:
                matched.append(f"values of {table}.{name}: {', '.join(value_hits[:5])}")
        if matched:
            outgoing, incoming = foreign_keys(graph, table)
            linked = sorted({fk.split(" -> ")[1].split(".")[0] for fk in outgoing}
                            | {fk.split(".")[0] for fk in incoming})
            results.append({
                "table": table,
                "type": attrs["object_type"].lower(),
                "description": _table_summary(graph, table),
                "matched": matched,
                "linked_tables": linked,
            })

    results.sort(key=lambda r: -len(r["matched"]))      # most matches first
    return {"matches": results[:MAX_SEARCH_RESULTS],
            "total_matching_tables": len(results)}


def _singular(word):
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


def _contains(text, words):
    text = str(text).lower()
    return any(w in text for w in words)


def describe_tables(graph, hints, names):
    """LOOKUP describe_tables(names): full, verified details of a few tables."""
    names = list(dict.fromkeys(str(n).strip() for n in (names or []) if str(n).strip()))
    if not names:
        return {"error": "Pass at least one table name."}

    tables, not_found = [], []
    for name in names[:MAX_DESCRIBE_TABLES]:
        if name not in graph:
            not_found.append({"name": name, "did_you_mean": _did_you_mean(name, graph.nodes)})
            continue
        attrs = graph.nodes[name]
        outgoing, incoming = foreign_keys(graph, name)
        columns = []
        for col in attrs["columns"]:
            entry = {"name": col["name"], "type": col["type"], "nullable": col["nullable"]}
            if col.get("comment"):
                entry["description"] = col["comment"]
            if is_personal(graph, name, col["name"]):
                entry["personal"] = "return only if the user explicitly asks for it"
            hint = hints.get(f"{name}.{col['name']}")
            if hint:
                entry["values"] = hint["values"]
                entry["values_complete"] = bool(hint.get("complete"))
            columns.append(entry)
        tables.append({
            "name": name,
            "type": attrs["object_type"].lower(),
            "description": attrs.get("comment") or "",
            "primary_key": [c["name"] for c in attrs["columns"] if c.get("primary_key")],
            "foreign_keys_out": outgoing,
            "foreign_keys_in": incoming,
            "columns": columns,
        })

    result = {"tables": tables}
    if not_found:
        result["not_found"] = not_found
    if len(names) > MAX_DESCRIBE_TABLES:
        result["note"] = f"Only the first {MAX_DESCRIBE_TABLES} tables were described."
    return result


def join_path(graph, from_table, to_table):
    """LOOKUP join_path(from, to): the foreign-key route with exact join conditions."""
    missing = [t for t in (from_table, to_table) if t not in graph]
    if missing:
        return {"error": "Unknown table(s).",
                "did_you_mean": {t: _did_you_mean(t, graph.nodes) for t in missing}}

    if from_table == to_table:
        return {"tables": [from_table], "joins": []}

    join_graph = _join_graph(graph, {from_table, to_table})
    try:
        path = nx.dijkstra_path(join_graph, from_table, to_table, weight="weight")
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return {"tables": [], "joins": [],
                "note": "These tables are not connected by foreign keys."}

    if len(path) - 1 > MAX_JOIN_HOPS:
        return {"tables": [], "joins": [],
                "note": f"The only route needs more than {MAX_JOIN_HOPS} joins."}

    joins = [join_graph.edges[a, b]["condition"] for a, b in zip(path, path[1:])]
    return {"tables": path, "joins": joins}


def run_lookup(graph, hints, name, args):
    """Run the lookup Gemini asked for and return its result dictionary."""
    args = args or {}
    if name == "list_tables":
        return list_tables(graph)
    if name == "search_schema":
        return search_schema(graph, hints, args.get("terms"))
    if name == "describe_tables":
        return describe_tables(graph, hints, args.get("names"))
    if name == "join_path":
        return join_path(graph, args.get("from_table"), args.get("to_table"))
    return {"error": f"Unknown function '{name}'."}


# ============================================================
# 5. THE SCHEMA MAP IN GEMINI'S INSTRUCTIONS
# ============================================================

def schema_map(graph, hints):
    """Database overview for Gemini: complete map, or table list if very large."""
    tables = sorted(graph.nodes)

    if len(tables) > FULL_MAP_MAX_TABLES:
        lines = [f"DATABASE TABLES ({len(tables)}; the map is NOT complete - "
                 "use the lookup functions for columns, values and links):"]
        lines += [f"- {t} ({_kind_label(graph.nodes[t])}): "
                  f"{_table_summary(graph, t)}" for t in tables]
        return "\n".join(lines)

    lines = [f"DATABASE MAP ({len(tables)} tables and views; complete):"]
    for table in tables:
        attrs = graph.nodes[table]
        lines.append("")
        lines.append(f"{table} ({_kind_label(attrs)}): "
                     f"{attrs.get('comment') or '(no description)'}")
        parts = []
        for col in attrs["columns"]:
            text = f"{col['name']} {col['type']}"
            if col.get("primary_key"):
                text += " PK"
            if is_personal(graph, table, col["name"]):
                text += " personal"
            hint = hints.get(f"{table}.{col['name']}")
            if hint:
                text += " [" + "|".join(hint["values"]) + "]"
            # The [personal] tag is already shown as the word "personal".
            comment = re.sub(re.escape(PERSONAL_TAG), "", col.get("comment", ""),
                             flags=re.IGNORECASE).strip()
            if comment:
                text += f" ({comment})"
            parts.append(text)
        lines.append("  columns: " + ", ".join(parts))
        outgoing, _ = foreign_keys(graph, table)
        if outgoing:
            lines.append("  foreign keys: " + "; ".join(outgoing))
    return "\n".join(lines)


# ============================================================
# 6. KEYWORD MATCH (Python only - no Gemini call)
# ============================================================
# Compares the question's words with table names, column names and known
# values. Never decides what the question means and never writes SQL.

def _base_form(word):
    """Singular form for matching: opportunities -> opportunity, statuses -> status."""
    word = word.lower()
    if len(word) <= 4 or word.endswith(("ss", "us", "is")):
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("sses", "uses", "xes", "ches", "shes")):
        return word[:-2]
    if word.endswith("s"):
        return word[:-1]
    return word


def _name_tokens(name):
    """'subscription_terms' -> ['subscription', 'term'] (singular forms)."""
    return [_base_form(part) for part in name.lower().split("_") if part]


def _tables_named(graph, word, exact_only=False):
    """Tables named `word`: exactly, then ending with it, then containing it."""
    tables = sorted(graph.nodes)
    exact = [t for t in tables if _base_form(t) == word]
    if exact:
        return exact
    ending = [t for t in tables if _name_tokens(t)[-1:] == [word]]
    if ending or exact_only:
        return ending
    return [t for t in tables if word in _name_tokens(t)]


def _columns_matching(graph, table, word, table_word=None):
    """Columns named '<table word>_<word>' or having `word` as one name part."""
    hits = []
    for col in graph.nodes[table]["columns"]:
        name = col["name"].lower()
        if (table_word and name == f"{table_word}_{word}") or word in _name_tokens(name):
            hits.append(col["name"])
    return hits


def _tables_with_value(hints, words):
    """{'table.column': value} for known category values equal to `words`."""
    wanted = {" ".join(words), "_".join(words), "-".join(words)}
    found = {}
    for key, hint in hints.items():
        for value in hint.get("values", []):
            text = str(value).lower()
            if text in wanted or _base_form(text) in wanted:
                found[key] = value
    return found


def question_preview(graph, hints, question):
    """
    Match the question's words against the graph. Returns {"rows": [{"words",
    "how", "matches", "adds_tables"}], "tables", "bridges", "connected"}.
    """
    # Stop words first, so "does" never becomes "doe".
    words = [w if w in STOP_WORDS else _base_form(w)
             for w in re.findall(r"[a-z0-9]+", str(question).lower())]
    rows, tables, seen = [], [], set()
    leftover = []          # words that matched no table: checked in pass 2

    def add_row(phrase, how, matches, adds):
        if phrase in seen:
            return
        seen.add(phrase)
        rows.append({"words": phrase, "how": how, "matches": matches,
                     "adds_tables": adds})
        for table in adds:
            if table not in tables:
                tables.append(table)

    # ---- pass 1: table names, columns right after a table word, values --
    index, previous_table = 0, None
    while index < len(words):
        word = words[index]
        nxt = words[index + 1] if index + 1 < len(words) else None

        if word in STOP_WORDS or len(word) < 2:
            previous_table = None
            index += 1
            continue

        # Two words naming one table: "support ticket" -> support_ticket.
        if nxt and f"{word}_{nxt}" in graph:
            name = f"{word}_{nxt}"
            add_row(f"{word} {nxt}", "table name", [name], [name])
            previous_table, index = name, index + 2
            continue

        # Column right after a table word: "customer code".
        if previous_table:
            table_word = _base_form(previous_table.split("_")[-1])
            columns = _columns_matching(graph, previous_table, word, table_word)
            if columns:
                add_row(f"{table_word} {word}", "column of that table",
                        [f"{previous_table}.{c}" for c in columns], [])
                previous_table, index = None, index + 1
                continue

        # A table name wins over a value with the same text.
        named = _tables_named(graph, word, exact_only=True)
        if named:
            adds = named if len(named) <= PREVIEW_MAX_TABLES_PER_WORD else []
            add_row(word, "table name" if adds else
                    f"part of {len(named)} table names (too general)", named, adds)
            previous_table = named[0] if len(named) == 1 else None
            index += 1
            continue

        # Known category value: "EMEA", "critical", "in progress".
        values = (_tables_with_value(hints, [word, nxt]) if nxt else {}) \
            or _tables_with_value(hints, [word])
        if values:
            matched_tables = sorted({key.split(".")[0] for key in values})
            adds = matched_tables if len(matched_tables) <= PREVIEW_MAX_TABLES_PER_WORD else []
            add_row(word, "known value",
                    [f"{key} = '{value}'" for key, value in values.items()], adds)
            previous_table, index = None, index + 1
            continue

        named = _tables_named(graph, word)
        if named:
            adds = named if len(named) <= PREVIEW_MAX_TABLES_PER_WORD else []
            add_row(word, "table name" if adds else
                    f"part of {len(named)} table names (too general)", named, adds)
            previous_table = named[0] if len(named) == 1 else None
            index += 1
            continue

        leftover.append(word)
        previous_table = None
        index += 1

    # ---- pass 2: remaining words as columns of the tables found ----------
    for word in leftover:
        inside = [f"{t}.{c}" for t in tables for c in _columns_matching(graph, t, word)]
        if inside:
            add_row(word, "column of a matched table", inside, [])
            continue
        elsewhere = sorted({t for t in graph.nodes if _columns_matching(graph, t, word)})
        if elsewhere:
            add_row(word, f"column in {len(elsewhere)} other table(s) (not added)",
                    elsewhere[:6] + (["..."] if len(elsewhere) > 6 else []), [])
        else:
            add_row(word, "no match", [], [])

    # ---- connecting tables ------------------------------------------------
    path = find_join_path(graph, tables) if tables else []
    bridges = [t for t in (path or []) if t not in tables]
    return {"rows": rows, "tables": tables, "bridges": bridges,
            "connected": path is not None}
