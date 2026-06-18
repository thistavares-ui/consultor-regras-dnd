"""Lê os itens .md do vault do Antigravity e gera vault_items.json para o seed."""

import hashlib
import json
import os
import re
import sys

VAULT_PATH = r"D:\Maquinas Pensantes ou NÃO\Antigravity\D&D 5e\2.Itens e Equipamentos"

# Pasta dos canônicos já está no SRD — pular para não duplicar
SKIP_FOLDERS = {"Canonicos"}

# Arquivos que são índices/tabelas, não itens individuais
SKIP_NAME_PATTERNS = re.compile(
    r"(Tabela$|- Tabela|^All Magic Items|Index$|^_)",
    re.IGNORECASE,
)

MIN_BODY_CHARS = 80  # ignora arquivos com corpo muito curto


def strip_frontmatter(text: str) -> str:
    """Remove o bloco YAML entre --- do início do arquivo."""
    if text.startswith("---"):
        end = text.find("---", 3)
        if end != -1:
            return text[end + 3 :].lstrip()
    return text


def extract_item(name: str, body: str) -> dict | None:
    """Monta o texto de embedding e retorna o dict do item."""
    # Pega tipo e fonte das primeiras linhas do corpo
    tipo = ""
    fonte = ""
    for line in body.splitlines()[:8]:
        if line.startswith("**Tipo:**"):
            tipo = line.replace("**Tipo:**", "").strip()
        elif line.startswith("**Fonte:**"):
            fonte = line.replace("**Fonte:**", "").strip()

    text = f"ITEM HOMEBREW: {name}\n"
    if tipo:
        text += f"Tipo: {tipo}\n"
    if fonte:
        text += f"Fonte: {fonte}\n"
    text += body.strip()

    if len(body.strip()) < MIN_BODY_CHARS:
        return None

    slug = hashlib.md5(name.encode()).hexdigest()[:12]
    return {"name": name, "slug": slug, "text": text}


def main():
    items: list[dict] = []
    seen_slugs: set[str] = set()
    skipped_short = 0
    skipped_dup = 0
    skipped_index = 0

    for root, dirs, files in os.walk(VAULT_PATH):
        # Pular pastas na lista de exclusão
        dirs[:] = [d for d in dirs if d not in SKIP_FOLDERS]

        for fname in files:
            if not fname.endswith(".md"):
                continue

            name = fname[:-3]  # remove .md

            if SKIP_NAME_PATTERNS.search(name):
                skipped_index += 1
                continue

            fpath = os.path.join(root, fname)
            try:
                with open(fpath, encoding="utf-8") as f:
                    raw = f.read()
            except Exception as e:
                print(f"  [ERRO leitura] {fpath}: {e}", file=sys.stderr)
                continue

            body = strip_frontmatter(raw)
            item = extract_item(name, body)

            if item is None:
                skipped_short += 1
                continue

            # Deduplicar por slug (mesmo nome)
            if item["slug"] in seen_slugs:
                skipped_dup += 1
                continue

            seen_slugs.add(item["slug"])
            items.append(item)

    out_path = os.path.join(os.path.dirname(__file__), "vault_items.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)

    print(f"\n[OK] {len(items)} itens exportados para vault_items.json")
    print(f"  Pulados (corpo curto): {skipped_short}")
    print(f"  Pulados (duplicatas):  {skipped_dup}")
    print(f"  Pulados (indices):     {skipped_index}")


if __name__ == "__main__":
    main()
