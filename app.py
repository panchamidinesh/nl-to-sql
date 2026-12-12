"""
app.py - the Streamlit screen of PATHFINDER NL-to-SQL (v2).

This file only coordinates and displays. The intelligence lives elsewhere:

    knowledge_graph.py      verified facts from the live database
    gemini_conversation.py  Gemini's reasoning + Python's checks
    sql_validation.py       the final gate before any SQL runs (unchanged)
    database.py             connection + read-only execution

WHAT HAPPENS WHEN YOU CLICK
    Check question   Gemini analyses the question (looking things up in
                     the Knowledge Graph as needed). Nothing is executed.
                     Gemini also receives knowledge/check_question.md, so
                     it restates the request and lists its assumptions.
    Ask Gemini       Same analysis; if the question is fully supported the
                     SQL goes through validate_sql and, only if it passes,
                     runs on PostgreSQL. Asking the same question again
                     re-validates and re-runs the same SQL: 0 Gemini calls.
    An option / your reply
                     Goes back into the SAME Gemini conversation, so Gemini
                     keeps everything it already looked up.
    A suggested question
                     Fills the question box; it is checked like any other
                     question when you click Check or Ask.

Session state (st.session_state):
    resources        graph, value hints and schema signature (built once,
                     rebuilt automatically when the schema changes)
    conversation     the current gemini_conversation.Conversation
    conversation_key the question text that started it
    outcome          the latest Outcome to display
    stats            runtime / Gemini calls of the latest action
    last_action      "check" or "ask" (decides whether a reply may run SQL)
    suggestions      example questions (generated once per session)
    preview          keyword match of the question (Python only, no
                     Gemini) - shown even when Gemini is unavailable

WHAT YOU SEE EVEN WHEN GEMINI FAILS
    Before Gemini is called, Python matches the words of the question
    against the Knowledge Graph (knowledge_graph.question_preview) and
    draws the tables they point to. This is shown while Gemini works and
    stays on screen if Gemini is busy ("503 UNAVAILABLE") - it needs no
    Gemini call. Gemini's own mapping, when it arrives, is shown as well.
"""

import hashlib
import re
import textwrap
import time

import matplotlib.pyplot as plt
import networkx as nx
import pandas as pd
import psycopg2
import sqlglot
import streamlit as st
from sqlglot import exp

import gemini_conversation as gc
import knowledge_graph as kg


# ============================================================
# 1. PAGE, SIDEBAR AND SESSION STATE
# ============================================================

st.set_page_config(
    page_title="Pathfinder NL-to-SQL — Knowledge Graph",
    page_icon="🔎",
    layout="wide",
)

st.title("Pathfinder NL-to-SQL — Knowledge Graph")
st.caption(
    "Ask questions about your customer-success database. Gemini explores "
    "the schema through the Knowledge Graph; every query is checked before "
    "it runs."
)

STATE_DEFAULTS = {
    "resources": None,
    "conversation": None,
    "conversation_key": None,
    "outcome": None,
    "stats": None,
    "last_action": None,
    "suggestions": None,
    "show_suggestions": False,
    "preview": None,
}

for _key, _default in STATE_DEFAULTS.items():
    if _key not in st.session_state:
        st.session_state[_key] = _default


def reset_session():
    """Forget the graph, conversation and suggestions (Reload button)."""
    for key, default in STATE_DEFAULTS.items():
        st.session_state[key] = default


# The sidebar inputs are exactly the same as in nl_sql_claude: both
# credentials are typed in here and never stored in files.
with st.sidebar:
    st.subheader("Configuration")
    api_key = st.text_input("Gemini API key", type="password")
    db_password = st.text_input("PostgreSQL password", type="password")
    st.button(
        "Reload database structure",
        help="Schema changes are detected automatically. Use this after "
             "the data itself changes (e.g. new category values).",
        on_click=reset_session,
    )

# All instruction files must exist; stop with a clear message otherwise.
try:
    gc.load_instructions("instructions")
    gc.load_instructions("check_question")
    gc.load_instructions("suggestions")
except FileNotFoundError as missing:
    st.error(f"A file in the 'knowledge' folder is missing:\n\n{missing}")
    st.stop()


# ============================================================
# 2. THE KNOWLEDGE GRAPH FOR THIS SESSION
# ============================================================

def get_resources(db_password):
    """
    Return {"graph", "hints", "signature", ...}, building them only when
    needed.

    Rebuilt when:
      - the password changes (it may be a different database user), or
      - schema_signature() changes: a table, column, key, constraint or
        comment was added/changed. This is how schema evolution is picked
        up without restarting the app or editing any file.
    A rebuild also ends the current conversation, because Gemini's
    knowledge of the old schema is no longer valid.
    """

    password_key = hashlib.sha256(db_password.encode("utf-8")).hexdigest()[:16]
    signature = kg.schema_signature(db_password)
    cached = st.session_state.resources

    if cached and cached["password_key"] == password_key \
            and cached["signature"] == signature:
        return cached

    graph = kg.build_graph(db_password)
    notes = []
    try:
        hints = kg.load_value_hints(db_password, graph)
    except psycopg2.Error as error:
        hints = {}
        notes.append(f"Column values unavailable: {error}")

    resources = {"password_key": password_key, "signature": signature,
                 "graph": graph, "hints": hints, "notes": notes}

    st.session_state.resources = resources
    st.session_state.conversation = None
    st.session_state.suggestions = None
    return resources


def normalize_question(text):
    """Comparison key for a question: lower case, single spaces."""
    return re.sub(r"\s+", " ", str(text or "").strip().lower()).rstrip(" ?.!")


# ============================================================
# 3. RUNNING AN ACTION (check, ask, reply)
# ============================================================

def run_action(kind, question, reply=None):
    """
    Perform one user action and store its Outcome in session state.

    kind = "check" : understand only, never execute
           "ask"   : understand and, if supported, validate + execute
           "reply" : send the user's reply/option to the same conversation

    Which Gemini work is needed:
      - new question (or none yet)        -> new Conversation, 1+ calls
      - same question, Ask, supported     -> run_current(): validate and
                                             run the existing SQL again
      - same question, otherwise          -> nothing new; keep the result
    """

    started = time.perf_counter()
    conversation = st.session_state.conversation
    calls_before = conversation.gemini_calls if conversation else 0

    try:
        resources = get_resources(db_password)
        conversation = st.session_state.conversation   # may have been reset
        graph, hints = resources["graph"], resources["hints"]
        client = gc.make_client(api_key)    # with time limit and retries

        executes = kind == "ask" or (kind == "reply" and st.session_state.last_action == "ask")
        # run_sql validates EVERY query immediately before executing it.
        run_sql = gc.make_sql_runner(graph, hints, db_password) if executes else None

        key = normalize_question(question)
        same = (conversation is not None and not conversation.broken
                and st.session_state.conversation_key == key)

        if kind == "reply":
            if not same:
                st.session_state.outcome = gc.Outcome(
                    "failed", message="That conversation has ended. Please ask "
                                      "the question again.")
                return
            conversation.client = client
            calls_before = conversation.gemini_calls
            outcome = conversation.ask(reply, run_sql)

        elif same:
            conversation.client = client
            calls_before = conversation.gemini_calls
            answer = conversation.answer
            if kind == "ask" and answer and answer.status == "supported":
                outcome = conversation.run_current(run_sql)
            else:
                outcome = st.session_state.outcome   # nothing new to do

        else:
            conversation = gc.Conversation(client, graph, hints)
            calls_before = 0
            st.session_state.conversation = conversation
            st.session_state.conversation_key = key
            outcome = conversation.ask(question, run_sql)

        if kind != "reply":
            st.session_state.last_action = kind
        st.session_state.outcome = outcome

    except Exception as error:  # noqa: BLE001 - shown to the user
        st.session_state.outcome = gc.Outcome(
            "failed", message=f"{type(error).__name__}: {error}")

    finally:
        conversation = st.session_state.conversation
        st.session_state.stats = {
            "seconds": time.perf_counter() - started,
            "gemini_calls": (conversation.gemini_calls - calls_before) if conversation else 0,
            "corrections": conversation.corrections if conversation else 0,
        }


# Button callbacks: they only record what was clicked; the work happens
# in the main script below, after Streamlit reruns.

def use_question(text):
    """A suggested/alternative question fills the question box."""
    st.session_state.question_input = text
    st.session_state.show_suggestions = False


def ask_follow_up(text):
    """'Ask this': the chosen follow-up becomes the question and is asked."""
    use_question(text)
    st.session_state.pending_ask = True


def send_option(text):
    """A clarification option is sent as the user's reply."""
    st.session_state.pending_reply = text


def send_typed_reply():
    text = st.session_state.get("reply_input", "").strip()
    if text:
        st.session_state.pending_reply = text
    st.session_state.reply_input = ""


# ============================================================
# 4. QUESTION INPUT AND BUTTONS
# ============================================================

st.subheader("Ask a question")

question = st.text_area(
    "Enter your question",
    placeholder="Example: Show all customers and their support tickets",
    height=100,
    key="question_input",
)

buttons = st.columns([1, 1, 3])
check_clicked = buttons[0].button("Check question")
ask_clicked = buttons[1].button("Ask Gemini", type="primary")
# A follow-up's "Ask this" works like clicking Ask Gemini (full flow).
ask_clicked = st.session_state.pop("pending_ask", False) or ask_clicked
samples_clicked = buttons[2].button("Not sure what to ask?")

pending_reply = st.session_state.pop("pending_reply", None)

# The work itself is done at the end of the script (section 7), after all
# display functions are defined; it is drawn here, under the buttons.
pending_work = None
work_area = st.empty()

if check_clicked or ask_clicked or pending_reply:
    if not api_key or not db_password:
        st.warning("Enter the Gemini API key and the PostgreSQL password in the sidebar.")
    elif not question.strip():
        st.warning("Please enter a question.")
    else:
        kind = "reply" if pending_reply else ("ask" if ask_clicked else "check")
        pending_work = (kind, question, pending_reply)

if samples_clicked:
    st.session_state.show_suggestions = not st.session_state.show_suggestions


# ============================================================
# 5. EXAMPLE QUESTIONS
# ============================================================

def show_suggestions():
    """Generate example questions once per session and show them as buttons."""

    if st.session_state.suggestions is None:
        if not api_key or not db_password:
            st.info("Enter the Gemini API key and PostgreSQL password first.")
            return
        try:
            with st.spinner("Gemini is preparing example questions..."):
                resources = get_resources(db_password)
                st.session_state.suggestions = gc.suggest_questions(
                    gc.make_client(api_key), resources["graph"], resources["hints"])
        except Exception as error:  # noqa: BLE001
            st.error(f"Could not prepare example questions: {error}")
            return

    if not st.session_state.suggestions:
        st.info("No example questions are available right now.")
        return

    st.markdown("**Example questions** (click one, then Check or Ask):")
    for index, text in enumerate(st.session_state.suggestions):
        st.button(text, key=f"suggestion_{index}", on_click=use_question, args=(text,))


if st.session_state.show_suggestions:
    show_suggestions()


# ============================================================
# 6. DISPLAYING THE OUTCOME
# ============================================================

STATUS_TITLES = {
    "answered": "✅ Answered",
    "ready": "✅ This question can be answered. Click **Ask Gemini** to run it.",
    "ambiguous": "❓ Your question could be read in more than one way.",
    "partially_supported": "⚠️ Only part of your question can be answered.",
    "unsupported": "⛔ This question can't be answered with the available data.",
}

CHECK_ICONS = {"passed": "✅", "failed": "❌", "not run": "⚪"}

# Coloured verdict on the question, from the status Python worked out
# (gemini_conversation.derive_status): green = valid, orange = ambiguous,
# red = something (or everything) is missing.
QUESTION_VERDICTS = {
    "supported": ("green", "🟢 VALID QUESTION — everything you asked for was found."),
    "ambiguous": ("orange", "🟠 AMBIGUOUS QUESTION — part of it can be read in more than one way."),
    "partially_supported": ("red", "🔴 SOMETHING IS MISSING — part of the question is not in the database."),
    "unsupported": ("red", "🔴 MISSING — the database does not hold what this question asks for."),
}

ITEM_COLOURS = {"found": "green", "ambiguous": "orange", "missing": "red"}


def show_verdict(answer):
    """One coloured line (valid / ambiguous / missing) + item counts."""
    colour, text = QUESTION_VERDICTS[answer.status]
    st.markdown(f"### :{colour}-background[{text}]")
    counts = [f":{ITEM_COLOURS[s]}[**{n} {s}**]" for s in ("found", "ambiguous", "missing")
              if (n := sum(1 for item in answer.items if item["status"] == s))]
    if counts:
        st.markdown("Parts of your question: " + " · ".join(counts))


def show_understanding(answer, conversation):
    """What Gemini understood, item by item, and what it looked up."""

    if answer.understood:
        st.markdown(f"**What I understood:** {answer.understood}")
    if answer.explanation:
        st.markdown(answer.explanation)
    for note in answer.notes:
        st.caption(note)

    if answer.items:
        with st.expander("How the question was mapped to the database"):
            st.dataframe(pd.DataFrame([{
                "Your words": item["phrase"],
                "Role": item["role"],
                "Status": item["status"],
                "Where": ".".join(p for p in (item["table"], item["column"]) if p)
                         or ", ".join(f"{c['table']}.{c['column']}".strip(".")
                                      for c in item["candidates"]),
                "Value": item["value"],
                "Reason": item["reason"],
            } for item in answer.items]), width="stretch", hide_index=True)


def show_lookups(conversation):
    """What Gemini looked up in the Knowledge Graph (also after a failure)."""
    if conversation and conversation.lookups:
        with st.expander(f"Knowledge Graph lookups by Gemini ({len(conversation.lookups)})"):
            for lookup in conversation.lookups:
                st.markdown(f"`{lookup['function']}({lookup['arguments']})`")
                st.caption(lookup["result"])


def show_preview(preview, expanded=False):
    """
    The keyword match (Python only, no Gemini): which words of the
    question were found in the Knowledge Graph, and how.
    """
    if not preview:
        return
    with st.expander("Words from your question found in the Knowledge Graph "
                     "(Python keyword match — no Gemini)", expanded=expanded):
        if preview["rows"]:
            st.dataframe(pd.DataFrame([{
                "Your words": row["words"],
                "Matched as": row["how"],
                "Found in the Knowledge Graph": ", ".join(row["matches"]) or "—",
                "Adds table": ", ".join(row["adds_tables"]) or "—",
            } for row in preview["rows"]]), width="stretch", hide_index=True)
        else:
            st.caption("None of the words matched a table, column or known value.")
        if preview["tables"]:
            text = "Tables from your words: " + ", ".join(preview["tables"])
            if preview["bridges"]:
                text += " · connecting tables: " + ", ".join(preview["bridges"])
            if not preview["connected"]:
                text += " · these tables are not connected by foreign keys"
            st.caption(text)
        st.caption("This is a simple word match for orientation. Gemini decides "
                   "what the question means; Python then checks Gemini's answer.")


def preview_tables(preview):
    """Tables to draw for a keyword match (matched + connecting)."""
    return (preview["tables"] + preview["bridges"]) if preview else []


def gemini_unavailable(message):
    """True for 'Gemini is busy / unreachable' errors (not our own errors)."""
    text = str(message or "")
    return any(marker in text for marker in (
        "503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "500", "INTERNAL",
        "Timeout", "timed out", "ConnectError"))


def show_follow_up(answer):
    """Clarification options, alternatives and the free-text reply box."""

    st.info("No query was run.")

    if answer.clarification_question:
        st.markdown(f"**{answer.clarification_question}**")
        for index, option in enumerate(answer.options):
            st.button(option, key=f"option_{index}", on_click=send_option, args=(option,))

    if answer.alternatives:
        st.markdown("**Questions that can be answered instead** (click to use):")
        for index, text in enumerate(answer.alternatives):
            st.button(text, key=f"alternative_{index}", on_click=use_question, args=(text,))

    st.text_input("Or reply to Gemini in your own words", key="reply_input")
    st.button("Send reply", on_click=send_typed_reply)


def show_explore_further(answer):
    """Follow-up questions after an answered question (dropdown + buttons)."""

    current = st.session_state.conversation_key
    questions = [q for q in answer.follow_ups if normalize_question(q) != current]
    if not questions:
        return

    st.subheader("Explore further")
    st.caption("Each suggestion was checked before it was shown: its query "
               "passed every SQL check and returned data.")
    choice = st.selectbox("Follow-up questions based on your question", questions)
    buttons = st.columns([1, 1, 3])
    buttons[0].button("Ask this", on_click=ask_follow_up, args=(choice,))
    buttons[1].button("Edit before asking", on_click=use_question, args=(choice,))


def show_sql_attempts(attempts):
    """Each SQL version and its validation checks (corrections included)."""

    for number, attempt in enumerate(attempts):
        label = "Generated SQL" if number == 0 else f"Corrected SQL (correction {number})"
        st.markdown(f"**{label}**")
        st.code(attempt.sql, language="sql")
        validation = attempt.validation
        title = "SQL checks: all passed" if validation.ok else "SQL checks: problems found"
        with st.expander(title, expanded=not validation.ok):
            for status, check in validation.summary():
                st.markdown(f"{CHECK_ICONS[status]} {check}")
            for problem in validation.problems:
                st.caption(problem.message)


def sql_tables(sql, graph):
    """Tables used by a query (for the diagram); [] if it cannot be parsed."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001
        return []
    return sorted({t.name for t in tree.find_all(exp.Table) if t.name in graph})


def show_graph(graph, hints, tables, source=""):
    """Diagram and column details of the tables for this question."""

    st.subheader("Knowledge Graph Visualization")
    with st.expander("View question-specific Knowledge Graph", expanded=True):
        if source:
            st.caption(source)
        draw_graph(graph, tables)
        for table in tables:
            attrs = graph.nodes[table]
            with st.expander(f"{table} — {attrs.get('comment') or attrs['object_type'].lower()}"):
                st.dataframe(pd.DataFrame([{
                    "Column": col["name"],
                    "Type": col["type"],
                    "Description": col.get("comment", ""),
                    "Known values": ", ".join(hints.get(f"{table}.{col['name']}", {}).get("values", [])),
                } for col in attrs["columns"]]), width="stretch", hide_index=True)


def draw_graph(graph, tables):
    """Draw the chosen tables and the foreign keys between them."""

    view = nx.Graph()
    view.add_nodes_from(tables)
    labels = {}
    for source, target, attrs in graph.edges(data=True):
        if source in tables and target in tables and not attrs["reverse"] and source != target:
            view.add_edge(source, target)
            labels[(source, target)] = f"{attrs['source_column']} → {attrs['target_column']}"

    if view.number_of_nodes() == 0:
        st.info("No tables to show.")
        return

    size = view.number_of_nodes()
    fig, ax = plt.subplots(figsize=(max(8, min(18, size * 2.5)), max(4, min(12, size * 1.5))))
    try:
        positions = (nx.kamada_kawai_layout(view) if view.number_of_edges()
                     else nx.spring_layout(view, seed=42))
        nx.draw_networkx_edges(view, positions, ax=ax, edge_color="#94a3b8", width=1.5)
        nx.draw_networkx_nodes(view, positions, ax=ax, node_color="#f59e0b",
                               node_size=2800, edgecolors="#e2e8f0")
        nx.draw_networkx_labels(view, positions, ax=ax, font_size=8, font_weight="bold",
                                labels={n: "\n".join(textwrap.wrap(n.replace("_", " "), 18))
                                        for n in view.nodes})
        nx.draw_networkx_edge_labels(view, positions, edge_labels=labels, ax=ax, font_size=7)
        ax.set_title("Question-Specific Knowledge Graph")
        ax.axis("off")
        fig.tight_layout()
        st.pyplot(fig, width="stretch")
    finally:
        plt.close(fig)


def show_outcome():
    """Render the latest Outcome from session state."""

    outcome = st.session_state.outcome
    if outcome is None:
        return

    conversation = st.session_state.conversation
    resources = st.session_state.resources
    preview = st.session_state.preview
    answer = outcome.answer

    if answer and answer.status in QUESTION_VERDICTS:
        show_verdict(answer)

    if outcome.state == "failed":
        st.error(f"Unable to answer this question: {outcome.message}")
        if gemini_unavailable(outcome.message):
            st.info("Gemini is busy or unreachable right now, so no SQL was "
                    "generated. The word match and the Knowledge Graph below "
                    "come from the database only (no Gemini needed). Please "
                    "try again in a minute.")
    else:
        title = STATUS_TITLES[outcome.state]
        (st.success if outcome.state in ("answered", "ready") else st.warning)(title)

    if answer:
        show_understanding(answer, conversation)
        if outcome.state in ("ambiguous", "partially_supported", "unsupported"):
            show_follow_up(answer)

    # Always available: Python's word match, and Gemini's lookups so far.
    show_preview(preview, expanded=answer is None)
    show_lookups(conversation)

    # The diagram is always drawn. Which tables:
    #   answered        -> tables in the executed SQL + Gemini's mapping
    #   Gemini answered -> Gemini's mapped tables (+ connecting tables)
    #   no Gemini answer (e.g. 503) -> the tables from the word match
    attempts = conversation.attempts if conversation else []
    if resources:
        graph = resources["graph"]
        if outcome.state == "answered" and attempts:
            tables = sorted(set(sql_tables(attempts[-1].sql, graph)) | set(answer.tables))
            source = "Tables used by the executed SQL."
        elif answer and answer.tables:
            tables = kg.find_join_path(graph, answer.tables) or sorted(answer.tables)
            source = "Tables Gemini mapped your question to (plus connecting tables)."
        else:
            tables = [t for t in preview_tables(preview) if t in graph]
            source = ("Tables matched from your words by Python (no Gemini), "
                      "plus the tables that connect them.")
        if tables:
            show_graph(graph, resources["hints"], tables, source)

    if attempts and outcome.state in ("answered", "failed"):
        st.subheader("SQL")
        show_sql_attempts(attempts)

    if outcome.state == "answered":
        st.subheader("Results")
        st.success(f"Query completed: {len(outcome.rows)} row(s) returned.")
        st.dataframe(pd.DataFrame(outcome.rows, columns=outcome.columns),
                     width="stretch")
        show_explore_further(answer)

    stats = st.session_state.stats
    if stats:
        st.caption(f"Runtime: {stats['seconds']:.2f} seconds · "
                   f"Gemini calls: {stats['gemini_calls']} · "
                   f"SQL corrections: {stats['corrections']}")
    if resources and resources["notes"]:
        for note in resources["notes"]:
            st.caption(note)


# ============================================================
# 7. DOING THE WORK (drawn under the buttons, in `work_area`)
# ============================================================

def prepare_preview(question):
    """
    Python-only first look at the question (no Gemini): match its words
    against the Knowledge Graph, store the result and draw it at once, so
    it is visible while Gemini is still working.
    """
    st.session_state.preview = None
    try:
        resources = get_resources(db_password)
    except Exception:  # noqa: BLE001 - run_action reports database problems
        return
    preview = kg.question_preview(resources["graph"], resources["hints"], question)
    st.session_state.preview = preview
    show_preview(preview, expanded=True)
    tables = preview_tables(preview)
    if tables:
        show_graph(resources["graph"], resources["hints"], tables,
                   "Tables matched from your words by Python (no Gemini). "
                   "Gemini is now deciding what the question means...")


if pending_work:
    with work_area.container():
        prepare_preview(pending_work[1])
        with st.spinner("Gemini is exploring the Knowledge Graph..."):
            run_action(*pending_work)
    work_area.empty()      # the full result is drawn by show_outcome()

show_outcome()
