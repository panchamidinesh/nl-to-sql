"""
Manual check against the REAL Gemini API and the REAL PostgreSQL database.

The automated tests use fakes. This script answers the questions they
cannot: does gemini-3.8-flash follow the function-calling protocol with
our tools, and does the whole flow work on the live database?

Run it yourself from the project folder (it asks for both credentials;
nothing is stored):
    python tests/live_check.py
It only reads: queries go through the same validation gate and the same
read-only execution as the app.
"""

import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


import gemini_conversation as gc  # noqa: E402
import knowledge_graph as kg  # noqa: E402

QUESTIONS = [
    "Which customers are in the EMEA region?",                  # supported
    "Which overdue support tickets does each customer have?",   # joins
    "Show revenue by customer",                                 # ambiguous?
    "Show customers with their NPS score and churn risk",       # partial
    "What are the salaries of our employees?",                  # unsupported
]


def main():
    api_key = getpass.getpass("Gemini API key: ")
    db_password = getpass.getpass("PostgreSQL password: ")

    graph = kg.build_graph(db_password)
    hints = kg.load_value_hints(db_password, graph)
    commented = sum(1 for t in graph.nodes if graph.nodes[t]["comment"])
    print(f"Graph: {graph.number_of_nodes()} tables/views, "
          f"{graph.number_of_edges() // 2} foreign-key links, {len(hints)} value lists, "
          f"{commented} tables with comments")

    client = gc.make_client(api_key)    # same time limit and retries as the app
    run_sql = gc.make_sql_runner(graph, hints, db_password)

    for question in QUESTIONS:
        print("\n" + "=" * 70 + f"\n{question}")
        conversation = gc.Conversation(client, graph, hints)
        try:
            outcome = conversation.ask(question, run_sql)
        except Exception as error:  # noqa: BLE001
            print(f"  ERROR: {type(error).__name__}: {error}")
            continue
        for lookup in conversation.lookups:
            print(f"  lookup: {lookup['function']}({lookup['arguments']})")
        answer = outcome.answer
        print(f"  state: {outcome.state}   Gemini calls: {conversation.gemini_calls}"
              f"   corrections: {conversation.corrections}")
        if answer:
            print(f"  understood: {answer.understood}")
            for item in answer.items:
                where = ".".join(p for p in (item["table"], item["column"]) if p)
                print(f"    - {item['phrase']!r}: {item['status']} {where} {item['value']}")
            if answer.clarification_question:
                print(f"  asks: {answer.clarification_question} {answer.options}")
            if answer.alternatives:
                print(f"  alternatives: {answer.alternatives}")
        for attempt in conversation.attempts:
            print(f"  SQL: {attempt.sql}")
            print(f"  checks ok: {attempt.validation.ok} "
                  f"{[p.message for p in attempt.validation.problems]}")
        if outcome.rows is not None:
            print(f"  rows: {len(outcome.rows)}")
        if outcome.message:
            print(f"  message: {outcome.message}")


if __name__ == "__main__":
    main()
