"""Indexa livros de D&D 5e em PT-BR no Chroma a partir de PDFs da Biblioteca Élfica.

Roda no HOST (fora do Docker). Requer:
    pip install pdfplumber

O Chroma deve estar rodando em localhost:8000:
    docker compose up -d chroma

Uso:
    python seed_pdfs.py              # indexa todos os livros configurados
    python seed_pdfs.py --list       # lista quais PDFs seriam processados
"""

import os
import re
import sys
import time

# Garante UTF-8 no Windows independente do terminal
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import chromadb
from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction

try:
    import pdfplumber
except ImportError:
    print("❌  pdfplumber não instalado. Rode:  pip install pdfplumber")
    sys.exit(1)

# ──────────────────────────────────────────────
# Configuração
# ──────────────────────────────────────────────
CHROMA_HOST = os.getenv("CHROMA_HOST", "localhost")
CHROMA_PORT = int(os.getenv("CHROMA_PORT", "8000"))
COLLECTION_NAME = "dnd_rules"
EMBED_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"

PDF_LIBRARY = r"G:\Meu Drive\RPG - BibliotecaElfica\D&D 5E"

CHUNK_SIZE = 900   # chars máximos por chunk
MIN_CHUNK  = 80    # chunks menores que isso são descartados
BATCH_SIZE = 200   # documentos por chamada ao Chroma

# ──────────────────────────────────────────────
# Quais PDFs indexar — em ordem de prioridade
# (substring_no_nome_do_arquivo, source_label, doc_type)
# ──────────────────────────────────────────────
PDF_TARGETS = [
    # Livros centrais PT-BR
    (
        "Livro do Jogador (Impressão Ecônomica",
        "PHB-PT",
        "pdf_rule",
    ),
    (
        "Guia do Mestre - Biblioteca",
        "DMG-PT",
        "pdf_rule",
    ),
    (
        "old - D&D 5E - Manual dos Monstros - Biblioteca",
        "MM-PT",
        "pdf_monster",
    ),
    # Regras Básicas (free/oficial)
    (
        "Regras Básicas (v. 0.2.3)",
        "BasicRules-PT",
        "pdf_rule",
    ),
    (
        "Regras Básicas dos Jogadores",
        "BasicRules-Players",
        "pdf_rule",
    ),
    (
        "Regras Básicas dos Mestres",
        "BasicRules-DM",
        "pdf_rule",
    ),
    # Compêndios compactos
    (
        "Compêndio de Classes - Biblioteca",
        "Compendio-Classes",
        "pdf_rule",
    ),
    (
        "Compêndio de Raças - Biblioteca",
        "Compendio-Racas",
        "pdf_rule",
    ),
    (
        "Lista de Magias - Biblioteca",
        "Lista-Magias",
        "pdf_spell",
    ),
    (
        "Antecedentes - Biblioteca",
        "Antecedentes-PT",
        "pdf_rule",
    ),
    # Expansões
    (
        "Guia de Xanathar Para Todas As Coisas (Fundo Colorido)",
        "XGtE-PT",
        "pdf_rule",
    ),
    (
        "Guia do Volo para Monstros (v. Compacto)",
        "VGtM-PT",
        "pdf_monster",
    ),
]


# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────

def find_pdf(library: str, substring: str) -> str | None:
    """Retorna caminho completo do primeiro PDF cujo nome contém substring."""
    try:
        entries = os.listdir(library)
    except FileNotFoundError:
        return None
    for fname in entries:
        if substring in fname and fname.lower().endswith(".pdf"):
            return os.path.join(library, fname)
    return None


def clean_text(text: str) -> str:
    """Remove artefatos comuns de extração de PDF."""
    # Linhas com só dígitos (números de página)
    text = re.sub(r'^\s*\d{1,4}\s*$', '', text, flags=re.MULTILINE)
    # Múltiplas linhas em branco → duas
    text = re.sub(r'\n{3,}', '\n\n', text)
    # Espaços/tabs excessivos numa linha
    text = re.sub(r'[ \t]{3,}', ' ', text)
    return text.strip()


def chunk_text(text: str) -> list[str]:
    """Divide texto em chunks de até CHUNK_SIZE chars, quebrando em parágrafos."""
    paragraphs = [p.strip() for p in re.split(r'\n\n+', text) if p.strip()]
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        if len(para) > CHUNK_SIZE:
            # Parágrafo longo: flush atual e divide por frases
            if len(current) >= MIN_CHUNK:
                chunks.append(current.strip())
            current = ""
            buf = ""
            for sent in re.split(r'(?<=[.!?])\s+', para):
                if len(buf) + len(sent) > CHUNK_SIZE and buf:
                    if len(buf) >= MIN_CHUNK:
                        chunks.append(buf.strip())
                    buf = sent + " "
                else:
                    buf += sent + " "
            if len(buf) >= MIN_CHUNK:
                chunks.append(buf.strip())
        elif len(current) + len(para) > CHUNK_SIZE:
            if len(current) >= MIN_CHUNK:
                chunks.append(current.strip())
            current = para + "\n\n"
        else:
            current += para + "\n\n"

    if len(current) >= MIN_CHUNK:
        chunks.append(current.strip())

    return chunks


def chunk_name(chunk: str, source: str, page: int) -> str:
    """Nome legível para o chunk: usa primeira linha se parecer título."""
    first = chunk.split('\n')[0].strip()
    if 5 < len(first) < 70 and first and first[-1] not in '.,:;':
        return f"{source}: {first}"
    return f"{source} p.{page}"


def process_pdf(pdf_path: str, source: str, doc_type: str) -> list[tuple[str, dict, str]]:
    """Extrai e chunka texto de um PDF. Retorna lista de (texto, metadata, id)."""
    results: list[tuple[str, dict, str]] = []
    source_slug = re.sub(r'[^a-z0-9]', '_', source.lower())

    with pdfplumber.open(pdf_path) as pdf:
        n = len(pdf.pages)
        print(f"  {n} páginas", flush=True)

        for page_num, page in enumerate(pdf.pages, start=1):
            if page_num % 100 == 0:
                print(f"  ... p.{page_num}/{n}", flush=True)

            try:
                raw = page.extract_text()
            except Exception:
                continue
            if not raw:
                continue

            text = clean_text(raw)
            if len(text) < MIN_CHUNK:
                continue

            for ci, chunk in enumerate(chunk_text(text)):
                doc_id = f"pdf_{source_slug}_p{page_num:04d}_c{ci}"
                meta: dict = {
                    "type":   doc_type,
                    "name":   chunk_name(chunk, source, page_num),
                    "source": source,
                    "page":   page_num,
                }
                results.append((chunk, meta, doc_id))

    return results


def upsert_batch(col, docs: list[str], metas: list[dict], ids: list[str]) -> None:
    total = len(docs)
    for i in range(0, total, BATCH_SIZE):
        col.upsert(
            documents=docs[i : i + BATCH_SIZE],
            metadatas=metas[i : i + BATCH_SIZE],
            ids=ids[i : i + BATCH_SIZE],
        )
        print(f"  ↳ {min(i + BATCH_SIZE, total)}/{total} indexados", flush=True)


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────

def main() -> None:
    list_only = "--list" in sys.argv

    if list_only:
        print("PDFs que seriam processados:\n")
        for substring, source, doc_type in PDF_TARGETS:
            path = find_pdf(PDF_LIBRARY, substring)
            status = "✓" if path else "✗  NÃO ENCONTRADO"
            name = os.path.basename(path) if path else substring
            size = f"  ({os.path.getsize(path) // 1_000_000} MB)" if path else ""
            print(f"  [{status}] {source} — {name}{size}")
        return

    print("=== Indexando livros D&D 5e (PT-BR) no Chroma ===\n")
    print(f"Conectando ao Chroma em {CHROMA_HOST}:{CHROMA_PORT}...")
    chroma = chromadb.HttpClient(host=CHROMA_HOST, port=CHROMA_PORT)
    try:
        chroma.heartbeat()
        print("✓ Conectado\n")
    except Exception as e:
        print(f"✗ Chroma indisponível: {e}")
        print("Certifique-se que o Chroma está rodando:  docker compose up -d chroma")
        sys.exit(1)

    ef = SentenceTransformerEmbeddingFunction(model_name=EMBED_MODEL)
    col = chroma.get_or_create_collection(
        name=COLLECTION_NAME,
        embedding_function=ef,
        metadata={"hnsw:space": "cosine"},
    )

    print(f"Coleção atual: {col.count()} documentos\n")

    total_added = 0
    skipped = 0

    for substring, source, doc_type in PDF_TARGETS:
        path = find_pdf(PDF_LIBRARY, substring)
        if not path:
            print(f"⚠  [{source}] Não encontrado: {repr(substring):.60} — pulando\n")
            skipped += 1
            continue

        size_mb = os.path.getsize(path) // 1_000_000
        print(f"📖 {source}  ({size_mb} MB)  {os.path.basename(path)}")
        t0 = time.time()

        try:
            items = process_pdf(path, source, doc_type)
        except Exception as e:
            print(f"  ✗ Erro ao processar: {e}\n")
            continue

        if not items:
            print("  ⚠  Nenhum texto extraído (PDF pode ser escaneado/imagem)\n")
            continue

        docs  = [i[0] for i in items]
        metas = [i[1] for i in items]
        ids_  = [i[2] for i in items]

        upsert_batch(col, docs, metas, ids_)
        elapsed = time.time() - t0
        print(f"  ✓ {len(items)} chunks — {elapsed:.0f}s\n")
        total_added += len(items)

    print("─" * 60)
    print(f"Concluído!")
    print(f"  Chunks adicionados/atualizados: {total_added}")
    print(f"  PDFs pulados (não encontrados): {skipped}")
    print(f"  Total na coleção agora:         {col.count()} documentos")


if __name__ == "__main__":
    main()
