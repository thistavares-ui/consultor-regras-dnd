import os
import requests
import streamlit as st

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8001")

st.set_page_config(
    page_title="Consultor de Regras DnD 5e",
    page_icon="⚔️",
    layout="centered",
)

st.title("⚔️ Consultor de Regras DnD 5e")
st.caption("Powered by Claude AI + SRD via Open5e")

show_sources = st.sidebar.toggle("Mostrar fontes consultadas", value=False)
if st.sidebar.button("Limpar conversa"):
    st.session_state.messages = []
    st.rerun()

st.sidebar.divider()
st.sidebar.subheader("📊 Base de conhecimento")
try:
    stats_resp = requests.get(f"{BACKEND_URL}/api/v1/stats", timeout=10)
    if stats_resp.ok:
        stats = stats_resp.json()
        st.sidebar.metric("Total de documentos", stats["total"])
        for label, count in stats["by_type"].items():
            st.sidebar.write(f"- **{label}**: {count:,}")
    else:
        st.sidebar.caption("Estatísticas indisponíveis.")
except Exception:
    st.sidebar.caption("Estatísticas indisponíveis.")

if "messages" not in st.session_state:
    st.session_state.messages = []

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

if prompt := st.chat_input("Faça uma pergunta sobre as regras de DnD 5e..."):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Consultando o oráculo das regras..."):
            try:
                payload = {
                    "message": prompt,
                    "history": [
                        {"role": m["role"], "content": m["content"]}
                        for m in st.session_state.messages[:-1]
                    ],
                }
                resp = requests.post(
                    f"{BACKEND_URL}/api/v1/chat",
                    json=payload,
                    timeout=180,
                )
                resp.raise_for_status()
                data = resp.json()
                answer = data["response"]
                sources = data.get("sources", [])
            except requests.exceptions.ConnectionError:
                answer = "Erro: não foi possível conectar ao backend. Verifique se os containers estão rodando."
                sources = []
            except Exception as e:
                answer = f"Erro ao processar a pergunta: {e}"
                sources = []

        st.markdown(answer)

        if show_sources and sources:
            with st.expander("📚 Fontes consultadas no SRD"):
                for src in sources:
                    tipo = src.get("type", "regra").upper()
                    nome = src.get("name", "")
                    st.write(f"- **{tipo}**: {nome}")

    st.session_state.messages.append({"role": "assistant", "content": answer})
