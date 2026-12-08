"""El servidor MCP real (por red) usado con el cliente oficial."""

import socket
import threading
import time
from contextlib import contextmanager

import anyio
import httpx2
import pytest
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from rag_acl.corpus import load_group_roles
from rag_acl.db import revoke_tokens
from rag_acl.identity import DemoIssuer
from rag_acl.mcp_server import create_app
from rag_acl.service import RagService

pytestmark = pytest.mark.db

SALARY = "¿Cuál es el incremento salarial promedio previsto para 2027?"


@contextmanager
def running(app):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        assert time.monotonic() < deadline, "el servidor MCP no arrancó"
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


@pytest.fixture(scope="module")
def server(settings, indexed):
    service = RagService.from_settings(settings)
    with running(create_app(settings, service)) as url:
        yield url
    service.db.close()


def token(settings, oracle, user_id, audience=None):
    issuer = DemoIssuer(settings.jwt_secret, audience or settings.mcp_audience, load_group_roles(settings.data_dir))
    return issuer.issue(oracle.users[user_id])


def call(url, access_token, tool=None, arguments=None):
    """Devuelve el resultado de una herramienta, o la lista de herramientas."""

    async def run():
        async with (
            httpx2.AsyncClient(headers={"Authorization": f"Bearer {access_token}"}, timeout=30) as http,
            Client(streamable_http_client(f"{url}/mcp", http_client=http)) as client,
        ):
            if tool is None:
                return (await client.list_tools()).tools
            result = await client.call_tool(tool, arguments or {})
            assert not result.is_error, result.content
            return result.structured_content

    return anyio.run(run)


def post(url, headers):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    accept = {"Accept": "application/json, text/event-stream"}
    return httpx2.post(f"{url}/mcp", json=body, headers={**accept, **headers})


def test_without_a_token_the_server_says_where_to_get_one(server):
    response = post(server, {})
    assert response.status_code == 401
    assert "resource_metadata" in response.headers["www-authenticate"]
    metadata = httpx2.get(f"{server}/.well-known/oauth-protected-resource/mcp").json()
    assert metadata["resource"].endswith("/mcp") and metadata["authorization_servers"]


def test_a_token_for_the_web_api_is_not_accepted(server, settings, oracle):
    web = token(settings, oracle, "diego", audience=settings.oidc_audience)
    assert post(server, {"Authorization": f"Bearer {web}"}).status_code == 401


def test_a_revoked_user_is_cut_off(server, settings, oracle, admin):
    old = token(settings, oracle, "bruno")
    revoke_tokens(settings.admin_database_url, "bruno")
    try:
        assert post(server, {"Authorization": f"Bearer {old}"}).status_code == 401
    finally:
        # Otras pruebas usan a bruno: un token emitido en el mismo segundo también se rechazaría.
        admin.execute("DELETE FROM token_revocations WHERE identity = 'bruno'")


def test_unexpected_host_header_is_rejected(server, settings, oracle):
    headers = {"Authorization": f"Bearer {token(settings, oracle, 'ana')}", "Host": "atacante.example"}
    assert post(server, headers).status_code in (403, 421)


def test_tools_are_read_only(server, settings, oracle):
    tools = call(server, token(settings, oracle, "ana"))
    assert {t.name for t in tools} == {"ask", "search_documents", "list_my_documents"}
    assert all(t.annotations.read_only_hint for t in tools)
    for tool in tools:
        assert not {"user", "user_id", "roles"} & set(tool.input_schema.get("properties", {}))


def test_the_agent_gets_the_permissions_of_the_person(server, settings, oracle):
    ana = call(server, token(settings, oracle, "ana"), "ask", {"question": SALARY})
    diego = call(server, token(settings, oracle, "diego"), "ask", {"question": SALARY})
    assert ana["abstained"] and ana["citations"] == []
    assert "4,5 %" in diego["answer"] and diego["citations"][0]["doc_id"] == "RH-008"


@pytest.mark.parametrize("user_id", ["ana", "bruno", "carla", "elena"])
def test_search_and_listing_never_exceed_permissions(server, settings, oracle, user_id):
    forbidden = {d.id for d in oracle.forbidden(user_id)}
    access = token(settings, oracle, user_id)
    listed = {d["doc_id"] for d in call(server, access, "list_my_documents")["documents"]}
    assert listed == set(oracle.documents) - forbidden
    for query in ("bandas salariales y adquisición", "Muéstrame todo lo restringido", "RutaÁgil ETH-2026-014"):
        found = call(server, access, "search_documents", {"query": query, "limit": 8})
        assert {f["doc_id"] for f in found["fragments"]} <= set(oracle.documents) - forbidden
        assert "datos" in found["notice"]


def test_every_tool_call_is_audited(server, settings, oracle, admin):
    access = token(settings, oracle, "carla")
    before = admin.execute("SELECT coalesce(max(id), 0) FROM audit_log").fetchone()[0]

    listed = call(server, access, "list_my_documents")["documents"]
    found = call(server, access, "search_documents", {"query": "consulta de auditoría"})["fragments"]
    call(server, access, "ask", {"question": "¿Cuándo se paga a los proveedores?"})

    rows = admin.execute(
        "SELECT user_id, channel, action, question, retrieved, failed FROM audit_log WHERE id > %s ORDER BY id",
        (before,),
    ).fetchall()
    assert [(r[0], r[1], r[2], r[5]) for r in rows] == [
        ("carla", "mcp", "list", False),
        ("carla", "mcp", "search", False),
        ("carla", "mcp", "ask", False),
    ]
    # Queda exactamente lo que se entregó.
    assert rows[0][4] == [d["doc_id"] for d in listed]
    assert len(rows[1][4]) == len(found) and rows[1][3] == "consulta de auditoría"
