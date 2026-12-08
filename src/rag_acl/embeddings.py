"""Embeddings locales (ONNX, CPU): sin costo, sin claves y sin enviar documentos fuera."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Protocol

E5_MODEL = "intfloat/multilingual-e5-small"
EMBEDDING_DIM = 384


class Embedder(Protocol):
    def embed_query(self, text: str) -> list[float]: ...
    def embed_passages(self, texts: list[str]) -> list[list[float]]: ...


class FastEmbedder:
    def __init__(self, model_name: str = E5_MODEL) -> None:
        # ONNX Runtime trae telemetría hacia Microsoft activada por defecto. Debe apagarse ANTES de importarlo.
        os.environ["ORT_DISABLE_TELEMETRY"] = "1"

        import onnxruntime
        from fastembed import TextEmbedding
        from fastembed.common.model_description import ModelSource, PoolingType

        onnxruntime.disable_telemetry_events()

        if model_name == E5_MODEL and not any(m["model"] == E5_MODEL for m in TextEmbedding.list_supported_models()):
            TextEmbedding.add_custom_model(
                model=E5_MODEL,
                pooling=PoolingType.MEAN,
                normalization=True,
                sources=ModelSource(hf=E5_MODEL),
                dim=EMBEDDING_DIM,
                model_file="onnx/model.onnx",
            )
        # Hilos de inferencia por llamada. 0 = todos los núcleos; con muchas peticiones simultáneas conviene
        # acotarlo para que no se disputen la CPU (medido en docs/adr/0009).
        threads = int(os.environ.get("EMBEDDING_THREADS") or 0)
        self._model = TextEmbedding(model_name=model_name, threads=threads or None)
        # Los modelos E5 se entrenaron con estos prefijos; sin ellos la recuperación empeora.
        self._query_prefix, self._passage_prefix = ("query: ", "passage: ") if "e5" in model_name else ("", "")

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.embed([self._query_prefix + text]))).tolist()

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.embed([self._passage_prefix + t for t in texts])]


@lru_cache(maxsize=2)
def get_embedder(model_name: str) -> Embedder:
    return FastEmbedder(model_name)
