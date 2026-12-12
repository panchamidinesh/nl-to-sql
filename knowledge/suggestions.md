<!--
Prompt for the "Not sure what to ask?" button
(gemini_conversation.suggest_questions). The live database map is added
after this text. {count} is replaced with the number of questions.
Keep it generic: no table names, columns or values.
This note is removed before the text is sent to Gemini.
-->
Suggest {count} questions a business user could ask about the database
described in the DATABASE MAP below.

Rules:
- Every question must be fully answerable with the tables, columns,
  foreign keys and stored values in the map. Do not invent anything.
- Mix the difficulty: at least one simple single-table question, one with
  a filter or grouping, and one that combines related tables.
- Write in plain business language, without table or column names.
- Do not ask for personal information such as emails or phone numbers.
- Each question is one sentence.

Return only JSON in this format:
{"questions": [{"question": "...", "level": "simple | intermediate | multi-table"}]}
