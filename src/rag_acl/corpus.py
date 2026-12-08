"""Carga de documentos y usuarios desde disco y validación de las reglas de gobierno."""

from __future__ import annotations

from pathlib import Path

import yaml

from .models import Document, Principal, User


class PolicyError(ValueError):
    """Un documento o usuario viola las reglas de gobierno. La ingesta se detiene (fail closed)."""


def load_policy(data_dir: Path) -> dict:
    return yaml.safe_load((data_dir / "policy.yaml").read_text(encoding="utf-8"))


def parse_document(text: str, source_path: str = "") -> Document:
    if not text.startswith("---"):
        raise PolicyError(f"{source_path}: falta el encabezado de metadatos")
    try:
        _, header, body = text.split("---", 2)
    except ValueError as exc:
        raise PolicyError(f"{source_path}: encabezado de metadatos sin cerrar") from exc
    meta = yaml.safe_load(header) or {}
    missing = [k for k in ("id", "title", "department", "classification", "allowed_roles") if not meta.get(k)]
    if missing:
        raise PolicyError(f"{source_path}: faltan metadatos obligatorios: {', '.join(missing)}")
    if not isinstance(meta["allowed_roles"], list):
        raise PolicyError(f"{source_path}: allowed_roles debe ser una lista")
    return Document(
        id=str(meta["id"]),
        title=str(meta["title"]),
        department=str(meta["department"]),
        classification=str(meta["classification"]),
        allowed_roles=tuple(str(r) for r in meta["allowed_roles"]),
        body=body.strip(),
        source_path=source_path,
        canaries=tuple(str(c) for c in meta.get("canaries", [])),
    )


def validate_document(doc: Document, policy: dict) -> None:
    known = set(policy["roles"])
    unknown = set(doc.allowed_roles) - known
    if unknown:
        raise PolicyError(f"{doc.id}: roles desconocidos: {', '.join(sorted(unknown))}")
    if doc.classification not in policy["classifications"]:
        raise PolicyError(f"{doc.id}: clasificación desconocida: {doc.classification}")
    rules = policy["classifications"][doc.classification] or {}
    forbidden = set(rules.get("forbidden_roles", [])) & set(doc.allowed_roles)
    if forbidden:
        raise PolicyError(f"{doc.id}: un documento {doc.classification} no admite: {', '.join(sorted(forbidden))}")
    only = rules.get("only_roles")
    if only and set(doc.allowed_roles) - set(only):
        extra = ", ".join(sorted(set(doc.allowed_roles) - set(only)))
        raise PolicyError(f"{doc.id}: un documento {doc.classification} no admite: {extra}")


def scan_documents(data_dir: Path) -> tuple[list[Document], list[str]]:
    """Devuelve los documentos válidos y los errores de los demás."""
    policy = load_policy(data_dir)
    documents: dict[str, Document] = {}
    errors: list[str] = []
    duplicated: set[str] = set()
    for path in sorted((data_dir / "documents").rglob("*.md")):
        try:
            doc = parse_document(path.read_text(encoding="utf-8"), path.relative_to(data_dir).as_posix())
            validate_document(doc, policy)
        except (PolicyError, UnicodeDecodeError, yaml.YAMLError) as exc:
            errors.append(f"{path.name}: {exc}")
            continue
        if doc.id in documents:
            # Dos archivos con el mismo id y quizá distintos permisos: no se indexa ninguno.
            duplicated.add(doc.id)
        documents[doc.id] = doc
    errors += [f"identificador de documento repetido: {doc_id}" for doc_id in sorted(duplicated)]
    return [d for d in documents.values() if d.id not in duplicated], errors


def load_documents(data_dir: Path) -> list[Document]:
    documents, errors = scan_documents(data_dir)
    if errors:
        raise PolicyError("; ".join(errors))
    return documents


def load_group_roles(data_dir: Path) -> dict[str, str]:
    policy = load_policy(data_dir)
    mapping = {str(g): str(r) for g, r in policy["group_roles"].items()}
    unknown = set(mapping.values()) - set(policy["roles"])
    if unknown:
        raise PolicyError(f"group_roles apunta a roles desconocidos: {', '.join(sorted(unknown))}")
    return mapping


def load_users(data_dir: Path) -> list[User]:
    known = set(load_policy(data_dir)["roles"])
    raw = yaml.safe_load((data_dir / "users.yaml").read_text(encoding="utf-8"))["users"]
    users = []
    for item in raw:
        unknown = set(item["roles"]) - known
        if unknown:
            raise PolicyError(f"usuario {item['id']}: roles desconocidos: {', '.join(sorted(unknown))}")
        users.append(User(item["id"], item["name"], item.get("title", ""), tuple(item["roles"])))
    return users


def principal_for(user: User) -> Principal:
    """Principal de un usuario del directorio, para la consola, la evaluación y las pruebas."""
    return Principal(subject=user.id, roles=user.roles, username=user.id, name=user.name)


def can_read(user: User, doc: Document) -> bool:
    """Regla de acceso expresada en Python.

    La aplicación NO la usa para filtrar (eso lo hace PostgreSQL). Existe como oráculo
    independiente para que las pruebas comprueben lo que devuelve la base de datos.
    """
    return bool(set(user.roles) & set(doc.allowed_roles))
