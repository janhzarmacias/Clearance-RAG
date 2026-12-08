"""API HTTP. La identidad sale del token; el cuerpo de la petición no puede declarar usuario ni roles."""

import logging
import unicodedata
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import __version__
from .config import Settings
from .corpus import load_group_roles, load_users
from .identity import DemoIssuer, build_verifier
from .models import Principal
from .providers import ProviderError
from .service import RagService
from .telemetry import REGISTRY, setup_tracing

log = logging.getLogger(__name__)
STATIC = Path(__file__).with_name("static")
_bearer = HTTPBearer(auto_error=False)


def check_text(value: str) -> str:
    # PostgreSQL no admite el byte nulo y un sustituto suelto no se puede codificar en UTF-8.
    if any(unicodedata.category(c) in ("Cc", "Cs") and not c.isspace() for c in value):
        raise ValueError("el texto contiene caracteres no válidos")
    return value


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=3, max_length=500)

    _text_only = field_validator("question")(check_text)


class TokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: str = Field(min_length=1, max_length=64)


def create_app(settings: Settings | None = None, service: RagService | None = None) -> FastAPI:
    settings = settings or Settings()
    verifier = build_verifier(settings, settings.oidc_audience, load_group_roles(settings.data_dir))
    setup_tracing(settings, "rag-api")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.service = service or RagService.from_settings(settings)
        yield
        app.state.service.db.close()

    app = FastAPI(title="RAG con control de acceso por documento", version=__version__, lifespan=lifespan)

    def current_principal(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    ) -> Principal:
        principal = verifier.verify(credentials.credentials) if credentials else None
        # Se consulta en cada petición: una revocación surte efecto aunque el token siga vigente.
        if not principal or request.app.state.service.db.is_revoked(principal):
            raise HTTPException(401, "token ausente o no válido", headers={"WWW-Authenticate": "Bearer"})
        return principal

    CurrentPrincipal = Annotated[Principal, Depends(current_principal)]

    @app.exception_handler(RequestValidationError)
    def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Sin devolver la entrada recibida: no aporta nada y puede no ser codificable.
        detail = [{"loc": [str(part) for part in e["loc"]], "msg": e["msg"]} for e in exc.errors()]
        return JSONResponse({"detail": detail}, status_code=422)

    connect_sources = "'self'"
    if settings.auth_mode == "oidc":
        issuer = urlsplit(settings.oidc_issuer)
        connect_sources += f" {issuer.scheme}://{issuer.netloc}"

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"  # respuestas distintas por usuario: no se cachean
        if request.url.path == "/":
            response.headers["Content-Security-Policy"] = (
                f"default-src 'none'; script-src 'self'; style-src 'self'; connect-src {connect_sources};"
                " img-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
            )
        return response

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "provider": app.state.service.provider.name, "auth_mode": settings.auth_mode}

    @app.get("/config")
    def config() -> dict:
        """Lo que necesita la interfaz para iniciar sesión. No contiene secretos."""
        oidc = {"issuer": settings.oidc_issuer, "client_id": settings.oidc_web_client_id}
        return {"auth_mode": settings.auth_mode, "oidc": oidc if settings.auth_mode == "oidc" else None}

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        # Solo contadores agregados. En producción, exponerlo únicamente a la red de monitorización.
        return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)

    @app.get("/me")
    def me(principal: CurrentPrincipal) -> dict:
        documents = app.state.service.list_documents(principal, "api")
        return {
            "username": principal.username or principal.subject,
            "name": principal.name,
            "roles": list(principal.roles),
            "documents": documents,
        }

    @app.post("/ask")
    def ask(body: AskRequest, principal: CurrentPrincipal) -> dict:
        try:
            answer = app.state.service.ask(principal, body.question)
        except ProviderError as exc:
            log.error("proveedor no disponible: %s", exc)
            raise HTTPException(502, "el proveedor del modelo no está disponible") from exc
        payload = asdict(answer)
        payload.pop("context")
        return payload

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/static/{name}", include_in_schema=False)
    def static(name: str) -> FileResponse:
        if name not in ("app.js", "style.css"):
            raise HTTPException(404)
        return FileResponse(STATIC / name)

    if isinstance(verifier, DemoIssuer):
        log.warning("MODO DEMO: cualquiera que alcance este puerto puede actuar como cualquier usuario")
        directory = {u.id: u for u in load_users(settings.data_dir)}

        @app.get("/demo/users")
        def demo_users() -> list[dict]:
            return [asdict(u) for u in directory.values()]

        @app.post("/demo/token")
        def demo_token(body: TokenRequest) -> dict:
            if body.user_id not in directory:
                raise HTTPException(404, "usuario desconocido")
            return {"access_token": verifier.issue(directory[body.user_id]), "token_type": "bearer"}

    return app
