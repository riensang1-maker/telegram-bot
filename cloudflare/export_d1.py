"""Write a verified SQLite snapshot as SQL for import into an empty D1 database."""

import argparse
import os
from pathlib import Path
import sqlite3


def identifier(name):
    return '"' + name.replace('"', '""') + '"'


def export(source):
    with sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True) as live:
        with sqlite3.connect(":memory:") as snapshot:
            live.backup(snapshot)
            if snapshot.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("SQLite integrity check failed")
            return build_dump(snapshot)


def build_dump(snapshot):
    schema = snapshot.execute(
        """SELECT type,name,sql FROM sqlite_schema
           WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'
           ORDER BY rowid"""
    ).fetchall()
    statements = [sql for kind, _, sql in schema if kind == "table"]
    # Preserve implicit rowids, including public order numbers and gaps.
    for kind, name, _ in schema:
        if kind != "table":
            continue
        table = identifier(name)
        columns = snapshot.execute(f"PRAGMA table_info({table})").fetchall()
        has_integer_pk = sum(bool(column[5]) for column in columns) == 1 and any(
            column[5] and column[2].upper() == "INTEGER" for column in columns
        )
        names = [identifier(column[1]) for column in columns]
        if not has_integer_pk:
            names.insert(0, "rowid")
        fields = ",".join(names)
        quoted = ",".join(f"quote({name})" for name in names)
        for values in snapshot.execute(f"SELECT {quoted} FROM {table} ORDER BY rowid"):
            statements.append(f"INSERT INTO {table} ({fields}) VALUES ({','.join(values)})")
    if snapshot.execute("SELECT 1 FROM sqlite_schema WHERE name='sqlite_sequence'").fetchone():
        statements.append("DELETE FROM sqlite_sequence")
        for name, seq in snapshot.execute("SELECT quote(name),seq FROM sqlite_sequence"):
            statements.append(f"INSERT INTO sqlite_sequence(name,seq) VALUES ({name},{int(seq)})")
    statements.extend(sql for kind, _, sql in schema if kind != "table")
    dump = ";\n".join(statements) + ";\n"
    with sqlite3.connect(":memory:") as restored:
        restored.executescript(dump)
        for kind, name, _ in schema:
            if kind != "table":
                continue
            table = identifier(name)
            query = f"SELECT rowid,* FROM {table} ORDER BY rowid"
            if not all_rows_equal(snapshot.execute(query), restored.execute(query)):
                raise ValueError(f"Import verification failed for {name}")
    return dump


def all_rows_equal(first, second):
    from itertools import zip_longest
    return all(left == right for left, right in zip_longest(map(tuple, first), map(tuple, second)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    dump = export(args.source)
    fd = os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        output.write(dump)
    print("Snapshot extracted and SQLite import verified")


if __name__ == "__main__":
    main()
