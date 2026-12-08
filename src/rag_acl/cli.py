"""Línea de comandos: init-db, sync, ask, revoke, mcp-token."""

from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import Settings
from .corpus import load_group_roles, load_users, principal_for


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="rag-acl", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db", help="crea el rol restringido, las tablas y las políticas RLS")
    sync = commands.add_parser("sync", help="deja el índice igual que la carpeta de documentos")
    sync.add_argument("--force", action="store_true", help="permite borrar más de la mitad del índice")
    ask = commands.add_parser("ask", help="pregunta como un usuario del directorio ficticio")
    ask.add_argument("user")
    ask.add_argument("question")
    revoke = commands.add_parser("revoke", help="invalida los tokens ya emitidos de un usuario")
    revoke.add_argument("identity", help="nombre de usuario o `sub` del token")
    mcp_token = commands.add_parser("mcp-token", help="(solo modo demo) token para probar el servidor MCP")
    mcp_token.add_argument("user")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    settings = Settings()

    def directory_user(user_id: str):
        users = {u.id: u for u in load_users(settings.data_dir)}
        if user_id not in users:
            parser.error(f"usuario desconocido: {user_id}")
        return users[user_id]

    if args.command == "init-db":
        from .db import init_database

        init_database(settings.admin_database_url, settings.app_database_url)
        print("esquema y políticas aplicados")
    elif args.command == "sync":
        from .embeddings import get_embedder
        from .ingest import sync as synchronize

        report = synchronize(
            settings.admin_database_url, settings.data_dir, get_embedder(settings.embedding_model),
            settings.embedding_model, force=args.force,
        )
        summary = {k: (len(v) if k in ("added", "updated", "unchanged") and isinstance(v, list) else v)
                   for k, v in report.items()}
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if report["rejected"]:
            sys.exit(2)  # el índice quedó coherente, pero hay documentos que alguien debe corregir
    elif args.command == "revoke":
        from .db import revoke_tokens

        revoke_tokens(settings.admin_database_url, args.identity)
        print(f"tokens de {args.identity} revocados")
    elif args.command == "mcp-token":
        from .identity import DemoIssuer

        if settings.auth_mode != "demo":
            parser.error("solo disponible con AUTH_MODE=demo; en modo oidc el token lo emite el proveedor")
        issuer = DemoIssuer(settings.jwt_secret, settings.mcp_audience, load_group_roles(settings.data_dir))
        print(issuer.issue(directory_user(args.user)))
    else:
        from .service import RagService

        principal = principal_for(directory_user(args.user))
        service = RagService.from_settings(settings)
        try:
            answer = service.ask(principal, args.question, channel="cli")
        finally:
            service.db.close()
        print(answer.answer)
        for c in answer.citations:
            print(f"  [{c.ref}] {c.doc_id} · {c.title} — {c.section} ({c.classification})")


if __name__ == "__main__":
    main()
