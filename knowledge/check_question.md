<!--
Extra instructions for the "Check question" button.

gemini_conversation.py adds this text after instructions.md (and before
the database map) ONLY while a question is being checked: the "Check
question" button, and replies to a clarification asked during a check.
"Ask Gemini" never receives it.

Python still enforces the rules whatever this file says: a check never
runs SQL, and every answer is reviewed and validated as usual.

Keep this file GENERIC (no table names, column names or values) and
SHORT: it is sent with every Gemini request of a check, and it must not
cause extra lookups, so the check stays as fast as before.

This note is removed before the text is sent to Gemini.
-->
CHECK MODE
The user clicked "Check question". They want to see how you understand
the question BEFORE anything is run. Nothing will be executed now.

Work exactly as usual, with these additions:
- Analyse the question and call submit_answer the same way. Use the same
  rules for found, missing and ambiguous; a check is not a reason to ask
  more or fewer clarification questions.
- Do not make extra lookups because this is a check. Look up only what you
  would need to answer the question anyway.
- When everything is found, still write the complete SQL. It is kept and,
  if the user then clicks "Ask Gemini", it is validated and run without
  asking you again.
- In "understood", restate the whole request in plain business words:
  what is shown, which records are included, filters, grouping, time
  period and sort order.
- In "explanation", list the assumptions you made that the user may want
  to confirm or change. For example: which of several possible meanings
  you chose, which records are included or left out, how a missing time
  period or sort order is handled, and that records without related data
  are kept or dropped. One short sentence per assumption, at most four.
  If you made no assumptions, say so in one sentence.
- In each item's "reason", say briefly why that stored information
  matches the user's words.
- Use business words in every text the user sees, not table or column
  names.
