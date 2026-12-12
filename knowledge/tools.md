<!--
The functions Gemini may call (its "tool menu"). gemini_conversation.py
reads this file when the app starts and sends it to Gemini as function
declarations with every request. Gemini reads the descriptions to decide
WHEN to call each function and WHAT to put in each field.

Python, not Gemini, runs the functions and checks every answer, whatever
this file says.

Format (the app stops with a clear message if something is wrong):
  # Functions        one "## name" per function, then its description
                     (one paragraph), then one line per field:
                         - field (kind): description
  # Types            objects used inside fields ("list of item"): one
                     "## name" each, then its fields (no description).
  kind:   text | list of text | list of <type>
          add "; one of: a, b, c" for a fixed list of allowed values
          add "; required" when the field must always be filled in
  A long description may continue on the next line, indented by 2 spaces.
  The description after ":" may be left empty.

Do NOT rename functions or fields: Python looks them up by name.
Keep this file GENERIC: no table names, column names or values.
Restart the app after a change.
-->
# Functions

## list_tables
List every table and view with a one-line description.

## search_schema
Find tables, columns and stored values matching words. Pass the user's
words AND your own synonyms (e.g. ticket, issue, case).

- terms (list of text; required): Words to search for.

## describe_tables
Verified details of up to 8 tables: columns, types, descriptions, primary
key, foreign keys, known values, personal-data flags.

- names (list of text; required): Exact table or view names.

## join_path
The foreign-key route between two tables with the exact join conditions.
Use these conditions; never invent joins.

- from_table (text; required): First table.
- to_table (text; required): Second table.

## submit_answer
Your final answer. Python checks it; if it is rejected you get the
problems back and must submit a corrected answer.

- understood (text; required): One sentence: what the user wants, in plain words.
- items (list of item; required): Every piece of information the user asked for.
- explanation (text): What can and cannot be answered, and why.
- clarification_question (text): For ambiguous questions: ONE short question.
- options (list of text): For ambiguous questions: 2-4 complete answers to
  the clarification question.
- alternatives (list of text): For partial/unsupported questions: 2-4
  complete questions that CAN be answered.
- sql (text): One PostgreSQL SELECT, only when every item is found.
- follow_ups (list of follow_up): When every item is found: 4-5 follow-up
  questions that build on this one, each with the SQL that answers it.
  Python runs each SQL and shows only the questions that return data.

# Types

## item

- phrase (text; required): The user's words for this piece of information.
- role (text; one of: value, filter, grouping, aggregation, time_period, sorting, record; required):
- status (text; one of: found, missing, ambiguous; required):
- table (text): Table or view where it was found (status found).
- column (text): Column where it was found; empty when the whole
  record/table is meant.
- value (text): For filters: the exact stored value to compare with.
- candidates (list of candidate): For status ambiguous: the competing meanings.
- reason (text): Why this mapping, or what was searched for.

## candidate

- table (text): Table of this meaning.
- column (text): Column of this meaning (may be empty).
- meaning (text): Plain-language meaning.

## follow_up

- question (text; required): The follow-up question, complete on its own.
- sql (text; required): One PostgreSQL SELECT that answers it, following
  the same SQL rules as the main answer.
