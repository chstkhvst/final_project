import sys
from pathlib import Path

# Указываем путь к папке, где лежат vector_store.py и qdrant_connect.py
CORPUS_DIR = Path(__file__).parent / "corpus_files"

if not CORPUS_DIR.exists():
    raise ImportError(f"Не найдена папка с RAG-скриптами: {CORPUS_DIR}")

sys.path.insert(0, str(CORPUS_DIR))

# Импортируем нужные функции из файлов в corpus_files
from sentence_transformers import SentenceTransformer
from qdrant_connect import make_client
from vector_store import MODEL_NAME, load_manifest
import rag_assistant

# Docker, ставим False (если без Docker — True)
EMBEDDED = False 

_client = None
_model = None
_alias = None

def _ready():
    """Поднимает клиента базы и модель эмбеддингов один раз за запуск."""
    global _client, _model, _alias
    if _client is None:
        # Путь к базе данных (для embedded режима)
        db_path = CORPUS_DIR / "qdrant_chunks"
        _client = make_client(EMBEDDED, db_path)
        _model = SentenceTransformer(MODEL_NAME)
        
        # Загружаем манифест, чтобы узнать актуальный алиас (promtech)
        manifest_path = Path(__file__).parent / "data" / "index_manifest.json"
        
        import vector_store
        vector_store.MANIFEST_PATH = manifest_path
        
        manifest = load_manifest()
        _alias = manifest.get("alias", "promtech") if manifest else "promtech"
    return _client, _model, _alias

def answer(question: str) -> dict:
    """Контракт для агента: простой вопрос -> ответ + источники."""
    client, model, alias = _ready()
    result = rag_assistant.answer(client, model, question, alias)
    return {"answer": result["answer"], "sources": result["sources"]}

if __name__ == "__main__":
    # чтобы проверить, что адаптер работает
    for q in ["В какой срок устраняются критичные неисправности насосов?",
              "Как оформить отпуск и кому подать заявление?"]:
        r = answer(q)
        print(f"Вопрос   : {q}")
        print(f"Ответ    : {r['answer'][:200]}")
        print(f"Источники: {r['sources'] or '— нет'}")
        print()