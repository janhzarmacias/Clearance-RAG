"""Acceso a PostgreSQL: creación del esquema y sesiones ligadas a un principal."""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote, urlsplit

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .models import Principal

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
_ROLE_NAME = re.compile(r"[a-z0-9_]+")


class UnsafeDatabaseRole(RuntimeError):
    """La API está conectada con un rol que podría saltarse Row-Level Security."""


def vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{v:.8f}" for v in vector) + "]"


def init_database(admin_url: str, app_url: str) -> None:
    """Crea el rol de la aplicación y aplica el esquema."""
    parts = urlsplit(app_url)
    role, password = unquote(parts.username or ""), unquote(parts.password or "")
    if role != "rag_app":
        raise ValueError("APP_DATABASE_URL debe usar el rol rag_app (las políticas RLS se definen para él)")
    with psycopg.connect(admin_url, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
        verb = sql.SQL("ALTER") if exists else sql.SQL("CREATE")
        conn.execute(
            sql.SQL("{} ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}").format(
                verb, sql.Identifier(role), sql.Literal(password)
            )
        )
        with conn.transaction():
            conn.execute(SCHEMA_PATH.read_text(encoding="utf-8"))


def assert_role_is_restricted(conn: psycopg.Connection) -> None:
    """Fail closed: es preferible no arrancar a arrancar sin aislamiento."""
    row = conn.execute(
        """
        SELECT r.rolsuper OR r.rolbypassrls AS bypass,
               EXISTS (SELECT 1 FROM pg_tables t
                       WHERE t.tablename IN ('documents', 'chunks')
                         AND pg_has_role(current_user, t.tableowner, 'MEMBER')) AS owns,
               (SELECT bool_and(c.relrowsecurity) FROM pg_class c
                 WHERE c.oid IN ('documents'::regclass, 'chunks'::regclass)) AS rls
        FROM pg_roles r WHERE r.rolname = current_user
        """
    ).fetchone()
    bypass, owns, rls = row if isinstance(row, tuple) else (row["bypass"], row["owns"], row["rls"])
    if bypass or owns or not rls:
        raise UnsafeDatabaseRole(
            f"rol de base de datos inseguro (superusuario/bypass={bypass}, dueño={owns}, rls_activo={rls})"
        )


class Database:
    """Pool de conexiones del rol restringido."""

    def __init__(self, app_url: str, pool_size: int = 8) -> None:
        with psycopg.connect(app_url) as conn:
            assert_role_is_restricted(conn)
        self.pool = ConnectionPool(
            app_url, min_size=1, max_size=pool_size, kwargs={"row_factory": dict_row}, open=True
        )

    def close(self) -> None:
        self.pool.close()

    @contextmanager
    def session(self, principal: Principal) -> Iterator[psycopg.Connection]:
        """Transacción en la que PostgreSQL solo muestra lo que permiten los roles del principal.

        `set_config(..., true)` es local a la transacción: la identidad no sobrevive
        cuando la conexión vuelve al pool.
        """
        # Un nombre con comas se convertiría en dos roles: solo se admiten identificadores simples.
        roles = ",".join(sorted(r for r in set(principal.roles) if _ROLE_NAME.fullmatch(r)))
        with self.pool.connection() as conn, conn.transaction():
            conn.execute("SELECT set_config('rag.roles', %s, true)", (roles,))
            # Con filtros muy selectivos, HNSW puede devolver menos de k filas sin este ajuste.
            conn.execute("SET LOCAL hnsw.iterative_scan = strict_order")
            yield conn

    def index_version(self) -> int:
        with self.pool.connection() as conn:
            return conn.execute("SELECT version FROM index_version").fetchone()["version"]

    def is_revoked(self, principal: Principal) -> bool:
        identities = [i for i in (principal.subject, principal.username) if i]
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT 1 FROM token_revocations WHERE identity = ANY(%s)"
                " AND %s <= floor(extract(epoch FROM revoked_before))",
                (identities, principal.issued_at),
            ).fetchone()
        return row is not None


def revoke_tokens(admin_url: str, identity: str) -> None:
    """Invalida todos los tokens ya emitidos para un usuario (por `sub` o nombre de usuario)."""
    with psycopg.connect(admin_url) as conn:
        conn.execute(
            "INSERT INTO token_revocations VALUES (%s, now())"
            " ON CONFLICT (identity) DO UPDATE SET revoked_before = now()",
            (identity,),
        )
