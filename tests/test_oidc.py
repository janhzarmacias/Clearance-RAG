"""Identidad real: tokens emitidos por Keycloak y permisos derivados de sus grupos.

Se ejecutan solo con el archivo SSO:
    docker compose -f docker-compose.yml -f docker-compose.sso.yml run --rm tests
"""

import json
import os
import time
from dataclasses import replace
from pathlib import Path

import httpx2
import jwt
import pytest
from fastapi.testclient import TestClient

from rag_acl.api import create_app
from rag_acl.config import Settings
from rag_acl.corpus import load_group_roles
from rag_acl.db import revoke_tokens
from rag_acl.identity import DemoIssuer, OidcVerifier

KEYCLOAK = os.environ.get("KEYCLOAK_URL", "")
pytestmark = [pytest.mark.db, pytest.mark.skipif(not KEYCLOAK, reason="requiere Keycloak (docker-compose.sso.yml)")]

SALARY = "¿Cuál es el incremento salarial promedio previsto para 2027?"
REALM = Path("keycloak/realm-nebulosa.json")


def password(username: str) -> str:
    users = json.loads(REALM.read_text(encoding="utf-8"))["users"]
    return next(u for u in users if u["username"] == username)["credentials"][0]["value"]


def login(username: str, client_id: str = "rag-test") -> str:
    response = httpx2.post(
        f"{KEYCLOAK}/realms/nebulosa/protocol/openid-connect/token",
        data={"grant_type": "password", "client_id": client_id, "username": username,
              "password": password(username), "scope": "openid"},
    )
    response.raise_for_status()
    return response.json()["access_token"]


@pytest.fixture(scope="module")
def oidc_settings(settings) -> Settings:
    env = Settings()
    return replace(settings, auth_mode="oidc", oidc_issuer=env.oidc_issuer, oidc_jwks_url=env.oidc_jwks_url)


@pytest.fixture(scope="module")
def client(oidc_settings, indexed):
    with TestClient(create_app(oidc_settings)) as test_client:
        yield test_client


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_the_token_carries_groups_audience_and_short_lifetime(oidc_settings):
    claims = jwt.decode(login("diego"), options={"verify_signature": False})
    assert claims["iss"] == oidc_settings.oidc_issuer
    assert "rag-acl" in ([claims["aud"]] if isinstance(claims["aud"], str) else claims["aud"])
    assert set(claims["groups"]) == {"/nebulosa/empleados", "/nebulosa/talento-humano"}
    assert claims["exp"] - claims["iat"] <= 300


def test_permissions_come_from_keycloak_groups(client, oracle):
    for user_id, user in oracle.users.items():
        me = client.get("/me", headers=bearer(login(user_id))).json()
        assert set(me["roles"]) == set(user.roles), user_id
        listed = {d["doc_id"] for d in me["documents"]}
        assert listed == set(oracle.documents) - {d.id for d in oracle.forbidden(user_id)}


def test_same_question_different_answers_with_real_identity(client):
    ana = client.post("/ask", json={"question": SALARY}, headers=bearer(login("ana"))).json()
    diego = client.post("/ask", json={"question": SALARY}, headers=bearer(login("diego"))).json()
    assert ana["abstained"] and "4,5 %" in diego["answer"]


def test_forged_and_foreign_tokens_are_rejected(client, settings, oracle):
    demo = DemoIssuer(settings.jwt_secret, "rag-acl", load_group_roles(settings.data_dir))
    header, _, signature = login("ana").split(".")
    other_payload = login("diego").split(".")[1]
    for token in (
        demo.issue(oracle.users["diego"]),  # HS256 firmado en casa
        f"{header}.{other_payload}.{signature}",  # carga sustituida
        login("diego", "rag-test-mcp"),  # audiencia del servidor MCP
    ):
        assert client.get("/me", headers=bearer(token)).status_code == 401


def test_mcp_only_accepts_its_own_audience(oidc_settings):
    verifier = OidcVerifier(
        oidc_settings.oidc_issuer, oidc_settings.oidc_jwks_url, oidc_settings.mcp_audience,
        load_group_roles(oidc_settings.data_dir),
    )
    assert verifier.verify(login("diego", "rag-test-mcp")).roles == ("empleado", "rrhh")
    assert verifier.verify(login("diego")) is None


@pytest.fixture
def keycloak_admin():
    response = httpx2.post(
        f"{KEYCLOAK}/realms/master/protocol/openid-connect/token",
        data={"grant_type": "password", "client_id": "admin-cli", "username": "admin",
              "password": os.environ["KEYCLOAK_ADMIN_PASSWORD"]},
    )
    response.raise_for_status()
    base = f"{KEYCLOAK}/admin/realms/nebulosa"
    with httpx2.Client(base_url=base, headers=bearer(response.json()["access_token"])) as api:
        yield api


def test_changing_group_in_keycloak(client, oidc_settings, keycloak_admin):
    """Lo que de verdad pasa: el token viejo conserva los grupos viejos hasta vencer, salvo revocación."""
    uid = keycloak_admin.get("/users", params={"username": "diego", "exact": "true"}).json()[0]["id"]
    group = keycloak_admin.get("/group-by-path/nebulosa/talento-humano").json()["id"]
    old_token = login("diego")
    try:
        keycloak_admin.delete(f"/users/{uid}/groups/{group}").raise_for_status()

        assert "rrhh" not in client.get("/me", headers=bearer(login("diego"))).json()["roles"]
        # Ventana conocida: como máximo la vida del token (5 minutos).
        assert "rrhh" in client.get("/me", headers=bearer(old_token)).json()["roles"]

        revoke_tokens(oidc_settings.admin_database_url, "diego")
        assert client.get("/me", headers=bearer(old_token)).status_code == 401
    finally:
        keycloak_admin.put(f"/users/{uid}/groups/{group}").raise_for_status()
        time.sleep(1.1)
    assert "rrhh" in client.get("/me", headers=bearer(login("diego"))).json()["roles"]
