"""Popula o Chroma com regras DnD 5e SRD via Open5e API e itens do vault local."""

import json
import os
import sys
import time
import urllib.parse
import requests
import chromadb
from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction

VAULT_ITEMS_FILE = os.path.join(os.path.dirname(__file__), "vault_items.json")
VAULT_RULES_FILE = os.path.join(os.path.dirname(__file__), "vault_rules.json")

CHROMA_HOST = os.getenv("CHROMA_HOST", "localhost")
CHROMA_PORT = int(os.getenv("CHROMA_PORT", "8000"))
COLLECTION_NAME = "dnd_rules"
OPEN5E = "https://api.open5e.com/v1"
EMBED_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"

CLASS_PT = {
    "Barbarian": "Bárbaro", "Bard": "Bardo", "Cleric": "Clérigo",
    "Druid": "Druida", "Fighter": "Guerreiro", "Monk": "Monge",
    "Paladin": "Paladino", "Ranger": "Patrulheiro", "Rogue": "Ladino",
    "Sorcerer": "Feiticeiro", "Warlock": "Bruxo", "Wizard": "Mago",
}

RACE_PT = {
    "Dragonborn": "Draconato", "Dwarf": "Anão", "Elf": "Elfo",
    "Gnome": "Gnomo", "Half-Elf": "Meio-Elfo", "Half-Orc": "Meio-Orc",
    "Halfling": "Halfling", "Human": "Humano", "Tiefling": "Tiefling",
}


def wait_for_chroma(max_retries: int = 15) -> chromadb.HttpClient:
    for attempt in range(max_retries):
        try:
            client = chromadb.HttpClient(host=CHROMA_HOST, port=CHROMA_PORT)
            client.heartbeat()
            print("✓ Chroma conectado")
            return client
        except Exception:
            if attempt < max_retries - 1:
                print(f"Aguardando Chroma... ({attempt + 1}/{max_retries})")
                time.sleep(5)
    print("✗ Chroma indisponível após todas as tentativas")
    sys.exit(1)


def fetch_all(path: str, params: dict | None = None) -> list[dict]:
    base = {"format": "json", "limit": "100"}
    if params:
        base.update(params)
    url = f"{OPEN5E}/{path}?{urllib.parse.urlencode(base)}"
    results = []
    while url:
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        results.extend(data.get("results", []))
        url = data.get("next")
        if url:
            time.sleep(0.15)
    return results


def section_chunks(section: dict) -> list[tuple[str, str]]:
    name = section["name"]
    desc = (section.get("desc") or "").strip()
    if not desc:
        return []

    header = f"REGRA: {name}\n"
    paragraphs = [p.strip() for p in desc.split("\n\n") if p.strip()]
    chunks, current = [], header

    for para in paragraphs:
        if len(current) + len(para) > 900 and len(current) > len(header):
            chunks.append(current.strip())
            current = f"REGRA: {name} (cont.)\n{para}\n\n"
        else:
            current += para + "\n\n"

    if len(current) > len(header):
        chunks.append(current.strip())

    return [(chunk, name) for chunk in chunks]


def spell_text(s: dict) -> str:
    parts = [
        f"MAGIA: {s['name']}",
        f"Nível: {s.get('level', 'Cantrip')} | Escola: {s.get('school', '')}",
        f"Tempo de Conjuração: {s.get('casting_time', '')} | Alcance: {s.get('range', '')} | Duração: {s.get('duration', '')}",
        f"Componentes: {s.get('components', '')}",
    ]
    if s.get("dnd_class"):
        parts.append(f"Classes: {s['dnd_class']}")
    parts.append(f"Descrição: {s.get('desc', '')}")
    if s.get("higher_level"):
        parts.append(f"Níveis Superiores: {s['higher_level']}")
    return "\n".join(parts)


def build_spell_lists(spells: list[dict]) -> list[tuple[str, dict, str]]:
    """Cria documentos de lista de magias por classe e nível."""
    from collections import defaultdict
    # class_name → level_int → [spell_name]
    by_class: dict[str, dict[int, list[str]]] = defaultdict(lambda: defaultdict(list))
    for s in spells:
        classes = [c.strip() for c in (s.get("dnd_class") or "").split(",") if c.strip()]
        level = s.get("level_int", 0)
        for cls in classes:
            by_class[cls][level].append(s["name"])

    results = []
    for cls_name, levels in sorted(by_class.items()):
        parts = [f"LISTA DE MAGIAS: {cls_name}"]
        for lvl in sorted(levels.keys()):
            label = "Truques (Nível 0)" if lvl == 0 else f"Nível {lvl}"
            spells_str = ", ".join(sorted(levels[lvl]))
            parts.append(f"{label}: {spells_str}")
        text = "\n".join(parts)
        doc_id = f"spelllist_{cls_name.lower().replace(' ', '_')}"
        meta = {"type": "spell_list", "name": f"Lista de Magias: {cls_name}", "source": "SRD"}
        results.append((text, meta, doc_id))
    return results


def condition_text(c: dict) -> str:
    return f"CONDIÇÃO: {c['name']}\n{c.get('desc', '')}"


def feat_text(f: dict) -> str:
    return (
        f"TALENTO: {f['name']}\n"
        f"Pré-requisito: {f.get('prerequisite') or 'Nenhum'}\n"
        f"Descrição: {f.get('desc', '')}"
    )


def class_text(c: dict) -> str:
    name_en = c["name"]
    name_pt = CLASS_PT.get(name_en, name_en)
    parts = [f"CLASSE: {name_en} ({name_pt})"]
    if c.get("hit_dice"):
        parts.append(f"Dado de Vida (Hit Die): {c['hit_dice']}")
    if c.get("hp_at_1st_level"):
        parts.append(f"PV no 1º Nível: {c['hp_at_1st_level']}")
    if c.get("hp_at_higher_levels"):
        parts.append(f"PV nos Níveis Seguintes: {c['hp_at_higher_levels']}")
    if c.get("prof_armor"):
        parts.append(f"Proficiência em Armaduras: {c['prof_armor']}")
    if c.get("prof_weapons"):
        parts.append(f"Proficiência em Armas: {c['prof_weapons']}")
    if c.get("prof_tools"):
        parts.append(f"Proficiência em Ferramentas: {c['prof_tools']}")
    if c.get("prof_saving_throws"):
        parts.append(f"Testes de Resistência: {c['prof_saving_throws']}")
    if c.get("equipment"):
        parts.append(f"Equipamento Inicial: {c['equipment']}")
    if c.get("desc"):
        parts.append(f"Descrição: {c['desc'][:2000]}")
    return "\n".join(parts)


def race_text(r: dict) -> str:
    name_en = r["name"]
    name_pt = RACE_PT.get(name_en, name_en)
    parts = [f"RAÇA: {name_en} ({name_pt})"]
    if r.get("asi_desc"):
        parts.append(r["asi_desc"])
    if r.get("age"):
        parts.append(r["age"])
    if r.get("size"):
        parts.append(r["size"])
    speed = r.get("speed", {})
    if speed:
        speed_str = ", ".join(f"{k} {v}ft" for k, v in speed.items())
        parts.append(f"Deslocamento: {speed_str}")
    if r.get("vision"):
        parts.append(r["vision"])
    if r.get("languages"):
        parts.append(r["languages"])
    if r.get("traits"):
        parts.append(r["traits"])
    if r.get("desc"):
        parts.append(r["desc"])
    return "\n".join(parts)


def background_text(b: dict) -> str:
    parts = [f"ANTECEDENTE: {b['name']}"]
    if b.get("desc"):
        parts.append(b["desc"])
    if b.get("skill_proficiencies"):
        parts.append(f"Proficiências de Perícia: {b['skill_proficiencies']}")
    if b.get("tool_proficiencies"):
        parts.append(f"Proficiências de Ferramenta: {b['tool_proficiencies']}")
    if b.get("languages"):
        parts.append(f"Idiomas: {b['languages']}")
    if b.get("equipment"):
        parts.append(f"Equipamento: {b['equipment']}")
    if b.get("feature"):
        parts.append(f"Característica — {b.get('feature', '')}: {b.get('feature_desc', '')}")
    return "\n".join(parts)


def weapon_text(w: dict) -> str:
    raw_props = w.get("properties") or []
    if isinstance(raw_props, str):
        raw_props = [raw_props]
    props = ", ".join(raw_props) or "Nenhuma"
    return (
        f"ARMA: {w['name']}\n"
        f"Categoria: {w.get('category', '')}\n"
        f"Dano: {w.get('damage_dice', '')} {w.get('damage_type', '')}\n"
        f"Propriedades: {props}\n"
        f"Custo: {w.get('cost', '')} | Peso: {w.get('weight', '')}"
    )


def armor_text(a: dict) -> str:
    stealth = "Sim" if a.get("stealth_disadvantage") else "Não"
    str_req = a.get("strength_requirement") or "Nenhum"
    return (
        f"ARMADURA: {a['name']}\n"
        f"Categoria: {a.get('category', '')}\n"
        f"CA: {a.get('ac_string') or a.get('base_ac', '')}\n"
        f"Req. de Força: {str_req}\n"
        f"Desvantagem em Furtividade: {stealth}\n"
        f"Custo: {a.get('cost', '')} | Peso: {a.get('weight', '')}"
    )


def monster_text(m: dict) -> str:
    speed = m.get("speed", {})
    speed_str = ", ".join(f"{k} {v}ft" for k, v in speed.items()) if speed else ""
    saves = ", ".join(
        f"{k.upper()} +{v}" for k, v in (m.get("saving_throws") or {}).items()
    )
    skills = ", ".join(
        f"{k} +{v}" for k, v in (m.get("skills") or {}).items()
    )
    immunities = " | ".join(filter(None, [
        m.get("damage_immunities", ""),
        m.get("condition_immunities", ""),
    ]))
    actions = "; ".join(
        a.get("desc", a.get("name", "")) for a in (m.get("actions") or [])[:4]
    )
    parts = [
        f"MONSTRO: {m['name']}",
        f"Tamanho: {m.get('size', '')} | Tipo: {m.get('type', '')} | Alinhamento: {m.get('alignment', '')}",
        f"CA: {m.get('armor_class', '')} | PV: {m.get('hit_points', '')} ({m.get('hit_dice', '')})",
        f"Deslocamento: {speed_str}",
        f"FOR {m.get('strength','?')} | DES {m.get('dexterity','?')} | CON {m.get('constitution','?')} | INT {m.get('intelligence','?')} | SAB {m.get('wisdom','?')} | CAR {m.get('charisma','?')}",
        f"Nível de Desafio: {m.get('challenge_rating', '')}",
    ]
    if saves:
        parts.append(f"Testes de Resistência: {saves}")
    if skills:
        parts.append(f"Perícias: {skills}")
    if immunities:
        parts.append(f"Imunidades: {immunities}")
    if m.get("senses"):
        parts.append(f"Sentidos: {m['senses']}")
    if actions:
        parts.append(f"Ações: {actions}")
    if m.get("desc"):
        parts.append(m["desc"][:500])
    return "\n".join(parts)


def magic_item_text(item: dict) -> str:
    parts = [
        f"ITEM MÁGICO: {item['name']}",
        f"Tipo: {item.get('type', '')} | Raridade: {item.get('rarity', '')}",
    ]
    if item.get("requires_attunement"):
        parts.append(f"Sintonização: {item['requires_attunement']}")
    parts.append(f"Descrição: {item.get('desc', '')}")
    return "\n".join(parts)


STATIC_RULES = [
    (
        "static-encounter-building",
        "vault_rule",
        "Construção de Encontros e Nível de Desafio (ND/CR)",
        """REGRA: Construção de Encontros — Nível de Desafio e Dificuldade

O Nível de Desafio (ND) — em inglês Challenge Rating (CR) — é uma métrica atribuída a monstros e criaturas para indicar a dificuldade que representam. Um monstro com ND X é projetado para ser um desafio razoável para um grupo de 4 aventureiros de nível X.

## ND do Grupo (Party Level)
O "ND do grupo" refere-se ao nível médio dos personagens, usado como referência para equilibrar encontros:
- Some os níveis de todos os personagens e divida pelo número de personagens.
- Exemplo: grupo com 3 personagens de nível 4 e 1 de nível 6 → (4+4+4+6)/4 = nível médio 4,5 → arredonde para 5.

## Limiares de XP por Nível de Personagem (dificuldade do encontro)
| Nível | Fácil | Médio | Difícil | Mortal |
|-------|-------|-------|---------|--------|
| 1     | 25    | 50    | 75      | 100    |
| 2     | 50    | 100   | 150     | 200    |
| 3     | 75    | 150   | 225     | 400    |
| 4     | 125   | 250   | 375     | 500    |
| 5     | 250   | 500   | 750     | 1100   |
| 6     | 300   | 600   | 900     | 1400   |
| 7     | 350   | 750   | 1100    | 1700   |
| 8     | 450   | 900   | 1400    | 2100   |
| 9     | 550   | 1100  | 1600    | 2400   |
| 10    | 600   | 1200  | 1900    | 2800   |
| 11    | 800   | 1600  | 2400    | 3600   |
| 12    | 1000  | 2000  | 3000    | 4500   |
| 13    | 1100  | 2200  | 3400    | 5100   |
| 14    | 1250  | 2500  | 3800    | 5700   |
| 15    | 1400  | 2800  | 4300    | 6400   |
| 16    | 1600  | 3200  | 4800    | 7200   |
| 17    | 2000  | 3900  | 5900    | 8800   |
| 18    | 2100  | 4200  | 6300    | 9500   |
| 19    | 2400  | 4900  | 7300    | 10900  |
| 20    | 2800  | 5700  | 8500    | 12700  |

## Como calcular a dificuldade de um encontro
1. Some o XP de todos os monstros do encontro.
2. Aplique o multiplicador por número de monstros:
   - 1 monstro: ×1
   - 2 monstros: ×1,5
   - 3–6 monstros: ×2
   - 7–10 monstros: ×2,5
   - 11–14 monstros: ×3
   - 15+ monstros: ×4
3. Compare o XP ajustado com a soma dos limiares do grupo na dificuldade desejada.

## XP por ND de Monstros
| ND   | XP      | ND   | XP      |
|------|---------|------|---------|
| 0    | 10      | 7    | 2900    |
| 1/8  | 25      | 8    | 3900    |
| 1/4  | 50      | 9    | 5000    |
| 1/2  | 100     | 10   | 5900    |
| 1    | 200     | 11   | 7200    |
| 2    | 450     | 12   | 8400    |
| 3    | 700     | 13   | 10000   |
| 4    | 1100    | 14   | 11500   |
| 5    | 1800    | 15   | 13000   |
| 6    | 2300    | 16   | 15000   |
""",
    ),
    (
        "static-armor-proficiency-by-class",
        "vault_rule",
        "Proficiência com Armadura por Classe (Nível 1)",
        """REGRA: Proficiência com Armadura por Classe (Nível 1, classe base)

| Classe | Leve | Média | Pesada | Escudos |
|--------|------|-------|--------|---------|
| Bárbaro | Sim | Sim | Não | Sim |
| Bardo | Sim | Não | Não | Não |
| Clérigo | Sim | Sim | Não* | Sim |
| Druida | Sim | Sim (não-metálica) | Não | Sim (não-metálico) |
| Guerreiro | Sim | Sim | Sim | Sim |
| Monge | Não | Não | Não | Não |
| Paladino | Sim | Sim | Sim | Sim |
| Patrulheiro | Sim | Sim | Não | Sim |
| Ladino | Sim | Não | Não | Não |
| Feiticeiro | Não | Não | Não | Não |
| Bruxo | Sim | Não | Não | Não |
| Mago | Não | Não | Não | Não |

Apenas Guerreiro e Paladino têm proficiência com armadura pesada na classe base, no 1º nível.

*Alguns Domínios Divinos do Clérigo (ex: Domínio da Guerra, Domínio da Vida, Domínio da Forja, Domínio da Ordem) concedem proficiência com armadura pesada como característica do subtipo — não é um traço padrão de todo Clérigo.

Personagens sem proficiência com armadura que a vestem sofrem desvantagem em testes de Força, Destreza e Furtividade, e não podem conjurar magias (se forem conjuradores).""",
    ),
]

# Talentos clássicos do PHB que NÃO estão disponíveis via Open5e/wotc-srd (o SRD aberto só
# licencia o talento "Grappler"). Resumo mecânico (não é cópia literal do texto do livro),
# fonte: PHB — usado porque a busca semântica e os PDFs indexados não cobrem essa lacuna.
PHB_FEATS = [
    ("Alert", "Nenhum", "Você ganha +5 de bônus em testes de iniciativa. Você não pode ser surpreendido enquanto estiver consciente. Outras criaturas não recebem vantagem em jogadas de ataque contra você por estarem ocultas de você."),
    ("Lucky", "Nenhum", "Você tem 3 pontos de sorte, recuperados após um descanso longo. Quando faz uma jogada de ataque, teste de habilidade ou teste de resistência, pode gastar 1 ponto de sorte para rolar um d20 adicional e escolher qual dos dois usar. Também pode gastar 1 ponto quando for alvo de uma jogada de ataque, forçando o atacante a rolar um d20 adicional e usar o pior resultado."),
    ("Tough", "Nenhum", "Seu máximo de pontos de vida aumenta em 2 pontos para cada nível de personagem que você tiver. Sempre que ganhar um nível depois, seu máximo de PV aumenta em mais 2."),
    ("Mobile", "Nenhum", "Sua velocidade aumenta em 3 metros (10 pés). Quando usa a ação Corrida em terreno difícil, não precisa gastar movimento extra nesse terreno nesse turno. Quando faz um ataque corpo a corpo contra uma criatura, não provoca ataques de oportunidade dela pelo resto do turno, esteja você atingindo ou não."),
    ("Great Weapon Master", "Nenhum", "Quando você causa um acerto crítico ou reduz uma criatura a 0 pontos de vida com um ataque corpo a corpo usando uma arma pesada com a qual tem proficiência, pode fazer um ataque corpo a corpo bônus. Antes de fazer um ataque corpo a corpo com uma arma pesada com a qual tem proficiência, pode optar por sofrer -5 na jogada de ataque para causar +10 de dano se acertar."),
    ("Sharpshooter", "Nenhum", "Ataques de longo alcance não sofrem desvantagem por estar a longo alcance. Ataques à distância ignoram meia cobertura e três quartos de cobertura do alvo. Antes de fazer um ataque à distância com uma arma com a qual tem proficiência, pode optar por sofrer -5 na jogada de ataque para causar +10 de dano se acertar."),
    ("War Caster", "Capacidade de conjurar ao menos uma magia", "Você tem vantagem em testes de resistência de Constituição para manter a concentração em uma magia quando sofre dano. Pode realizar os componentes somáticos de magias mesmo com as duas mãos ocupadas. Quando uma criatura provoca um ataque de oportunidade de você, pode usar sua reação para conjurar uma magia contra ela (com tempo de conjuração de 1 ação e que tenha apenas a criatura como alvo) em vez de fazer um ataque de oportunidade."),
    ("Resilient", "Nenhum", "Escolha um atributo. Você ganha +1 nesse atributo (máximo 20) e proficiência em testes de resistência desse atributo."),
    ("Skilled", "Nenhum", "Você ganha proficiência em três perícias ou ferramentas, à sua escolha, combinando livremente entre as duas categorias."),
    ("Mage Slayer", "Nenhum", "Quando uma criatura a até 1,5 metro de você conjura uma magia, pode usar sua reação para fazer um ataque corpo a corpo contra ela. Você tem vantagem em testes de resistência contra magias conjuradas por criaturas a até 1,5 metro de você. Se você causar dano a uma criatura que esteja concentrada em uma magia, ela tem desvantagem no teste de resistência para manter a concentração."),
]


def _upsert_phb_feats(col) -> None:
    documents, metadatas, ids = [], [], []
    for name, prereq, desc in PHB_FEATS:
        documents.append(f"TALENTO: {name}\nPré-requisito: {prereq}\nDescrição: {desc}")
        metadatas.append({"type": "feat", "name": name, "source": "PHB"})
        ids.append(f"feat_phb_{name.lower().replace(' ', '-')}")
    col.upsert(documents=documents, metadatas=metadatas, ids=ids)
    print(f"[OK] {len(PHB_FEATS)} talento(s) classicos do PHB atualizados.")


def _upsert_static_rules(col) -> None:
    for doc_id, doc_type, name, text in STATIC_RULES:
        col.upsert(
            documents=[text],
            metadatas=[{"type": doc_type, "name": name}],
            ids=[doc_id],
        )
    print(f"[OK] {len(STATIC_RULES)} regra(s) estatica(s) atualizadas.")
    _upsert_phb_feats(col)


def main():
    reset = "--reset" in sys.argv
    print("=== Populando banco de regras DnD 5e ===\n")

    chroma = wait_for_chroma()
    ef = SentenceTransformerEmbeddingFunction(model_name="paraphrase-multilingual-MiniLM-L12-v2")

    if reset:
        try:
            chroma.delete_collection(name=COLLECTION_NAME)
            print("✓ Coleção antiga apagada (--reset).")
        except Exception:
            pass
    else:
        try:
            col = chroma.get_collection(name=COLLECTION_NAME, embedding_function=ef)
            if col.count() > 0:
                print(f"✓ Coleção já existe com {col.count()} documentos. Seed pulado.")
                print("  Use --reset para recriar do zero.")
                _upsert_static_rules(col)
                return
        except Exception:
            pass

    col = chroma.get_or_create_collection(
        name=COLLECTION_NAME,
        embedding_function=ef,
        metadata={"hnsw:space": "cosine"},
    )

    documents: list[str] = []
    metadatas: list[dict] = []
    ids: list[str] = []

    def add(doc: str, meta: dict, doc_id: str):
        if doc_id not in ids and doc.strip():
            documents.append(doc)
            metadatas.append(meta)
            ids.append(doc_id)

    # Seções de regras
    print("Buscando seções de regras...")
    for sec in fetch_all("sections"):
        slug = sec.get("slug", sec["name"].lower().replace(" ", "-"))
        for i, (chunk, name) in enumerate(section_chunks(sec)):
            add(chunk, {"type": "rule", "name": name, "source": "SRD"}, f"sec_{slug}_{i}")
    print(f"  {sum(1 for m in metadatas if m['type'] == 'rule')} chunks de regras")

    # Condições
    print("Buscando condições...")
    for c in fetch_all("conditions"):
        slug = c.get("slug", c["name"].lower().replace(" ", "-"))
        add(condition_text(c), {"type": "condition", "name": c["name"], "source": "SRD"}, f"cond_{slug}")
    print(f"  {sum(1 for m in metadatas if m['type'] == 'condition')} condições")

    # Magias SRD
    print("Buscando magias SRD...")
    all_spells = fetch_all("spells", {"document__slug": "wotc-srd"})
    for s in all_spells:
        slug = s.get("slug", s["name"].lower().replace(" ", "-"))
        add(spell_text(s), {"type": "spell", "name": s["name"], "source": "SRD"}, f"spell_{slug}")
    print(f"  {sum(1 for m in metadatas if m['type'] == 'spell')} magias")

    # Listas de magias por classe (permite responder "quais magias de nível X do Y?")
    print("Gerando listas de magias por classe...")
    for text, meta, doc_id in build_spell_lists(all_spells):
        add(text, meta, doc_id)
    print(f"  {sum(1 for m in metadatas if m['type'] == 'spell_list')} listas geradas")

    # Talentos
    print("Buscando talentos...")
    for f in fetch_all("feats", {"document__slug": "wotc-srd"}):
        slug = f.get("slug", f["name"].lower().replace(" ", "-"))
        add(feat_text(f), {"type": "feat", "name": f["name"], "source": "SRD"}, f"feat_{slug}")
    print(f"  {sum(1 for m in metadatas if m['type'] == 'feat')} talentos")

    # Classes SRD
    print("Buscando classes SRD...")
    for c in fetch_all("classes", {"document__slug": "wotc-srd"}):
        slug = c.get("slug", c["name"].lower().replace(" ", "-"))
        add(class_text(c), {"type": "class", "name": c["name"], "source": "SRD"}, f"class_{slug}")
    print(f"  {sum(1 for m in metadatas if m['type'] == 'class')} classes")

    # Raças SRD
    print("Buscando raças SRD...")
    for r in fetch_all("races", {"document__slug": "wotc-srd"}):
        slug = r.get("slug", r["name"].lower().replace(" ", "-"))
        add(race_text(r), {"type": "race", "name": r["name"], "source": "SRD"}, f"race_{slug}")
    print(f"  {sum(1 for m in metadatas if m['type'] == 'race')} raças")

    # Antecedentes SRD
    print("Buscando antecedentes SRD...")
    for b in fetch_all("backgrounds", {"document__slug": "wotc-srd"}):
        slug = b.get("slug", b["name"].lower().replace(" ", "-"))
        add(background_text(b), {"type": "background", "name": b["name"], "source": "SRD"}, f"bg_{slug}")
    print(f"  {sum(1 for m in metadatas if m['type'] == 'background')} antecedentes")

    # Armas SRD
    print("Buscando armas SRD...")
    for w in fetch_all("weapons", {"document__slug": "wotc-srd"}):
        slug = w.get("slug", w["name"].lower().replace(" ", "-"))
        add(weapon_text(w), {"type": "weapon", "name": w["name"], "source": "SRD"}, f"wpn_{slug}")
    print(f"  {sum(1 for m in metadatas if m['type'] == 'weapon')} armas")

    # Armaduras SRD
    print("Buscando armaduras SRD...")
    for a in fetch_all("armor", {"document__slug": "wotc-srd"}):
        slug = a.get("slug", a["name"].lower().replace(" ", "-"))
        add(armor_text(a), {"type": "armor", "name": a["name"], "source": "SRD"}, f"armor_{slug}")
    print(f"  {sum(1 for m in metadatas if m['type'] == 'armor')} armaduras")

    # Monstros SRD
    print("Buscando monstros SRD...")
    for m in fetch_all("monsters", {"document__slug": "wotc-srd"}):
        slug = m.get("slug", m["name"].lower().replace(" ", "-"))
        add(monster_text(m), {"type": "monster", "name": m["name"], "source": "SRD"}, f"mon_{slug}")
    print(f"  {sum(1 for m in metadatas if m['type'] == 'monster')} monstros")

    # Itens mágicos SRD
    print("Buscando itens mágicos SRD...")
    for item in fetch_all("magicitems", {"document__slug": "wotc-srd"}):
        slug = item.get("slug", item["name"].lower().replace(" ", "-"))
        add(magic_item_text(item), {"type": "magic_item", "name": item["name"], "source": "SRD"}, f"mitem_{slug}")
    print(f"  {sum(1 for m in metadatas if m['type'] == 'magic_item')} itens mágicos")

    # Regras do vault (classes, raças, talentos, magias, monstros em PT)
    if os.path.exists(VAULT_RULES_FILE):
        print("Carregando regras do vault (PT)...")
        with open(VAULT_RULES_FILE, encoding="utf-8") as f:
            vault_rules = json.load(f)
        before = len(documents)
        for rule in vault_rules:
            add(rule["text"], {"type": rule["type"], "name": rule["name"], "source": "vault"}, f"vrule_{rule['slug']}")
        print(f"  {len(documents) - before} documentos de regras do vault adicionados")
    else:
        print("  vault_rules.json não encontrado — rode exportar_vault_regras.py primeiro")

    # Itens homebrew do vault
    if os.path.exists(VAULT_ITEMS_FILE):
        print("Carregando itens homebrew do vault...")
        with open(VAULT_ITEMS_FILE, encoding="utf-8") as f:
            vault_items = json.load(f)
        before = len(documents)
        for item in vault_items:
            slug = item["slug"]
            add(item["text"], {"type": "homebrew_item", "name": item["name"], "source": "vault"}, f"vault_{slug}")
        added = len(documents) - before
        print(f"  {added} itens homebrew adicionados")
    else:
        print("  vault_items.json não encontrado — rode exportar_vault.py primeiro")

    # Adiciona ao Chroma em lotes
    BATCH = 100
    total = len(documents)
    print(f"\nAdicionando {total} documentos ao Chroma...")
    for i in range(0, total, BATCH):
        col.add(
            documents=documents[i : i + BATCH],
            metadatas=metadatas[i : i + BATCH],
            ids=ids[i : i + BATCH],
        )
        print(f"  {min(i + BATCH, total)}/{total}")

    print(f"\n✓ Seed completo! {total} documentos em '{COLLECTION_NAME}'.")
    _upsert_static_rules(col)


if __name__ == "__main__":
    main()
