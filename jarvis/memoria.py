"""Memória de longo prazo: lembranças com tipo e data, versão atual + anterior quando você corrige, e busca.

Tipos: estilo, preferencia, projeto, decisao, tarefa, acao, fato. As conversas continuam na tabela `conversa`;
a tabela antiga `perfil` é copiada uma vez para cá e fica intacta."""
import re
import time
import unicodedata

TIPOS = ("estilo", "preferencia", "projeto", "decisao", "tarefa", "acao", "fato")
NOMES = {"estilo": "estilo", "preferencia": "preferência", "projeto": "projeto", "decisao": "decisão",
         "tarefa": "tarefa pendente", "acao": "ação concluída", "fato": "fato"}
# o que você diz de passagem e vale guardar (sem precisar de "lembre que")
PADROES = [
    ("decisao", r"\b(?:decidi|decidimos|resolvi|resolvemos|escolhi|escolhemos|combinamos|ficou decidido|vamos usar)\b"),
    ("preferencia", r"\b(?:prefiro|eu gosto de|nao gosto de|odeio|curto mais)\b"),
    ("tarefa", r"\b(?:tenho que|nao posso esquecer de|preciso lembrar de|fica pendente)\b"),  # "preciso que você…" é pedido
    ("projeto", r"\b(?:meu (?:jogo|projeto|app|site)|to fazendo|estou fazendo|comecei (?:um|o) (?:jogo|projeto))\b"),
]
CORRECAO = re.compile(r"^(?:na verdade|mudei|troquei|corrigindo|errei|me enganei|agora (?:vai ser|e|sera))\b|\bmudei (?:de ideia|pra|para)\b")
PERGUNTA = re.compile(r"\?\s*$|^(?:qual|quais|o que|que|quando|onde|quem|como|por que|cade)\b")


def norm(s):
    s = unicodedata.normalize("NFKD", (s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def preparar(db):
    db.execute("""CREATE TABLE IF NOT EXISTS lembranca (id INTEGER PRIMARY KEY, tipo TEXT NOT NULL, texto TEXT NOT NULL,
                  criado REAL NOT NULL, atualizado REAL NOT NULL, ativo INTEGER NOT NULL DEFAULT 1,
                  anterior TEXT, resultado TEXT)""")
    db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS lembranca_fts USING fts5(texto, tokenize='unicode61 remove_diacritics 2')")
    if not db.execute("SELECT 1 FROM lembranca LIMIT 1").fetchone():  # migração única do esquema antigo
        for tipo, valor in db.execute("SELECT tipo, valor FROM perfil ORDER BY rowid").fetchall():
            guardar(db, tipo if tipo in TIPOS else "fato", valor)


def guardar(db, tipo, texto, resultado=None):
    agora = time.time()
    if tipo == "estilo":  # um estilo só: o novo substitui o antigo
        db.execute("UPDATE lembranca SET ativo=0 WHERE tipo='estilo'")
    cur = db.execute("INSERT INTO lembranca(tipo, texto, criado, atualizado, resultado) VALUES (?,?,?,?,?)",
                     (tipo, texto.strip(), agora, agora, resultado))
    db.execute("INSERT INTO lembranca_fts(rowid, texto) VALUES (?,?)", (cur.lastrowid, texto))
    return cur.lastrowid


def corrigir(db, alvo_id, texto_novo):
    """Troca o texto pela versão atual e guarda a anterior para explicar a mudança."""
    antigo = db.execute("SELECT texto FROM lembranca WHERE id=?", (alvo_id,)).fetchone()[0]
    db.execute("UPDATE lembranca SET texto=?, anterior=?, atualizado=? WHERE id=?", (texto_novo, antigo, time.time(), alvo_id))
    db.execute("DELETE FROM lembranca_fts WHERE rowid=?", (alvo_id,))
    db.execute("INSERT INTO lembranca_fts(rowid, texto) VALUES (?,?)", (alvo_id, texto_novo + " " + antigo))
    return antigo


def esquecer(db, alvo_id):
    db.execute("DELETE FROM lembranca WHERE id=?", (alvo_id,))
    db.execute("DELETE FROM lembranca_fts WHERE rowid=?", (alvo_id,))


def classificar(fala):
    """Tipo da lembrança que a fala traz, ou None. Perguntas não são lembranças."""
    n = norm(fala)
    if PERGUNTA.search(n) or len(n.split()) < 4:
        return None
    return next((tipo for tipo, p in PADROES if re.search(p, n)), None)


def eh_correcao(fala):
    n = norm(fala).strip()
    return bool(CORRECAO.search(n)) and not PERGUNTA.search(n)


def buscar(db, consulta, n=8, tipos=None):
    """Lembranças ativas que batem com as palavras da consulta (FTS, sem acento), melhores primeiro."""
    termos = [t for t in re.findall(r"\w{3,}", norm(consulta))]
    if not termos:
        return []
    q = " OR ".join(f'"{t}"' for t in termos)
    linhas = db.execute("""SELECT l.id, l.tipo, l.texto, l.atualizado, l.anterior, l.resultado FROM lembranca_fts f
                           JOIN lembranca l ON l.id = f.rowid WHERE lembranca_fts MATCH ? AND l.ativo=1
                           ORDER BY bm25(lembranca_fts) LIMIT ?""", (q, n * 3)).fetchall()
    return [r for r in linhas if not tipos or r[1] in tipos][:n]


def recentes(db, n=40, sem=("acao",)):
    return db.execute(f"""SELECT id, tipo, texto, atualizado, anterior, resultado FROM lembranca WHERE ativo=1
                          AND tipo NOT IN ({','.join('?' * len(sem))}) ORDER BY atualizado DESC LIMIT ?""", (*sem, n)).fetchall()


def descrever(r):
    _, tipo, texto, quando, anterior, resultado = r
    s = f"[{NOMES.get(tipo, tipo)}, {time.strftime('%d/%m/%Y', time.localtime(quando))}] {texto}"
    if resultado:
        s += f" → {resultado}"
    if anterior:
        s += f" (versão anterior, já substituída: {anterior})"
    return s


def para_contexto(db, consulta):
    """O que vai para o modelo: as que batem com a pergunta + as mais recentes, sem repetir.
    A pergunta costuma usar outras palavras ("primeiro equipamento" x "bota inicial"): por isso as recentes vão junto."""
    # shortcut: até 40 lembranças recentes entram sempre; com centenas delas, trocar por busca por significado (embeddings)
    vistos, linhas = set(), []
    for r in buscar(db, consulta) + recentes(db):
        if r[0] not in vistos:
            vistos.add(r[0]); linhas.append(descrever(r))
    if re.search(r"\b(?:fizemos|fiz|conseguimos|consegui|terminamos|ontem|hoje|semana)\b", norm(consulta)):
        linhas += [descrever(r) for r in db.execute("""SELECT id, tipo, texto, atualizado, anterior, resultado FROM lembranca
                   WHERE ativo=1 AND tipo='acao' ORDER BY atualizado DESC LIMIT 15""")]
    return linhas
