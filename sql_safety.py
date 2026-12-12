
import re


def is_safe_read_query(sql):
    if not isinstance(sql, str):
        return False

    cleaned = sql.strip()

    if not cleaned:
        return False

    if not re.match(r"^(SELECT|WITH)\b", cleaned, re.IGNORECASE):
        return False

    without_trailing_semicolon = cleaned.rstrip().removesuffix(";")
    if ";" in without_trailing_semicolon:
        return False

    if "--" in cleaned or "/*" in cleaned or "*/" in cleaned:
        return False

    blocked = (
        r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|"
        r"GRANT|REVOKE|COPY|CALL|DO|EXECUTE|INTO|"
        r"PG_READ_FILE|PG_READ_BINARY_FILE|PG_WRITE_FILE|"
        r"PG_TERMINATE_BACKEND|PG_CANCEL_BACKEND|"
        r"NEXTVAL|SETVAL|LO_IMPORT|LO_EXPORT)\b"
    )

    if re.search(blocked, cleaned, re.IGNORECASE):
        return False

    return True
