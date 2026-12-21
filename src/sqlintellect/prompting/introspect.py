"""Read the live schema with SQLAlchemy and enrich it with our semantic layer.

Uses the READ-ONLY engine: introspection and sample-value queries need nothing more,
so the prompt engine never holds admin credentials.
"""

from __future__ import annotations

import logging

from sqlalchemy import Engine, inspect, text

from sqlintellect.guardrails.policy import DEFAULT_POLICY, AccessPolicy
from sqlintellect.prompting import semantic_layer as sl
from sqlintellect.prompting.sanitize import safe_values
from sqlintellect.prompting.models import ColumnInfo, ForeignKey, SchemaInfo, TableInfo

log = logging.getLogger(__name__)

MAX_DISTINCT_FOR_SAMPLES = 20  # above this a column is not "categorical"
MAX_LOOKUP_ROWS = 50  # tables this small are treated as lookup lists of named entities


def _sample_values(engine: Engine, table: str, column: str) -> list[str]:
    """Distinct values if the column is low-cardinality, else []. Identifiers come from
    the database catalog (not from users), and are quoted by the dialect anyway."""
    q = engine.dialect.identifier_preparer.quote
    sql = f"SELECT DISTINCT {q(column)} FROM {q(table)} WHERE {q(column)} IS NOT NULL LIMIT :n"  # noqa: S608
    with engine.connect() as conn:
        vals = [str(v) for (v,) in conn.execute(text(sql), {"n": MAX_DISTINCT_FOR_SAMPLES + 1})]
    if len(vals) > MAX_DISTINCT_FOR_SAMPLES:
        return []
    return sorted(safe_values(vals, f"{table}.{column}"))


def introspect(engine: Engine, policy: AccessPolicy = DEFAULT_POLICY) -> SchemaInfo:
    """The schema AS THE MODEL MAY SEE IT: denied tables and columns are left out entirely
    (the model cannot misuse what it is never shown), and every copied value is sanitised."""
    insp = inspect(engine)
    tables: dict[str, TableInfo] = {}
    for name in sorted(insp.get_table_names()):
        if name in policy.denied_tables:
            continue
        pk = set(insp.get_pk_constraint(name)["constrained_columns"])
        cols = []
        for c in insp.get_columns(name):
            if policy.column_denied(name, c["name"]):
                continue
            samples: list[str] = []
            is_text = str(c["type"]).upper().startswith(("TEXT", "VARCHAR"))
            # Booleans are self-explanatory (true/false); only free-text columns benefit from samples.
            if is_text and (name, c["name"]) not in sl.NO_SAMPLES and c["name"] not in pk:
                samples = _sample_values(engine, name, c["name"])
            cols.append(ColumnInfo(
                name=c["name"], type=str(c["type"]), nullable=bool(c["nullable"]),
                primary_key=c["name"] in pk, sample_values=samples,
                description=sl.COLUMN_DESCRIPTIONS.get((name, c["name"]), ""),
            ))
        fks = [ForeignKey(column=fk["constrained_columns"][0], ref_table=fk["referred_table"],
                          ref_column=fk["referred_columns"][0]) for fk in insp.get_foreign_keys(name)
               if fk["referred_table"] not in policy.denied_tables]
        tables[name] = TableInfo(name=name, description=sl.TABLE_DESCRIPTIONS.get(name, ""),
                                 columns=cols, foreign_keys=fks)
        if name not in sl.TABLE_DESCRIPTIONS:
            log.warning("table has no description in the semantic layer", extra={"table": name})

    lookups: dict[str, list[str]] = {}
    for name, t in tables.items():
        if any(c.name == "name" for c in t.columns):
            q = engine.dialect.identifier_preparer.quote
            with engine.connect() as conn:
                n = conn.execute(text(f"SELECT count(*) FROM {q(name)}")).scalar()  # noqa: S608
                if n <= MAX_LOOKUP_ROWS and name not in sl.NO_LOOKUP:
                    names = [r for (r,) in conn.execute(text(f"SELECT name FROM {q(name)}"))]  # noqa: S608
                    lookups[name] = safe_values(names, f"{name}.name (lookup)")

    with engine.connect() as conn:
        start, as_of = conn.execute(text("SELECT min(opened_at)::date, max(opened_at)::date FROM incidents")).one()
    return SchemaInfo(tables=tables, data_as_of=str(as_of), data_start=str(start), lookup_values=lookups)
