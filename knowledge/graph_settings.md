<!--
Settings for knowledge_graph.py. Read by Python when the app starts;
NEVER sent to Gemini.

How to edit:
  - "## Settings": one line per setting, written as
        - `name` = `value` - explanation
    Only the name and the value are read; the explanation is for people.
    Every setting must stay in the list (the app stops with a clear
    message if one is missing). Restart the app after a change.
  - "## Stop words": words that never name a table or column. Only used
    by the keyword match shown on screen (no Gemini call). Lines that
    start with ">" are explanations and are ignored.

Keep this file GENERIC: no table names, column names or values.
-->
# Knowledge Graph settings

## Settings

- `max_join_hops` = `4` - a join route with more joins than this is almost certainly not what the user meant.
- `value_limit` = `10` - a text column is a "category" (its real values are read and shown to Gemini) only if it has at most this many different values.
- `value_max_length` = `40` - ... and only if no value is longer than this many characters.
- `value_timeout` = `3s` - time limit for each query that reads category values; a slow table is skipped.
- `full_map_max_tables` = `60` - up to this many tables the complete database map is sent to Gemini; above it only the table list, and Gemini uses the lookups.
- `max_describe_tables` = `8` - most tables one describe_tables lookup returns.
- `max_search_results` = `8` - most tables one search_schema lookup returns.
- `personal_tag` = `[personal]` - a column comment containing this tag marks personal data: its values are never read, and Gemini returns it only when the user explicitly asks.
- `preview_max_tables_per_word` = `3` - in the keyword match, a word that matches more tables than this is too general and adds no table.

## Stop words

> Ordinary English and request words. Separate them with spaces or new lines.

a an the all any each every some of in on at to for from by with without into
and or not no nor but if then than as is are was were be been being has have
had do does did who whom whose which what when where why how that this these
those it its their them they there our we us you your my me i show list give
find get display return returns tell see want need please sort sorted
including include includes also only just both per detail details information
info data record records many much more most less few
