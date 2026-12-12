<!--
Read-only catalogue queries used by knowledge_graph.py to read the
database structure. Read by Python when the app starts; NEVER sent to
Gemini.

How it is read: each "## name" heading is followed by ONE ```sql block.
Python uses the heading as the query's name, so do not rename headings.
Text outside the ```sql block is explanation for people. The app stops
with a clear message if a query is missing. Restart the app after a change.

All queries only read PostgreSQL's catalogue (information_schema,
pg_catalog) of the "public" schema. They never read business data.
The two queries that read category values are built in Python, because
they need safely quoted table and column names.
-->
# Catalogue queries

## schema_signature

One short fingerprint (md5) of every table, column, type, comment and
constraint. It changes when the structure changes (not when rows change),
so the app knows when to rebuild the graph.

```sql
SELECT md5(string_agg(item, '|' ORDER BY item))
FROM (
    SELECT c.relname || '.' || a.attname || ':' ||
           format_type(a.atttypid, a.atttypmod) || ':' ||
           coalesce(col_description(c.oid, a.attnum), '') AS item
    FROM pg_attribute a
    JOIN pg_class c ON c.oid = a.attrelid
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm')
      AND a.attnum > 0 AND NOT a.attisdropped
    UNION ALL
    SELECT c.relname || ':' || coalesce(obj_description(c.oid, 'pg_class'), '')
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm')
    UNION ALL
    SELECT con.conname || ':' || pg_get_constraintdef(con.oid)
    FROM pg_constraint con
    JOIN pg_namespace n ON n.oid = con.connamespace
    WHERE n.nspname = 'public'
) AS everything;
```

## tables

Every table and view.

```sql
SELECT table_name, table_type
FROM information_schema.tables
WHERE table_schema = 'public'
  AND table_type IN ('BASE TABLE', 'VIEW')
ORDER BY table_name;
```

## columns

Every column with its type, in table order.

```sql
SELECT table_name, column_name, data_type, is_nullable,
       ordinal_position
FROM information_schema.columns
WHERE table_schema = 'public'
ORDER BY table_name, ordinal_position;
```

## primary_keys

```sql
SELECT tc.table_name, kcu.column_name
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu
  ON kcu.constraint_name = tc.constraint_name
 AND kcu.constraint_schema = tc.constraint_schema
WHERE tc.constraint_type = 'PRIMARY KEY'
  AND tc.table_schema = 'public';
```

## foreign_keys

One row per column pair; a multi-column key gives several rows.

```sql
SELECT src.relname, src_col.attname, tgt.relname,
       tgt_col.attname, fk.conname
FROM pg_constraint fk
JOIN pg_class src ON src.oid = fk.conrelid
JOIN pg_namespace src_ns ON src_ns.oid = src.relnamespace
JOIN pg_class tgt ON tgt.oid = fk.confrelid
JOIN pg_namespace tgt_ns ON tgt_ns.oid = tgt.relnamespace
JOIN LATERAL unnest(fk.conkey) WITH ORDINALITY
     AS src_key(attnum, ordinality) ON TRUE
JOIN LATERAL unnest(fk.confkey) WITH ORDINALITY
     AS tgt_key(attnum, ordinality)
     ON tgt_key.ordinality = src_key.ordinality
JOIN pg_attribute src_col
  ON src_col.attrelid = src.oid AND src_col.attnum = src_key.attnum
JOIN pg_attribute tgt_col
  ON tgt_col.attrelid = tgt.oid AND tgt_col.attnum = tgt_key.attnum
WHERE fk.contype = 'f'
  AND src_ns.nspname = 'public' AND tgt_ns.nspname = 'public'
ORDER BY src.relname, fk.conname, src_key.ordinality;
```

## table_comments

Business descriptions written with COMMENT ON TABLE.

```sql
SELECT c.relname, obj_description(c.oid, 'pg_class')
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND obj_description(c.oid, 'pg_class') IS NOT NULL;
```

## column_comments

Business descriptions written with COMMENT ON COLUMN.

```sql
SELECT c.relname, a.attname, col_description(c.oid, a.attnum)
FROM pg_attribute a
JOIN pg_class c ON c.oid = a.attrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND a.attnum > 0
  AND NOT a.attisdropped
  AND col_description(c.oid, a.attnum) IS NOT NULL;
```

## check_constraints

CHECK constraints; the allowed values in them become complete value lists.

```sql
SELECT cls.relname, pg_get_constraintdef(con.oid)
FROM pg_constraint con
JOIN pg_class cls ON cls.oid = con.conrelid
JOIN pg_namespace ns ON ns.oid = cls.relnamespace
WHERE con.contype = 'c' AND ns.nspname = 'public';
```
