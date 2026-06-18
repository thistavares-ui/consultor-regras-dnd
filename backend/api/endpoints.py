from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from backend.rag.rag import query_rules, get_collection

router = APIRouter()


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    message: str
    history: list[ChatMessage] = []


class ChatResponse(BaseModel):
    response: str
    sources: list[dict] = []


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    try:
        history = [{"role": m.role, "content": m.content} for m in request.history]
        answer, sources = query_rules(request.message, history)
        return ChatResponse(response=answer, sources=sources)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.get("/stats")
async def stats():
    try:
        col = get_collection()
        total = col.count()
        type_labels = {
            "rule": "Regras",
            "class": "Classes",
            "race": "Raças",
            "background": "Antecedentes",
            "condition": "Condições",
            "spell": "Magias",
            "feat": "Talentos",
            "weapon": "Armas",
            "armor": "Armaduras",
            "monster": "Monstros",
            "magic_item": "Itens Mágicos SRD",
            "spell_list": "Listas de Magias por Classe",
            "vault_class": "Classes (vault PT)",
            "vault_race": "Raças (vault PT)",
            "vault_subclass": "Subclasses (vault PT)",
            "vault_feat": "Talentos (vault PT)",
            "vault_spell": "Magias (vault PT)",
            "vault_monster": "Monstros (vault PT)",
            "vault_background": "Antecedentes (vault PT)",
            "vault_equipment": "Equipamentos (vault PT)",
            "vault_magic_item": "Itens Mágicos (vault PT)",
            "vault_condition": "Condições (vault PT)",
            "vault_rule": "Regras de Combate (vault PT)",
            "vault_skill": "Perícias (vault PT)",
            "vault_ability": "Habilidades (vault PT)",
            "homebrew_item": "Itens Homebrew (vault)",
        }
        counts = {}
        for type_key, label in type_labels.items():
            result = col.get(where={"type": type_key}, include=[])
            counts[label] = len(result["ids"])
        return {"total": total, "by_type": counts}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
