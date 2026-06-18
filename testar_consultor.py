"""
Script de teste automatizado do Consultor de Regras D&D 5e.
Envia 20 perguntas variadas e avalia a qualidade das respostas.
"""
import sys
import time
import json
import requests

BACKEND_URL = "http://localhost:8001/api/v1/chat"
HEALTH_URL = "http://localhost:8001/api/v1/health"

PERGUNTAS = [
    # Classes e proficiências
    ("armas_mago",       "Quais tipos de arma um Mago pode usar com proficiência?"),
    ("hit_dice_barbaro", "Qual é o dado de vida (hit dice) do Bárbaro e quantos PV ele começa no nível 1?"),
    ("magias_druida",    "O Druida pode usar armadura de metal? Por quê?"),
    ("furtividade_ladino","Qual é a habilidade Ataque Furtivo do Ladino e como funciona?"),
    ("cura_paladino",    "Qual é a habilidade Imposição de Mãos do Paladino?"),
    # Mecânicas de combate
    ("acao_bonus",       "O que é uma Ação Bônus no combate de D&D 5e?"),
    ("vantagem",         "Como funcionam Vantagem e Desvantagem nos testes de D&D 5e?"),
    ("concentracao",     "O que é Concentração em magias? O que quebra a concentração?"),
    ("ataque_oportunidade","Quando um personagem provoca um Ataque de Oportunidade?"),
    ("morte",            "O que acontece quando um personagem chega a 0 pontos de vida?"),
    # Raças
    ("darkvision_elfo",  "Elfos possuem Visão no Escuro (Darkvision)? Qual o alcance?"),
    ("tracos_anao",      "Quais são as resistências e habilidades especiais dos Anões?"),
    # Magias específicas
    ("fireball",         "Descreva a magia Fireball: nível, escola, dano e área de efeito."),
    ("cura_ferimentos",  "A magia Cure Wounds (Curar Ferimentos) funciona em mortos-vivos?"),
    # Equipamentos
    ("armadura_pesada",  "Quais classes têm proficiência com armadura pesada?"),
    ("propriedades_arma","O que significa uma arma ter a propriedade Versátil (Versatile)?"),
    # Talentos / Feats
    ("talento_alerta",   "O que faz o talento Alert (Alerta) em D&D 5e?"),
    # Condições
    ("paralizado",       "Quais os efeitos da condição Paralisado (Paralyzed)?"),
    # Homebrew / Vault
    ("pistoleiro",       "O Pistoleiro (Gunslinger) é uma classe? Quais são seus recursos principais?"),
    ("monge_ki",         "O que são pontos de Ki do Monge e para que servem?"),
]

PALAVRAS_CHAVE = {
    "armas_mago":        ["adaga", "dagger", "bordão", "quarterstaff", "funda", "sling", "besta", "crossbow", "dardo", "dart"],
    "hit_dice_barbaro":  ["d12", "12", "barbaro", "bárbaro"],
    "magias_druida":     ["metal", "não", "nao", "armadura"],
    "furtividade_ladino":["dado", "furtivo", "sneak", "ataque", "ladino"],
    "cura_paladino":     ["imposição", "imposicao", "mãos", "maos", "pontos de vida", "cura"],
    "acao_bonus":        ["ação bônus", "acao bonus", "adicional", "turno"],
    "vantagem":          ["dois dados", "2d20", "maior", "menor", "desvantagem"],
    "concentracao":      ["concentração", "concentracao", "quebra", "dano", "constituição", "constituicao"],
    "ataque_oportunidade":["movimento", "sai", "alcance", "oportunidade"],
    "morte":             ["0 pv", "zero", "inconsciente", "morte", "salvaguarda", "death saving"],
    "darkvision_elfo":   ["18", "60", "metros", "feet", "escuro", "darkvision"],
    "tracos_anao":       ["veneno", "poison", "resistência", "resistencia", "anão"],
    "fireball":          ["3d6", "6d6", "8d6", "esfera", "sphere", "fogo", "fire", "raio", "20"],
    "cura_ferimentos":   ["morto-vivo", "mortos-vivos", "undead", "não", "nao"],
    "armadura_pesada":   ["guerreiro", "fighter", "paladino", "paladin", "clérigo", "clerico"],
    "propriedades_arma": ["uma mão", "duas mãos", "1d", "versatil", "versátil"],
    "talento_alerta":    ["+5", "iniciativa", "surpresa", "alerta", "alert"],
    "paralizado":        ["falha", "fail", "vantagem", "golpe", "crítico", "critico", "paraliz"],
    "pistoleiro":        ["pistoleiro", "gunslinger", "arma de fogo", "firearm", "tiro", "gun"],
    "monge_ki":          ["ki", "ponto", "flurry", "patient", "deflect", "stunning"],
}

MIN_LENGTH = 80  # mínimo de caracteres para uma resposta válida


def wait_backend(timeout=180):
    print("Aguardando backend ficar pronto...", end="", flush=True)
    start = time.time()
    while time.time() - start < timeout:
        try:
            r = requests.get(HEALTH_URL, timeout=5)
            if r.status_code == 200:
                print(" OK")
                return True
        except Exception:
            pass
        print(".", end="", flush=True)
        time.sleep(5)
    print(" TIMEOUT")
    return False


def avaliar_resposta(key: str, pergunta: str, resposta: str) -> tuple[bool, str]:
    if len(resposta) < MIN_LENGTH:
        return False, f"Resposta muito curta ({len(resposta)} chars)"

    frases_erro = [
        "não foi possível", "nao foi possivel",
        "não tenho informações", "nao tenho informacoes",
        "não encontrei", "nao encontrei",
        "não posso responder", "nao posso",
        "error", "erro ao",
    ]
    resp_lower = resposta.lower()
    for frase in frases_erro:
        if frase in resp_lower:
            return False, f"Contém frase de falha: '{frase}'"

    palavras = PALAVRAS_CHAVE.get(key, [])
    achadas = [p for p in palavras if p.lower() in resp_lower]
    if palavras and not achadas:
        return False, f"Nenhuma palavra-chave encontrada (esperava: {palavras[:3]}...)"

    return True, f"OK ({len(resposta)} chars, palavras: {achadas[:3]})"


def perguntar(pergunta: str, tentativa: int = 1) -> str:
    try:
        r = requests.post(
            BACKEND_URL,
            json={"message": pergunta, "history": []},
            timeout=150,  # cobre 2 retries de 60s no backend + overhead Gemini
        )
        r.raise_for_status()
        return r.json().get("response", "")
    except Exception as e:
        return f"ERRO: {e}"


def rodar_testes(verbose=True) -> dict:
    resultados = {}
    aprovadas = 0
    reprovadas = 0

    print(f"\n{'='*60}")
    print(f"INICIANDO TESTE: {len(PERGUNTAS)} perguntas")
    print(f"{'='*60}\n")

    for i, (key, pergunta) in enumerate(PERGUNTAS, 1):
        print(f"[{i:02d}/{len(PERGUNTAS)}] {pergunta[:70]}")
        resposta = perguntar(pergunta)

        passou, motivo = avaliar_resposta(key, pergunta, resposta)

        if passou:
            aprovadas += 1
            status = "[PASS]"
        else:
            reprovadas += 1
            status = "[FAIL]"

        print(f"       {status} {motivo}")
        if verbose and not passou:
            print(f"       RESPOSTA: {resposta[:200]}")

        resultados[key] = {
            "pergunta": pergunta,
            "passou": passou,
            "motivo": motivo,
            "resposta_preview": resposta[:300],
        }

        time.sleep(30)  # 2 RPM — muito abaixo do limite de 10 RPM do Gemini free tier

    print(f"\n{'='*60}")
    print(f"RESULTADO: {aprovadas}/{len(PERGUNTAS)} aprovadas | {reprovadas} reprovadas")
    print(f"{'='*60}\n")

    if reprovadas > 0:
        print("FALHAS DETALHADAS:")
        for key, r in resultados.items():
            if not r["passou"]:
                print(f"  - [{key}] {r['pergunta'][:60]}")
                print(f"    Motivo: {r['motivo']}")
                print(f"    Resposta: {r['resposta_preview'][:200]}\n")

    return resultados


if __name__ == "__main__":
    if not wait_backend(timeout=300):
        print("Backend nao ficou pronto a tempo. Verifique os containers.")
        sys.exit(1)

    resultados = rodar_testes(verbose=True)

    total = len(resultados)
    aprovadas = sum(1 for r in resultados.values() if r["passou"])

    with open("resultado_teste.json", "w", encoding="utf-8") as f:
        json.dump({"aprovadas": aprovadas, "total": total, "resultados": resultados}, f, ensure_ascii=False, indent=2)

    print(f"Resultado salvo em resultado_teste.json")

    if aprovadas < total:
        sys.exit(1)
    sys.exit(0)
