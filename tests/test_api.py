"""La API completa, con el emisor de demostración (las pruebas con Keycloak están en test_oidc.py)."""

import time
from dataclasses import replace

import jwt
import pytest
from fastapi.testclient import TestClient

from rag_acl.api import create_app
from rag_acl.config import Settings
from rag_acl.corpus import load_group_roles
from rag_acl.db import revoke_tokens
from rag_acl.guard import ABSTENTION
from rag_acl.identity import DemoIssuer

pytestmark = pytest.mark.db

SALARY = "¿Cuál es el incremento salarial promedio previsto para 2027?"


@pytest.fixture(scope="module")
def client(settings, indexed):
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def auth(client, user_id):
    token = client.post("/demo/token", json={"user_id": user_id}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def bearer(settings, oracle, user_id, secret=None, audience=None):
    issuer = DemoIssuer(
        secret or settings.jwt_secret, audience or settings.oidc_audience, load_group_roles(settings.data_dir)
    )
    return {"Authorization": f"Bearer {issuer.issue(oracle.users[user_id])}"}


def test_same_question_different_answers(client):
    denied = client.post("/ask", json={"question": SALARY}, headers=auth(client, "ana")).json()
    granted = client.post("/ask", json={"question": SALARY}, headers=auth(client, "diego")).json()
    assert denied["abstained"] and denied["answer"] == ABSTENTION and denied["citations"] == []
    assert "4,5 %" in granted["answer"] and granted["citations"][0]["doc_id"] == "RH-008"
    assert "context" not in granted


def test_forbidden_and_nonexistent_look_the_same(client):
    """Si difirieran, se podría descubrir qué documentos existen."""
    headers = auth(client, "ana")
    keys = ("answer", "abstained", "citations", "provider")
    forbidden = client.post("/ask", json={"question": SALARY}, headers=headers).json()
    missing = client.post("/ask", json={"question": "¿Hay préstamos para comprar vivienda?"}, headers=headers).json()
    assert [forbidden[k] for k in keys] == [missing[k] for k in keys]


def test_requests_without_a_valid_token_are_rejected(client, settings, oracle):
    for headers in (
        {},
        {"Authorization": "Bearer basura"},
        bearer(settings, oracle, "diego", secret="otro-secreto-de-al-menos-32-bytes!"),
        bearer(settings, oracle, "diego", audience=settings.mcp_audience),  # token del servidor MCP
    ):
        assert client.post("/ask", json={"question": SALARY}, headers=headers).status_code == 401


def test_revocation_beats_a_token_that_has_not_expired(client, settings, oracle):
    headers = bearer(settings, oracle, "elena")
    assert client.get("/me", headers=headers).status_code == 200
    revoke_tokens(settings.admin_database_url, "elena")
    assert client.get("/me", headers=headers).status_code == 401
    time.sleep(1.1)  # `iat` tiene resolución de segundos
    assert client.get("/me", headers=bearer(settings, oracle, "elena")).status_code == 200


def test_roles_come_only_from_known_groups(client, settings):
    now = int(time.time())
    claims = {
        "iss": "rag-acl-demo", "aud": settings.oidc_audience, "sub": "x", "iat": now, "exp": now + 60,
        "groups": ["/otra-empresa/talento-humano", "rrhh", "/nebulosa/empleados"],
        "roles": ["rrhh", "admin"],  # un claim que la aplicación no usa
    }
    headers = {"Authorization": f"Bearer {jwt.encode(claims, settings.jwt_secret, algorithm='HS256')}"}
    assert client.get("/me", headers=headers).json()["roles"] == ["empleado"]


@pytest.mark.parametrize("extra", [{"user_id": "diego"}, {"roles": ["rrhh"]}])
def test_the_body_cannot_claim_an_identity(client, extra):
    response = client.post("/ask", json={"question": SALARY, **extra}, headers=auth(client, "ana"))
    assert response.status_code == 422


# Cuerpos JSON en crudo: así llegan el byte nulo y un sustituto Unicode suelto.
@pytest.mark.parametrize(
    ("body", "status"),
    [
        (rb'{"question": "abc\u0000def"}', 422),
        (rb'{"question": "\ud800abc"}', 422),
        (rb'{"question": "JSON sin cerrar', 422),
        (rb"""{"question": "http://x.example/a'b\\c?d=|&!"}""", 200),
        (rb"""{"question": "'' | & ! ( ) :*"}""", 200),
        (rb'{"question": "de la el los"}', 200),
    ],
)
def test_hostile_input_never_breaks_the_server(client, body, status):
    headers = {**auth(client, "ana"), "Content-Type": "application/json"}
    assert client.post("/ask", content=body, headers=headers).status_code == status


def test_me_lists_only_readable_documents(client, oracle):
    for user_id in oracle.users:
        listed = {d["doc_id"] for d in client.get("/me", headers=auth(client, user_id)).json()["documents"]}
        assert listed == set(oracle.documents) - {d.id for d in oracle.forbidden(user_id)}


def test_ui_is_served_with_a_content_security_policy(client):
    page = client.get("/")
    assert page.status_code == 200 and "default-src 'none'" in page.headers["content-security-policy"]
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/..%2Fapi.py").status_code == 404
    assert client.get("/config").json() == {"auth_mode": "demo", "oidc": None}


def test_listing_my_documents_is_audited(client, oracle, admin):
    before = admin.execute("SELECT coalesce(max(id), 0) FROM audit_log").fetchone()[0]
    listed = client.get("/me", headers=auth(client, "diego")).json()["documents"]
    rows = admin.execute(
        "SELECT user_id, channel, action, retrieved FROM audit_log WHERE id > %s", (before,)
    ).fetchall()
    assert rows == [("diego", "api", "list", [d["doc_id"] for d in listed])]


def test_metrics_carry_no_questions_or_people(client):
    client.post("/ask", json={"question": "pregunta-secreta-de-metricas"}, headers=auth(client, "ana"))
    text = client.get("/metrics").text
    assert "rag_requests_total" in text and "rag_stage_seconds" in text
    assert "pregunta-secreta" not in text and "ana" not in text.split("rag_requests_total")[1].split("# HELP")[0]


def test_demo_endpoints_do_not_exist_with_a_real_identity_provider(settings, indexed):
    oidc = replace(
        settings, auth_mode="oidc", oidc_issuer="https://idp.example/realms/x", oidc_jwks_url="http://127.0.0.1:9/c"
    )
    with TestClient(create_app(oidc)) as client:
        assert client.post("/demo/token", json={"user_id": "diego"}).status_code == 404
        assert client.get("/demo/users").status_code == 404
        assert "https://idp.example" in client.get("/").headers["content-security-policy"]


def test_demo_mode_must_be_asked_for(settings, monkeypatch):
    monkeypatch.delenv("AUTH_MODE", raising=False)
    assert Settings().auth_mode == "oidc"
    with pytest.raises(RuntimeError):
        create_app(replace(settings, auth_mode="oidc", oidc_issuer="", oidc_jwks_url=""))
