"""
database.py - PostgreSQL connection and read-only query execution.

get_connection() is unchanged from nl_sql_claude (same host, port,
database and user; the password always comes from the app's sidebar).

execute_read_query() was moved here from nl_sql_claude's app.py without
changing its behaviour. It is only ever called by
gemini_conversation.make_sql_runner(), right after the SQL has passed
sql_validation.validate_sql - never directly with Gemini's text.
"""

import getpass
import psycopg2


def get_connection(password):
    """Create and return a PostgreSQL database connection."""
    return psycopg2.connect(
        host="127.0.0.1",
        port=5433,
        database="pathfinder_db",
        user="pathfinder_user",
        password=password
    )


def execute_read_query(db_password, sql):
    """
    Run one validated SELECT and return (column_names, rows).

    Three independent protections, in addition to the validation gate:
      - the session is READ ONLY: PostgreSQL itself refuses any write;
      - statement_timeout = 10s: a runaway query is cancelled;
      - the transaction is always rolled back, never committed.
    Raises psycopg2.Error if PostgreSQL rejects or cancels the query.
    """

    conn = get_connection(db_password)

    try:
        conn.set_session(readonly=True, autocommit=False)

        with conn.cursor() as cursor:
            # SET LOCAL: the timeout applies to this transaction only.
            cursor.execute("SET LOCAL statement_timeout = '10s'")
            cursor.execute(sql)

            if cursor.description is None:
                raise ValueError("Query returned no result table.")

            columns = [item[0] for item in cursor.description]
            rows = cursor.fetchall()

        conn.rollback()
        return columns, rows

    finally:
        if not conn.closed:
            # Status 0 = idle; anything else means a transaction is open.
            if conn.get_transaction_status() != 0:
                conn.rollback()
            conn.close()


if __name__ == "__main__":
    password = getpass.getpass("Enter your PostgreSQL password: ")

    try:
        conn = get_connection(password)
        print("Database connection successful!")

        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM customer;")
        customer_count = cursor.fetchone()[0]

        print(f"Customers available: {customer_count}")

        cursor.close()
        conn.close()
        print("Connection closed successfully.")

    except psycopg2.Error as e:
        print("Database connection failed:")
        print(e)
