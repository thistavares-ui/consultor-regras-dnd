import os
import re
import time
import chromadb
from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction
from google import genai
from google.genai import types
from backend.prompts import SYSTEM_PROMPT

CHROMA_HOST = os.getenv("CHROMA_HOST", "localhost")
CHROMA_PORT = int(os.getenv("CHROMA_PORT", "8000"))
COLLECTION_NAME = "dnd_rules"
# gemini-2.5-flash caiu para 20 req/dia gratis; flash-lite tem 1000 req/dia e 15 RPM
GEMINI_MODEL = "gemini-2.5-flash-lite"
TOP_K = 5
TOP_K_RULES = 3
TOP_K_VAULT_CLASSES = 1
TOP_K_SPELL_LISTS = 1
TOP_K_ITEMS = 2  # busca separada de itens homebrew, só para complementar

# Tipos de regra — excluem homebrew_item que dominaria a busca geral
RULE_TYPES = [
    "rule", "class", "race", "background", "weapon", "armor", "condition",
    "feat", "spell", "monster", "magic_item", "spell_list",
    "vault_class", "vault_race", "vault_subclass", "vault_feat", "vault_spell",
    "vault_monster", "vault_background", "vault_equipment", "vault_magic_item",
    "vault_condition", "vault_rule", "vault_skill", "vault_ability",
    # Livros PT-BR indexados via seed_pdfs.py
    "pdf_rule", "pdf_monster", "pdf_spell",
]

# Mapeamento: keyword (lowercase) → (vault_class_name, srd_class_name | None)
# Garante recuperação determinística quando a pergunta menciona uma classe explicitamente.
KEYWORD_TO_CLASS: dict[str, tuple[str, str | None]] = {
    "mago": ("Mago", "Wizard"),
    "wizard": ("Mago", "Wizard"),
    "bárbaro": ("Bárbaro", "Barbarian"),
    "barbaro": ("Bárbaro", "Barbarian"),
    "barbarian": ("Bárbaro", "Barbarian"),
    "bardo": ("Bardo", "Bard"),
    "bard": ("Bardo", "Bard"),
    "clérigo": ("Clérigo", "Cleric"),
    "clerigo": ("Clérigo", "Cleric"),
    "cleric": ("Clérigo", "Cleric"),
    "druida": ("Druida", "Druid"),
    "druid": ("Druida", "Druid"),
    "guerreiro": ("Guerreiro", "Fighter"),
    "fighter": ("Guerreiro", "Fighter"),
    "monge": ("Monge", "Monk"),
    "monk": ("Monge", "Monk"),
    "paladino": ("Paladino", "Paladin"),
    "paladin": ("Paladino", "Paladin"),
    "patrulheiro": ("Patrulheiro", "Ranger"),
    "ranger": ("Patrulheiro", "Ranger"),
    "ladino": ("Ladino", "Rogue"),
    "rogue": ("Ladino", "Rogue"),
    "feiticeiro": ("Feiticeiro", "Sorcerer"),
    "sorcerer": ("Feiticeiro", "Sorcerer"),
    "bruxo": ("Bruxo", "Warlock"),
    "warlock": ("Bruxo", "Warlock"),
    "pistoleiro": ("Pistoleiro", None),
    "gunslinger": ("Pistoleiro", None),
}

# Mapeamento: keyword (lowercase) → nome SRD da raça em inglês
KEYWORD_TO_RACE: dict[str, str] = {
    "elfo": "Elf", "elfos": "Elf", "elf": "Elf",
    "anão": "Dwarf", "anao": "Dwarf", "anões": "Dwarf", "anoes": "Dwarf", "dwarf": "Dwarf",
    "humano": "Human", "humanos": "Human", "human": "Human",
    "halfling": "Halfling", "halflings": "Halfling",
    "draconato": "Dragonborn", "draconatos": "Dragonborn", "dragonborn": "Dragonborn",
    "gnomo": "Gnome", "gnomos": "Gnome", "gnome": "Gnome",
    "meio-elfo": "Half-Elf", "half-elf": "Half-Elf",
    "meio-orc": "Half-Orc", "half-orc": "Half-Orc",
    "tiefling": "Tiefling", "tieflings": "Tiefling",
}

# Tipos onde o nome (metadado "name") identifica uma entidade unica e citavel por nome exato
NAMED_ENTITY_TYPES = [
    "spell", "feat", "condition", "monster", "magic_item",
    "vault_spell", "vault_feat", "vault_condition", "vault_monster", "vault_magic_item",
]

# Regras estaticas agregadas (tabelas cross-classe) que a busca semantica geral nao acha
# bem porque competem contra milhares de chunks de PDF sobre o mesmo assunto em geral.
# Disparo por palavras-chave, recuperacao deterministica (igual classe/raca).
STATIC_LOOKUP_RULES: list[tuple[tuple[str, ...], str, str]] = [
    (("armadura", "proficien"), "vault_rule", "Proficiência com Armadura por Classe (Nível 1)"),
    (("armadura", "classes"), "vault_rule", "Proficiência com Armadura por Classe (Nível 1)"),
]


def _detect_static_lookups(question: str) -> list[tuple[str, str]]:
    q = question.lower()
    matched: list[tuple[str, str]] = []
    for keywords, doc_type, name in STATIC_LOOKUP_RULES:
        if all(k in q for k in keywords) and (doc_type, name) not in matched:
            matched.append((doc_type, name))
    return matched

_collection = None
_gemini_client = None
_entity_names_cache: list[tuple[str, str]] | None = None


def get_gemini_client() -> genai.Client:
    global _gemini_client
    if _gemini_client is None:
        _gemini_client = genai.Client(api_key=os.getenv("GOOGLE_API_KEY"))
    return _gemini_client


def get_collection():
    global _collection
    if _collection is None:
        chroma = chromadb.HttpClient(host=CHROMA_HOST, port=CHROMA_PORT)
        ef = SentenceTransformerEmbeddingFunction(model_name="paraphrase-multilingual-MiniLM-L12-v2")
        _collection = chroma.get_collection(name=COLLECTION_NAME, embedding_function=ef)
    return _collection


def _parse_retry_delay(err: str, default: int) -> int:
    """Extrai o retryDelay sugerido pelo Gemini na propria mensagem de erro."""
    m = re.search(r"retryDelay['\"]?:\s*['\"]?(\d+)", err) or re.search(r"retry in (\d+(?:\.\d+)?)s", err)
    if m:
        return int(float(m.group(1))) + 2
    return default


def _detect_class(question: str) -> tuple[str, str | None] | None:
    tokens = re.findall(r"[a-záéíóúâêîôûãõçàèìòùü]+", question.lower())
    for token in tokens:
        if token in KEYWORD_TO_CLASS:
            return KEYWORD_TO_CLASS[token]
    return None


def _detect_race(question: str) -> str | None:
    tokens = re.findall(r"[a-záéíóúâêîôûãõçàèìòùü\-]+", question.lower())
    for token in tokens:
        if token in KEYWORD_TO_RACE:
            return KEYWORD_TO_RACE[token]
    return None


def _fetch_race_docs(collection, srd_name: str) -> list[tuple[str, dict, str]]:
    results = []
    for race_type in ("race", "vault_race"):
        r = collection.get(
            where={"$and": [{"type": race_type}, {"name": srd_name}]},
            include=["documents", "metadatas"],
        )
        for doc, meta, rid in zip(r["documents"], r["metadatas"], r["ids"]):
            results.append((doc, meta, rid))
    return results


def _build_entity_names(collection) -> list[tuple[str, str]]:
    """Lista (nome, tipo) de todas as entidades citaveis por nome exato (spell/feat/condition/monster/magic_item)."""
    global _entity_names_cache
    if _entity_names_cache is not None:
        return _entity_names_cache
    pairs = []
    for entity_type in NAMED_ENTITY_TYPES:
        r = collection.get(where={"type": entity_type}, include=["metadatas"])
        for meta in r["metadatas"]:
            name = meta.get("name")
            if name:
                pairs.append((name, entity_type))
    pairs.sort(key=lambda p: -len(p[0]))  # nomes mais longos primeiro, evita casar substring de outro nome
    _entity_names_cache = pairs
    return pairs


def _detect_named_entities(question: str, collection) -> list[tuple[str, str]]:
    """Detecta nomes exatos de magia/talento/condicao/monstro/item magico citados na pergunta."""
    names = _build_entity_names(collection)
    q_lower = question.lower()
    matched: list[tuple[str, str]] = []
    matched_spans: list[tuple[int, int]] = []
    for name, entity_type in names:
        name_lower = name.lower()
        if len(name_lower) < 4:
            continue
        idx = q_lower.find(name_lower)
        if idx == -1:
            continue
        start, end = idx, idx + len(name_lower)
        if any(start < e and end > s for s, e in matched_spans):
            continue
        matched.append((entity_type, name))
        matched_spans.append((start, end))
        if len(matched) >= 3:
            break
    return matched


def _fetch_class_docs(collection, vault_name: str, srd_name: str | None) -> list[tuple[str, dict, str]]:
    results = []

    # Vault PT class document (exato por nome)
    r = collection.get(
        where={"$and": [{"type": {"$in": ["vault_class"]}}, {"name": vault_name}]},
        include=["documents", "metadatas"],
    )
    for doc, meta, rid in zip(r["documents"], r["metadatas"], r["ids"]):
        results.append((doc, meta, rid))

    # SRD EN class document (exato por nome)
    if srd_name:
        r2 = collection.get(
            where={"$and": [{"type": "class"}, {"name": srd_name}]},
            include=["documents", "metadatas"],
        )
        for doc, meta, rid in zip(r2["documents"], r2["metadatas"], r2["ids"]):
            results.append((doc, meta, rid))

    return results


def query_rules(question: str, history: list[dict]) -> tuple[str, list[dict]]:
    collection = get_collection()

    # Busca geral restrita a tipos de regra — exclui homebrew_item para não poluir resultados
    results = collection.query(
        query_texts=[question],
        n_results=TOP_K,
        where={"type": {"$in": RULE_TYPES}},
        include=["documents", "metadatas"],
    )
    docs = results["documents"][0]
    metas = results["metadatas"][0]
    ids = results["ids"][0]
    seen_ids = set(ids)

    # Busca complementar de regras de mecânica — prioriza regras sobre itens
    rule_results = collection.query(
        query_texts=[question],
        n_results=TOP_K_RULES,
        where={"type": {"$in": [
            "rule", "class", "race", "background", "weapon", "armor", "condition", "feat",
            "vault_rule", "vault_race", "vault_background", "vault_feat",
            "vault_skill", "vault_ability", "vault_condition", "vault_equipment",
            "pdf_rule", "pdf_spell",
        ]}},
        include=["documents", "metadatas"],
    )

    # Busca separada de itens homebrew (complementar, baixa prioridade)
    item_results = collection.query(
        query_texts=[question],
        n_results=TOP_K_ITEMS,
        where={"type": "homebrew_item"},
        include=["documents", "metadatas"],
    )
    for doc, meta, rid in zip(
        rule_results["documents"][0],
        rule_results["metadatas"][0],
        rule_results["ids"][0],
    ):
        if rid not in seen_ids:
            docs.append(doc)
            metas.append(meta)
            seen_ids.add(rid)

    # Itens homebrew no final (baixa prioridade — só aparecem se a pergunta for sobre itens)
    for doc, meta, rid in zip(
        item_results["documents"][0],
        item_results["metadatas"][0],
        item_results["ids"][0],
    ):
        if rid not in seen_ids:
            docs.append(doc)
            metas.append(meta)
            seen_ids.add(rid)

    # Extração de entidade de classe — recuperação determinística se a pergunta menciona uma classe
    class_match = _detect_class(question)
    if class_match:
        vault_name, srd_name = class_match
        class_docs = _fetch_class_docs(collection, vault_name, srd_name)
        for doc, meta, rid in class_docs:
            if rid not in seen_ids:
                docs.insert(0, doc)   # prioridade máxima: insere no início do contexto
                metas.insert(0, meta)
                seen_ids.add(rid)
    else:
        # Sem entidade detectada: usa busca semântica normal para vault_class
        vault_class_results = collection.query(
            query_texts=[question],
            n_results=TOP_K_VAULT_CLASSES,
            where={"type": {"$in": ["vault_class", "vault_subclass", "class"]}},
            include=["documents", "metadatas"],
        )
        for doc, meta, rid in zip(
            vault_class_results["documents"][0],
            vault_class_results["metadatas"][0],
            vault_class_results["ids"][0],
        ):
            if rid not in seen_ids:
                docs.append(doc)
                metas.append(meta)
                seen_ids.add(rid)

    # Extração de entidade de raça — recuperação determinística se a pergunta menciona uma raça
    race_match = _detect_race(question)
    if race_match:
        for doc, meta, rid in _fetch_race_docs(collection, race_match):
            if rid not in seen_ids:
                docs.insert(0, doc)
                metas.insert(0, meta)
                seen_ids.add(rid)

    # Entidades citadas pelo nome exato (magia/talento/condição/monstro/item mágico) —
    # a busca semantica por similaridade frequentemente nao traz o documento exato quando
    # ele é citado por nome (ex: "Fireball"), pois textos genericos competem no ranking
    for entity_type, entity_name in _detect_named_entities(question, collection):
        r = collection.get(
            where={"$and": [{"type": entity_type}, {"name": entity_name}]},
            include=["documents", "metadatas"],
        )
        for doc, meta, rid in zip(r["documents"], r["metadatas"], r["ids"]):
            if rid not in seen_ids:
                docs.insert(0, doc)
                metas.insert(0, meta)
                seen_ids.add(rid)

    # Tabelas estáticas agregadas (ex: armadura por classe) — disparo por keyword
    for doc_type, doc_name in _detect_static_lookups(question):
        r = collection.get(
            where={"$and": [{"type": doc_type}, {"name": doc_name}]},
            include=["documents", "metadatas"],
        )
        for doc, meta, rid in zip(r["documents"], r["metadatas"], r["ids"]):
            if rid not in seen_ids:
                docs.insert(0, doc)
                metas.insert(0, meta)
                seen_ids.add(rid)

    # Busca dedicada em listas de magias por classe
    spell_list_results = collection.query(
        query_texts=[question],
        n_results=TOP_K_SPELL_LISTS,
        where={"type": "spell_list"},
        include=["documents", "metadatas"],
    )
    for doc, meta, rid in zip(
        spell_list_results["documents"][0],
        spell_list_results["metadatas"][0],
        spell_list_results["ids"][0],
    ):
        if rid not in seen_ids:
            docs.append(doc)
            metas.append(meta)
            seen_ids.add(rid)

    context_parts = []
    for doc, meta in zip(docs, metas):
        label = f"{meta.get('type', 'regra').upper()}: {meta.get('name', '')}"
        context_parts.append(f"[{label}]\n{doc}")
    context = "\n\n---\n\n".join(context_parts)

    # Constrói histórico no formato Gemini
    contents = []
    for msg in history:
        gemini_role = "model" if msg["role"] == "assistant" else "user"
        contents.append(
            types.Content(role=gemini_role, parts=[types.Part(text=msg["content"])])
        )

    augmented = (
        f"Contexto extraído do SRD de DnD 5e:\n\n{context}\n\n"
        f"---\n\nPergunta: {question}"
    )
    contents.append(types.Content(role="user", parts=[types.Part(text=augmented)]))

    client = get_gemini_client()

    # Retry com wait — 2 retries, dentro do timeout do frontend (180s)
    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    max_output_tokens=4096,
                ),
            )
            break
        except Exception as e:
            err = str(e)
            is_quota_exhausted = "RESOURCE_EXHAUSTED" in err and "PerDay" in err
            if is_quota_exhausted:
                # Cota diaria esgotada: nenhum retry de segundos vai resolver isso
                raise RuntimeError(
                    "A cota gratuita diaria do Gemini para este modelo foi atingida. "
                    "Tente novamente mais tarde."
                ) from e
            if ("429" in err or "RESOURCE_EXHAUSTED" in err) and attempt < 2:
                delay = _parse_retry_delay(err, default=30)
                print(f"Gemini rate limit — aguardando {delay}s (tentativa {attempt+1}/2)")
                time.sleep(delay)
            elif ("503" in err or "UNAVAILABLE" in err) and attempt < 2:
                print(f"Gemini 503 — aguardando 15s (tentativa {attempt+1}/2)")
                time.sleep(15)
            else:
                raise
    else:
        raise RuntimeError("Gemini não respondeu após 3 tentativas")

    answer = response.text or "Não foi possível gerar uma resposta."
    sources = [{"type": m.get("type"), "name": m.get("name")} for m in metas]

    return answer, sources
