"""Memória de longo prazo numa pasta de teste (JARVIS_HOME): decisão dita de passagem, outros assuntos,
reabrir, correção e esquecer. A correção usa o modelo local do Ollama. Rode: python teste_memoria.py <pasta>"""
import os, shutil, sys
home = sys.argv[1]
shutil.rmtree(home, ignore_errors=True); os.makedirs(home)
os.environ["JARVIS_HOME"] = home
import core, memoria  # noqa: E402

class UI:
    log = progress = lambda *a: None
    respostas = []
    ask = lambda self, q: self.respostas.pop(0)

def novo():
    a = core.Agent(dict(core.DEFAULT_CONFIG), UI())
    return a

# perfil antigo é migrado uma vez e preservado
import sqlite3
os.makedirs(core.APP_DIR, exist_ok=True)
with sqlite3.connect(core.APP_DIR / "memoria.sqlite3") as db:
    db.execute("CREATE TABLE perfil (tipo TEXT, valor TEXT, UNIQUE(tipo, valor))")
    db.execute("INSERT INTO perfil VALUES ('fato', 'meu cachorro se chama Bolt')")

a = novo()
assert "Lembrança guardada" in a.memoria_automatica("No SuperPulo, decidi que a bota inicial vai ser de terra")
for i in range(10):
    assert a.memoria_automatica(f"quanto é {i} mais {i}?") is None  # pergunta não vira lembrança
    a.registrar_turno(f"assunto {i} sobre receitas e futebol", "Ok.")
assert a.memoria_automatica("preciso que você abra o bloco de notas") is None  # pedido não é tarefa

a = novo()  # "fechei e reabri"
ctx, _ = a.contexto_memoria("qual elemento eu tinha escolhido pro primeiro equipamento do jogo?")
assert "bota inicial vai ser de terra" in ctx and "Bolt" in ctx, ctx

r = a.memoria_automatica("mudei pra gelo")
assert r and "gelo" in r, r
ctx, _ = novo().contexto_memoria("qual elemento eu tinha escolhido pro primeiro equipamento do jogo?")
atual = next(l for l in memoria.para_contexto(a.banco_memoria(), "bota") if "SuperPulo" in l)
assert "gelo" in atual.split("(versão anterior")[0] and "terra" in atual, atual
print("correção:", atual)

assert "Sobre isso eu tenho" in a.comando_memoria("o que você lembra sobre o SuperPulo?")
UI.respostas = [False]
assert a.comando_memoria("esquece o que eu disse sobre o SuperPulo") == "Beleza, mantive."
UI.respostas = [True]
assert a.comando_memoria("esquece o que eu disse sobre o SuperPulo").startswith("Esqueci")
assert a.comando_memoria("o que você lembra sobre o SuperPulo?").startswith("Não achei")
with sqlite3.connect(core.APP_DIR / "memoria.sqlite3") as db:
    assert db.execute("SELECT count(*) FROM perfil").fetchone()[0] == 1  # dado antigo preservado
print("memoria ok")
