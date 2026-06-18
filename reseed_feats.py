"""Corrige os talentos indexados: remove os talentos de terceiros (bug do seed_rules.py
que buscava /feats sem filtrar por document__slug=wotc-srd) e insere os talentos reais do SRD."""
import os
import chromadb
from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction
from seed_rules import fetch_all, feat_text

CHROMA_HOST = os.getenv("CHROMA_HOST", "localhost")
CHROMA_PORT = int(os.getenv("CHROMA_PORT", "8000"))
COLLECTION_NAME = "dnd_rules"

chroma = chromadb.HttpClient(host=CHROMA_HOST, port=CHROMA_PORT)
ef = SentenceTransformerEmbeddingFunction(model_name="paraphrase-multilingual-MiniLM-L12-v2")
col = chroma.get_collection(name=COLLECTION_NAME, embedding_function=ef)

old = col.get(where={"type": "feat"}, include=[])
print(f"Removendo {len(old['ids'])} talentos antigos (fonte errada)...")
if old["ids"]:
    col.delete(ids=old["ids"])

print("Buscando talentos corretos do SRD (wotc-srd)...")
feats = fetch_all("feats", {"document__slug": "wotc-srd"})

documents, metadatas, ids = [], [], []
for f in feats:
    slug = f.get("slug", f["name"].lower().replace(" ", "-"))
    documents.append(feat_text(f))
    metadatas.append({"type": "feat", "name": f["name"], "source": "SRD"})
    ids.append(f"feat_{slug}")

print(f"Inserindo {len(documents)} talentos do SRD...")
col.upsert(documents=documents, metadatas=metadatas, ids=ids)
print("OK:", sorted(m["name"] for m in metadatas))
