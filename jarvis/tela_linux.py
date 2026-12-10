"""Leitura de janelas no Linux pela acessibilidade (AT-SPI), o equivalente do UI Automation do Windows.

Funciona com apps GTK/Qt (editores, LibreOffice) e com navegadores com acessibilidade ligada (Firefox liga sozinho;
Chrome/Chromium precisam de --force-renderer-accessibility). Sem AT-SPI, devolve vazio e o JARVIS usa o OCR."""
import re
import time

import pc_linux as pc

DOCS = ("document web", "document frame", "document text", "document spreadsheet", "document presentation")
TEXTOS = ("text", "entry", "paragraph", "terminal")
LISTAVEIS = {"label", "push button", "toggle button", "page tab", "list item", "menu item", "link", "heading",
             "table cell", "tree item", "entry", "text", "check box", "radio button"}
SENHA = re.compile(r"senha|password|passwd|passcode|c[óo]digo de seguran[çc]a|\b(cvv|cvc|pin)\b", re.I)
MASCARA = re.compile(r"[•●▪◦]{3,}")  # •••• revela até o comprimento da senha: vira [oculto]
RUIDO = {"sistema", "minimizar", "maximizar", "restaurar", "fechar", "system", "minimize", "maximize", "restore", "close"}


def _app_da_janela(h):
    """Acha a janela (frame) do AT-SPI que corresponde à janela X h: mesmo processo e, se der, mesmo título."""
    try:
        import pyatspi
    except ImportError:
        return None
    pid, titulo = pc.pid_de(h), pc.titulo(h)
    try:
        desk = pyatspi.Registry.getDesktop(0)
    except Exception:
        return None
    candidatos = []
    for i in range(desk.childCount):
        try:
            app = desk.getChildAtIndex(i)
            if app is None or app.get_process_id() != pid:
                continue
            for j in range(app.childCount):
                f = app.getChildAtIndex(j)
                if f is not None:
                    candidatos.append(f)
        except Exception:
            continue
    if not candidatos:
        return None
    return next((f for f in candidatos if f.name and (f.name == titulo or f.name in titulo or titulo in f.name)), candidatos[0])


def _andar(no, profundidade=0, maximo=40, limite=4000):
    vistos = 0
    pilha = [(no, 0)]
    while pilha and vistos < limite:
        n, p = pilha.pop()
        if n is None:
            continue
        vistos += 1
        yield n
        if p < maximo:
            try:
                filhos = [n.getChildAtIndex(i) for i in range(min(n.childCount, 400))]
            except Exception:
                filhos = []
            pilha.extend((f, p + 1) for f in reversed(filhos))


def _eh_senha(n):
    """Campo de senha (papel próprio no AT-SPI, ou campo de texto rotulado como senha): o conteúdo nunca é lido."""
    papel = _papel(n)
    if papel == "password text":
        return True
    return papel in ("entry", "text") and bool(SENHA.search(getattr(n, "name", "") or ""))


def _texto(n, limite):
    if _eh_senha(n):
        return ""
    try:
        t = n.queryText()
        texto = re.sub(r"\s+", " ", t.getText(0, min(t.characterCount, limite * 4)) or "").strip()
        return MASCARA.sub("[oculto]", texto)[:limite]
    except Exception:
        return ""


def _papel(n):
    try:
        return n.getRoleName()
    except Exception:
        return ""


def texto_principal(h, limite=4000):
    """O texto do documento principal (editor, página do navegador), separado de abas, menus e botões."""
    for tentativa in range(3):  # navegadores montam a árvore de acessibilidade aos poucos
        raiz = _app_da_janela(h)
        if raiz is None:
            return ""
        docs, campos = [], []
        for n in _andar(raiz):
            papel = _papel(n)
            if papel in DOCS:
                docs.append(n)
            elif papel in TEXTOS:
                campos.append(n)
        if docs:  # página do navegador / documento: junta os parágrafos de dentro dele
            doc = max(docs, key=lambda d: d.childCount)
            texto = _texto(doc, limite)
            if len(texto) < 40:
                partes = [t for t in (_texto(n, 600) for n in _andar(doc, maximo=25) if _papel(n) in TEXTOS + ("heading", "link", "list item")) if t]
                texto = " ".join(dict.fromkeys(partes))[:limite]
            if texto:
                return texto
        textos = [t for t in (_texto(n, limite) for n in campos) if t]
        if textos:
            return max(textos, key=len)
        time.sleep(0.8)
    return ""


def controles(h, limite=120, nos=2500):
    """Nomes dos controles acessíveis da janela (botões, abas, rótulos), sem repetição."""
    raiz = _app_da_janela(h)
    if raiz is None:
        return []
    vistos, out = set(), []
    for n in _andar(raiz, limite=nos):
        if len(out) >= limite:
            break
        if _papel(n) not in LISTAVEIS:
            continue
        t = MASCARA.sub("[oculto]", re.sub(r"\s+", " ", (getattr(n, "name", "") or "").strip()))[:160]
        if len(t) > 1 and t.casefold() not in vistos and t.casefold() not in RUIDO:
            vistos.add(t.casefold())
            out.append(t)
    return out
