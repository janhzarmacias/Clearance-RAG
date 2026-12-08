# syntax=docker/dockerfile:1
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    FASTEMBED_CACHE_PATH=/opt/models ORT_DISABLE_TELEMETRY=1
WORKDIR /app

# Dependencias en su propia capa: cambiar el código no las reinstala.
COPY pyproject.toml requirements.lock* ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > /tmp/requirements.txt \
    && if [ -f requirements.lock ]; then pip install -c requirements.lock -r /tmp/requirements.txt; \
       else pip install -r /tmp/requirements.txt; fi

# El modelo de embeddings queda dentro de la imagen: arranque sin red y resultados reproducibles.
COPY src/rag_acl/__init__.py src/rag_acl/embeddings.py /tmp/model/
RUN cd /tmp/model && python -c "from embeddings import get_embedder, E5_MODEL; get_embedder(E5_MODEL).embed_query('hola')" \
    && rm -rf /tmp/model

COPY README.md ./
COPY src ./src
COPY data ./data
RUN pip install --no-deps -e .

FROM base AS dev
RUN if [ -f requirements.lock ]; then pip install -c requirements.lock pytest httpx httpx2 ruff; \
    else pip install pytest httpx httpx2 ruff; fi
COPY tests ./tests
COPY eval ./eval

FROM base AS runtime
RUN useradd --system --uid 10001 rag && chmod -R a+rX /opt/models
USER rag
ENV HF_HUB_OFFLINE=1
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["uvicorn", "--factory", "rag_acl.api:create_app", "--host", "0.0.0.0", "--port", "8000"]
