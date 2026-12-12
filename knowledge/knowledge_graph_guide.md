<!--
Explanation of knowledge_graph.py for people. NOT read by the app and
NEVER sent to Gemini. The table names below are only examples from the
Pathfinder database.
-->
# How knowledge_graph.py works

> **Gemini explores, the Knowledge Graph supplies facts, Python enforces.**

`knowledge_graph.py` is the "supplies facts" part. Everything in it is
deterministic: it reads PostgreSQL's own catalogue and never guesses.
Gemini never sees the database directly - only what these functions return.

Files that belong to it:

| File | Used by | Holds |
|---|---|---|
| `knowledge_graph.py` | the app | the logic |
| `knowledge/graph_settings.md` | the app (Python) | limits, the personal-data tag, stop words |
| `knowledge/catalogue_queries.md` | the app (Python) | the read-only catalogue SQL |
| `knowledge/knowledge_graph_guide.md` | people | this explanation |

None of these three MD files is sent to Gemini.

## What is in the graph

A networkx `MultiDiGraph`:

- **node** = one table or view, with
  - `object_type` - `"BASE TABLE"` or `"VIEW"`
  - `comment` - the `COMMENT ON TABLE` text (`""` when there is none)
  - `columns` - list of `{name, type, nullable, ordinal_position, comment, primary_key}`
- **edge** = one foreign-key column pair, stored in BOTH directions,
  so paths can be followed either way. Example:
  `subscription.customer_id REFERENCES customer.customer_id` gives
  - `subscription -> customer` (source_column=customer_id, `reverse=False`, the declared direction)
  - `customer -> subscription` (source_column=customer_id, `reverse=True`, the mirrored copy)

The format is exactly the one used by nl_sql_claude, so the unchanged
`sql_validation.py` can check SQL against this graph.

## Why schema changes need no code changes

The graph is rebuilt from `information_schema` / `pg_catalog`. A new table,
column, foreign key or comment appears automatically. The app notices a
change through `schema_signature()` - one md5 fingerprint of the whole
structure (query `schema_signature`). New rows do not change it.

## 1. Reading the live schema - `build_graph`

Runs these catalogue queries (all read-only, see `catalogue_queries.md`):

1. `tables` - tables and views
2. `columns` - columns and types
3. `primary_keys`
4. `foreign_keys` - one row per column pair
5. `table_comments` and `column_comments` - business descriptions

Helpers:

- `get_column(graph, table, column)` - a column's details, or `None`.
- `is_personal(graph, table, column)` - personal data? Either source is enough:
  - the `[personal]` tag in the column comment (preferred, kept with the schema);
  - the name rules of `sql_validation.py` (email, phone, full_name, staff
    display names ...) - a safety net for new columns nobody tagged yet.
- `foreign_keys(graph, table)` - readable foreign keys, e.g. for `subscription`:
  - outgoing: `customer_id -> customer.customer_id`
  - incoming: `support_ticket.subscription_id -> subscription_id`

  Audit links (`created_by` / `updated_by -> app_user`) are left out: they
  only record who edited a row and must not connect records.

## 2. Real column values ("hints") - `load_value_hints`

Gemini needs real values to write correct filters: the user says
"critical tickets", the database stores `severity = 'critical'`.

Result format (also what `validate_sql` expects):

```
{"support_ticket.severity": {"values": ["critical", "high", ...],
                             "source": "allowed", "complete": True}}
```

`complete` = the list holds every possible value, so the validator may
reject a filter that uses any other value.

Steps:

1. **CHECK constraints** (query `check_constraints`) give complete lists.
   `parse_check_values` turns
   `CHECK ((severity = ANY (ARRAY['low'::text, 'high'::text])))` into
   `{"severity": ["low", "high"]}`.
2. **Short category columns, decided by the data.** For the other text
   columns of each table ONE query counts distinct values and measures
   the longest one, without reading the values:
   `SELECT COUNT(DISTINCT region), MAX(LENGTH(region)), ...`.
   Only columns with 1..`value_limit` values of at most `value_max_length`
   characters are then read with `SELECT DISTINCT`. Example:
   `support_ticket.category` qualifies, `support_ticket.subject` does not.
   These two queries are built in Python (`_read_category_values`) because
   table and column names must be quoted safely.

Personal columns are never counted or read. Everything runs read-only
with the `value_timeout` limit; a table that fails is skipped.

## 3. Join paths - `find_join_path`

Join routes are computed here, never invented by Gemini. `_join_graph`
makes an undirected, weighted copy of the graph:

- audit links are dropped - "who edited it" is not a business relationship;
- the staff table (`app_user`) is removed unless it is one of the tables
  asked for, otherwise everything would be "connected" through staff;
- an optional (nullable) foreign key costs 1.5, a mandatory one 1.0, so
  the most natural business route wins.

Each edge remembers its exact join condition. A route longer than
`max_join_hops` is rejected. Example:
`["customer", "support_ticket"] -> ["customer", "subscription", "support_ticket"]`.

`gemini_conversation.review_answer()` uses it to check that Gemini's
tables can really be joined.

## 4. Lookup functions Gemini can call

Gemini asks for a "function call"; `gemini_conversation.py` calls
`run_lookup()`, which runs one of these and sends the dictionary back.
Unknown names never raise an error - they come back with "did you mean"
suggestions so Gemini can correct itself instead of guessing.

| Lookup | Returns |
|---|---|
| `list_tables()` | every table/view with a one-line description |
| `search_schema(terms)` | up to `max_search_results` tables whose name, column names, comments or real values contain one of the words (singular/plural alike), with the tables linked to them |
| `describe_tables(names)` | full details of up to `max_describe_tables` tables: primary key, foreign keys both ways, each column with type, description, known values and a personal-data flag |
| `join_path(from, to)` | the route and the exact join conditions, e.g. `customer -> subscription -> support_ticket` with `subscription.customer_id = customer.customer_id`, ... |

`search_schema` matching is deliberately plain: Gemini is told to pass
the user's words AND its own synonyms (e.g. overdue, late, ticket, issue,
case). Understanding synonyms is Gemini's job; finding them is ours.

## 5. The database map - `schema_map`

Text placed in Gemini's instructions.

- Up to `full_map_max_tables` tables: every table with its description,
  all columns (with known values) and foreign keys - most questions then
  need no lookups at all, which saves Gemini calls.
- More tables: only the table list; Gemini uses the lookups.

Example line:

```
support_ticket (table): Support tickets ...
  columns: ticket_id uuid PK, severity text [low|medium|high|critical], ...
  foreign keys: subscription_id -> subscription.subscription_id; ...
```

## 6. Keyword match - `question_preview` (no Gemini call)

A quick, mechanical first look at the question, shown on screen while
Gemini works and kept even when Gemini is unavailable (e.g. 503). It only
compares words with table names, column names and known values. It does
NOT decide what the question means and never produces SQL.

Words are made singular by `_base_form` (opportunities -> opportunity,
statuses -> status, addresses -> address, tickets -> ticket; words of 4
letters or less stay as they are). Stop words (`graph_settings.md`) are
recognised first, so "does" never becomes "doe".

Pass 1, word by word:

1. two words naming one table: "support ticket" -> `support_ticket`;
2. a column right after a table word: "customer code" -> `customer.customer_code`;
3. a table name (exact, or the name ends with the word): "ticket" -> `support_ticket`.
   A table name wins over a value: "customer" is the customer table, even
   though 'customer' is also a stored value elsewhere;
4. a known value: "EMEA", "critical", "in progress";
5. part of a table name: "usage" -> `product_usage_snapshot`.

A word matching more than `preview_max_tables_per_word` tables is "too
general" and adds no table.

Pass 2: remaining words are looked for as columns of the tables already
found; otherwise they are only listed (a column name alone, like "date",
is too general to choose a table).

Finally `find_join_path` adds any bridge tables needed to connect them.

Example: "Show customers with their subscription status"

| Words | Matched as | Result |
|---|---|---|
| customers | table name | customer |
| subscription | table name | subscription |
| subscription status | column of that table | subscription.status |
