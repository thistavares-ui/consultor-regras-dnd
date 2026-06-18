"""
Exporta os arquivos de regras do vault (1.Regras/1.1.Compêndio) para vault_rules.json.
Cada arquivo vira um documento com tipo inferido da subpasta.
"""

import hashlib
import json
import os
import re
import sys

VAULT_PATH = r"D:\Maquinas Pensantes ou NÃO\Antigravity\D&D 5e\1.Regras\1.1.Compêndio"

# Mapeia nome de subpasta → tipo do documento
FOLDER_TYPE = {
    "1.1.1.Raças":                     "vault_race",
    "1.1.2.Classes":                   "vault_class",
    "1.1.3.Subclasses":                "vault_subclass",
    "1.1.4.Antecedentes":              "vault_background",
    "1.1.5.Pericias":                  "vault_skill",
    "1.1.6.Talentos":                  "vault_feat",
    "1.1.7.Habilidades":               "vault_ability",
    "1.1.8.Magias":                    "vault_spell",
    "1.1.9.Equipamentos e suas regras":"vault_equipment",
    "1.1.10.Itens Mágicos":            "vault_magic_item",
    "1.1.11.Regras de Combate":        "vault_rule",
    "1.1.12.Condições":                "vault_condition",
    "1.1.13.Bestiário":                "vault_monster",
}

TYPE_LABEL = {
    "vault_race":       "RAÇA",
    "vault_class":      "CLASSE",
    "vault_subclass":   "SUBCLASSE",
    "vault_background": "ANTECEDENTE",
    "vault_skill":      "PERÍCIA",
    "vault_feat":       "TALENTO",
    "vault_ability":    "HABILIDADE",
    "vault_spell":      "MAGIA",
    "vault_equipment":  "EQUIPAMENTO",
    "vault_magic_item": "ITEM MÁGICO",
    "vault_rule":       "REGRA DE COMBATE",
    "vault_condition":  "CONDIÇÃO",
    "vault_monster":    "MONSTRO",
}

SKIP_NAME_PATTERNS = re.compile(
    r"(^_|Index$|Tabela$|- Tabela|^All |^MOC)",
    re.IGNORECASE,
)

MIN_BODY_CHARS = 80


def strip_frontmatter(text: str) -> str:
    if text.startswith("---"):
        end = text.find("---", 3)
        if end != -1:
            return text[end + 3:].lstrip()
    return text


def get_folder_type(path: str) -> str | None:
    """Retorna o tipo baseado na primeira subpasta relevante do path."""
    rel = os.path.relpath(path, VAULT_PATH)
    parts = rel.split(os.sep)
    if parts:
        return FOLDER_TYPE.get(parts[0])
    return None


def build_text(name: str, doc_type: str, body: str) -> str:
    label = TYPE_LABEL.get(doc_type, doc_type.upper())
    return f"{label}: {name}\n{body.strip()}"


def main():
    items: list[dict] = []
    seen: set[str] = set()
    skipped_short = 0
    skipped_index = 0
    skipped_dup = 0
    skipped_no_type = 0

    for root, dirs, files in os.walk(VAULT_PATH):
        dirs.sort()
        for fname in sorted(files):
            if not fname.endswith(".md"):
                continue

            name = fname[:-3]
            if SKIP_NAME_PATTERNS.search(name):
                skipped_index += 1
                continue

            doc_type = get_folder_type(os.path.join(root, fname))
            if doc_type is None:
                skipped_no_type += 1
                continue

            fpath = os.path.join(root, fname)
            try:
                with open(fpath, encoding="utf-8") as f:
                    raw = f.read()
            except Exception as e:
                print(f"  [ERRO] {fpath}: {e}", file=sys.stderr)
                continue

            body = strip_frontmatter(raw)
            if len(body.strip()) < MIN_BODY_CHARS:
                skipped_short += 1
                continue

            slug = hashlib.md5(f"{doc_type}:{name}".encode()).hexdigest()[:12]
            if slug in seen:
                skipped_dup += 1
                continue
            seen.add(slug)

            text = build_text(name, doc_type, body)
            items.append({
                "name": name,
                "slug": slug,
                "type": doc_type,
                "text": text,
            })

    out_path = os.path.join(os.path.dirname(__file__), "vault_rules.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)

    print(f"\n[OK] {len(items)} documentos de regras exportados para vault_rules.json")
    print(f"  Pulados (muito curto) : {skipped_short}")
    print(f"  Pulados (índices)     : {skipped_index}")
    print(f"  Pulados (duplicatas)  : {skipped_dup}")
    print(f"  Pulados (sem tipo)    : {skipped_no_type}")

    by_type: dict[str, int] = {}
    for item in items:
        by_type[item["type"]] = by_type.get(item["type"], 0) + 1
    print("\n  Por tipo:")
    for t, n in sorted(by_type.items(), key=lambda x: -x[1]):
        print(f"    {TYPE_LABEL.get(t, t):<25} {n}")


if __name__ == "__main__":
    main()
