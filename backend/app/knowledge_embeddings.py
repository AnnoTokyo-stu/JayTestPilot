"""Offline embedding model shared by indexing and retrieval."""

from functools import lru_cache
from math import isfinite
from pathlib import Path
from threading import Lock

from sqlalchemy.types import UserDefinedType

from app.core.config import get_settings

MODEL_NAME = "BAAI/bge-small-zh-v1.5"
DIMENSIONS = 512
_load_lock = Lock()


class EmbeddingUnavailable(RuntimeError):
    pass


class KnowledgeVector(UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **_kwargs):
        return f"vector({DIMENSIONS})"


@lru_cache(maxsize=1)
def _model(path: str):
    if not path:
        raise EmbeddingUnavailable("轻量部署未启用本地向量检索")
    from fastembed import TextEmbedding

    if not (Path(path) / "model_optimized.onnx").is_file():
        raise EmbeddingUnavailable("本地向量模型文件缺失")
    return TextEmbedding(
        model_name=MODEL_NAME, specific_model_path=path, local_files_only=True, threads=2
    )


def vectors(texts: list[str], *, query: bool = False) -> list[str]:
    try:
        with _load_lock:
            model = _model(get_settings().knowledge_model_dir)
        embed = model.query_embed if query else model.passage_embed
        result = []
        for vector in embed(texts, batch_size=16):
            if len(vector) != DIMENSIONS or not all(isfinite(value) for value in vector):
                raise EmbeddingUnavailable("本地模型返回了无效向量")
            result.append("[" + ",".join(f"{value:.8g}" for value in vector) + "]")
        if len(result) != len(texts):
            raise EmbeddingUnavailable("本地模型返回的向量数量与片段不符")
        return result
    except EmbeddingUnavailable:
        raise
    except Exception as exc:
        raise EmbeddingUnavailable("本地向量模型初始化或推理失败") from exc
