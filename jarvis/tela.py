"""“O que está aberto na minha tela?”: janela ativa, controles acessíveis, OCR do Windows e, só com sua autorização,
um modelo de visão. A captura fica só na memória (o PNG temporário do OCR é apagado na hora) e nunca vai para a memória."""
import base64, io, os, re, subprocess, tempfile, threading, time
from pathlib import Path
import plataforma  # no Linux, faz o `import pc` abaixo usar o pc_linux.py
import pc

IMAGEM = re.compile(r"\b(imagem|imagens|foto|figura|desenho|jogo|game|video|vídeo|cor|cores|personagem|mapa|gráfico|grafico)\b", re.I)
VAGO = re.compile(r"\b(aparecendo|aparece|mostrando)\b", re.I)  # só pede imagem quando a janela tem pouco texto
TIPOS = {"TextControl", "ButtonControl", "EditControl", "DocumentControl", "TabItemControl", "ListItemControl",
         "HyperlinkControl", "MenuItemControl", "TreeItemControl", "HeaderItemControl", "DataItemControl"}
RUIDO = {"sistema", "minimizar", "maximizar", "restaurar", "fechar", "system", "minimize", "maximize", "restore", "close"}
# rótulo de campo sensível quando o app não marca IsPassword (só vale para campo editável, não para documento)
SENHA = re.compile(r"senha|password|passwd|passcode|c[óo]digo de seguran[çc]a|\b(cvv|cvc|pin)\b", re.I)
MASCARA = re.compile(r"[•●▪◦]{3,}")  # •••• revela até o comprimento da senha: vira [oculto]
OCR_PS1 = Path(__file__).with_name("ocr.ps1")


def _prop(c, nome, padrao=None):
    try:  # controle que sumiu da árvore pode falhar ao ler qualquer propriedade
        return getattr(c, nome, padrao)
    except Exception:
        return padrao


def _cortar(t, limite):
    if len(t) <= limite:
        return t
    corte = t[:limite].rsplit(" ", 1)[0].rstrip(" ,;:")
    return (corte or t[:limite]) + "…"


def _limpar(t, limite=None, ocultar=False):
    t = re.sub(r"\s+", " ", t or "").strip()
    if ocultar:
        t = MASCARA.sub("[oculto]", t)
    return _cortar(t, limite) if limite else t


def _chave(t):  # para deduplicar: "Salvar", "salvar…" e "SALVAR:" são o mesmo item
    return re.sub(r"[\s.…:]+$", "", t.casefold())


def _eh_senha(c):
    if _prop(c, "IsPassword"):
        return True
    if _prop(c, "ControlTypeName") != "EditControl":  # documento sobre senhas continua legível
        return False
    rotulo = " ".join(str(_prop(c, n) or "") for n in ("Name", "AutomationId"))
    return bool(SENHA.search(rotulo))


def _visivel(c):
    if _prop(c, "IsOffscreen") or _prop(c, "IsOffScreen"):
        return False
    r = _prop(c, "BoundingRectangle")
    if r is not None:
        try:
            largura = _prop(r, "width")
            altura = _prop(r, "height")
            if largura is None:
                largura = r.right - r.left
            if altura is None:
                altura = r.bottom - r.top
            return largura > 0 and altura > 0
        except Exception:
            pass
    return True  # sem informação, não descarta: só perde prioridade para quem é visível de fato


def _focado(c):
    return bool(_prop(c, "HasKeyboardFocus"))


def _prioridade(c):
    return 0 if _focado(c) else 1 if _visivel(c) else 2


def _valor(c):  # nunca chamar para campo de senha
    try:
        padrao = c.GetValuePattern()
        return (_prop(padrao, "Value") or "") if padrao is not None else ""
    except Exception:
        return ""


def _texto_controle(c, limite=160):
    """Nome/valor de um controle para o relatório, sem nunca ler o conteúdo de campo de senha."""
    nome = _limpar(_prop(c, "Name") or "", limite)
    if not any(ch.isalnum() for ch in nome):
        nome = ""
    if _eh_senha(c):  # nem lê o valor para conferir: só o rótulo, que não é segredo
        return f"{nome}: [campo de senha, conteúdo oculto]" if nome else "[campo de senha, conteúdo oculto]"
    if _prop(c, "ControlTypeName") in ("EditControl", "DocumentControl"):
        valor = _limpar(_valor(c), limite, ocultar=True)
        if valor == "[oculto]":  # mascarado sem marca de senha: não mostra nem o comprimento
            return f"{nome}: [conteúdo oculto]" if nome else "[conteúdo oculto]"
        if valor and nome and _prop(c, "ControlTypeName") == "EditControl" and nome.casefold() not in valor.casefold():
            return _cortar(f"{nome}: {valor}", limite)
        return valor or nome
    return nome


def extrair_controles(pares, limite=120, nos=2500):
    """Textos de uma varredura (controle, profundidade): focado primeiro, visível antes do fora da tela,
    sem repetição nem ruído. Para de varrer quando já tem o dobro do limite em itens visíveis."""
    achados, visiveis = [], 0
    for i, (c, _) in enumerate(pares):
        if i >= nos or visiveis >= limite * 2:
            break
        if _prop(c, "ControlTypeName") not in TIPOS:
            continue
        t = _texto_controle(c)
        if len(t) <= 1 or not any(ch.isalnum() for ch in t) or _chave(t) in RUIDO:
            continue
        prioridade = _prioridade(c)
        visiveis += prioridade < 2
        achados.append((prioridade, i, t))
    out, vistos = [], set()
    for prioridade, _, t in sorted(achados):
        if _chave(t) in vistos:
            continue
        vistos.add(_chave(t))
        out.append(("(focado) " + t) if prioridade == 0 else t)
        if len(out) >= limite:
            break
    return out


def controles(h, limite=120, nos=2500):
    """Nomes e textos dos controles acessíveis da janela (UI Automation), sem repetição."""
    if not plataforma.WINDOWS:
        import tela_linux
        return tela_linux.controles(h, limite, nos)
    import uiautomation as auto
    return extrair_controles(auto.WalkControl(auto.ControlFromHandle(h), maxDepth=16), limite, nos)


def _ler_texto(c, limite):
    if _eh_senha(c):
        return ""
    for f in (lambda: c.GetTextPattern().DocumentRange.GetText(limite), lambda: c.GetValuePattern().Value):
        try:
            t = _limpar(f() or "", limite, ocultar=True)
            if t:
                return t
        except Exception:
            pass
    return ""


def _principal_de(pares, titulo, limite=4000, nos=8000):
    """(texto do documento, texto do campo, tem documento, varredura cortada) de uma varredura só:
    os botões/links da página vêm da mesma passada, pela profundidade na árvore."""
    cands, botoes, abertos, cortada = [], {}, [], False  # abertos: documentos cuja subárvore estamos dentro
    for i, (c, profundidade) in enumerate(pares):
        if i >= nos:  # página enorme não pode travar a leitura
            cortada = True
            break
        while abertos and abertos[-1][1] >= profundidade:
            abertos.pop()
        tipo = _prop(c, "ControlTypeName")
        if tipo in ("DocumentControl", "EditControl"):
            cands.append((c, tipo, _prop(c, "Name") or ""))
            if tipo == "DocumentControl":
                abertos.append((c, profundidade))
                botoes[id(c)] = []
        elif tipo in ("ButtonControl", "HyperlinkControl") and abertos:
            nome = _limpar(_prop(c, "Name") or "", 80)
            if len(nome) > 1 and any(ch.isalnum() for ch in nome):
                for doc, _ in abertos:  # botão de iframe também pertence à página que o contém
                    if len(botoes[id(doc)]) < 120:
                        botoes[id(doc)].append((i, nome, c))  # prioridade só se os botões forem usados
    docs = [c for c, tipo, _ in cands if tipo == "DocumentControl"]
    # navegador: a página é o documento com o nome da aba (o resto é a interface do Edge); editor: o maior texto
    pagina = [c for c, tipo, nome in cands if tipo == "DocumentControl" and nome and nome in titulo]
    textos = [(c, _ler_texto(c, limite)) for c in (pagina or docs)]
    textos = [(c, t) for c, t in textos if t]
    if textos:
        visiveis = [(c, t) for c, t in textos if _visivel(c)]  # aba/documento fora da tela não vence o visível
        texto = max(visiveis or textos, key=lambda x: len(x[1]))[1]
        if pagina:
            ancora = next((c for c in pagina if _visivel(c)), pagina[0])
            nomes, vistos = [], set()
            for _, nome, _ in sorted(botoes.get(id(ancora), []), key=lambda b: (_prioridade(b[2]), b[0])):
                if _chave(nome) not in vistos:
                    vistos.add(_chave(nome))
                    nomes.append(nome)
            if nomes:
                texto += " || Botões e links da página: " + " | ".join(nomes[:30])
        return texto, "", True, cortada
    # campo de texto (ex.: barra de endereço) só em último caso; campo de senha nunca é lido
    campos = [(c, _ler_texto(c, limite)) for c, tipo, _ in cands if tipo == "EditControl"]
    campos = [(c, t) for c, t in campos if t]
    focado = next((t for c, t in campos if _focado(c)), "")
    visiveis = [t for c, t in campos if _visivel(c)]
    campo = focado or (max(visiveis or [t for _, t in campos], key=len) if campos else "")
    return "", campo, bool(docs), cortada


def texto_principal(h, limite=4000):
    """O texto do documento/campo principal (editor, página do navegador), separado de abas, menus e botões."""
    if not plataforma.WINDOWS:
        import tela_linux
        return tela_linux.texto_principal(h, limite)
    import uiautomation as auto
    titulo = pc.titulo(h)
    for tentativa in range(5):  # Edge/Chrome só expõem a página alguns segundos depois da primeira consulta
        try:
            texto, campo, tem_doc, _ = _principal_de(
                auto.WalkControl(auto.ControlFromHandle(h), maxDepth=30), titulo, limite)
        except Exception:  # o navegador reconstrói a árvore de acessibilidade enquanto lemos
            texto, campo, tem_doc = "", "", True
        if texto:
            return texto
        if not tem_doc or tentativa == 4:  # sem documento (jogo, vídeo) não adianta esperar; campo só no fim
            return campo
        time.sleep(0.8)
    return ""


def _descricao_foco(c, h):
    """Texto do elemento focado, só se ele pertencer à janela h (o foco pode estar no próprio JARVIS)."""
    if c is None:
        return ""
    try:
        topo = c.GetTopLevelControl()
    except Exception:
        topo = None
    if topo is None:  # sobe pelos pais até a janela
        topo = c
        for _ in range(30):
            try:
                pai = topo.GetParentControl()
            except Exception:
                return ""
            if pai is None:
                break
            topo = pai
    if (_prop(topo, "NativeWindowHandle") or _prop(topo, "Handle")) != h:  # sem confirmar, não atribui o foco a ela
        return ""
    return _texto_controle(c)


def _focado_da_janela(h):
    try:
        import uiautomation as auto
        return _descricao_foco(auto.GetFocusedControl(), h)
    except Exception:
        return ""


def captura(h):
    """Imagem da janela (só na memória). None se estiver minimizada."""
    from PIL import ImageGrab
    if not plataforma.WINDOWS:  # X11: os pixels da tela na área da janela (ela é trazida para a frente antes)
        if pc.minimizada(h):
            return None
        pc.focar(h)
        time.sleep(0.2)
        x, y, lw, la = pc.geometria(h)
        return ImageGrab.grab(bbox=(x, y, x + lw, y + la), xdisplay=None)
    import ctypes, ctypes.wintypes as w
    if ctypes.windll.user32.IsIconic(h):
        return None
    try:
        img = ImageGrab.grab(window=h)  # a própria janela, mesmo coberta pelo JARVIS
        if img.convert("L").getextrema()[1] > 10:
            return img
    except Exception:
        pass
    r = w.RECT()  # jogos/vídeo (DirectX) saem pretos acima: pega os pixels da tela na área da janela
    ctypes.windll.user32.GetWindowRect(h, ctypes.byref(r))
    return ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom), all_screens=True)


def _tamanho_ocr(largura, altura):
    maior = max(largura, altura)
    if maior > 2600:  # teto do OCR do Windows: acima disso ele pode recusar a imagem
        escala = 2600 / maior
    elif maior < 1200:  # texto pequeno lê melhor ampliado (no máximo 2x, para não inventar borrão)
        escala = min(2.0, 1200 / maior)
    else:
        return largura, altura
    return max(1, round(largura * escala)), max(1, round(altura * escala))


def _preparar_ocr(img):
    """Cópia em cinza para o OCR: tema escuro invertido, contraste esticado e tamanho adequado.
    A captura original (que pode ir para o modelo de visão) não muda."""
    from PIL import Image, ImageOps, ImageStat
    img = img.convert("L")
    if ImageStat.Stat(img).mean[0] < 110:  # fundo escuro: OCR lê melhor texto escuro sobre fundo claro
        img = ImageOps.invert(img)
    tamanho = _tamanho_ocr(*img.size)
    if tamanho != img.size:
        img = img.resize(tamanho, Image.LANCZOS)
    return ImageOps.autocontrast(img)


def _limpar_ocr(texto):
    """Linhas do OCR sem repetição nem ruído de símbolos; máscara de senha não revela o comprimento."""
    linhas, vistos = [], set()
    for linha in (texto or "").splitlines():
        tem_texto = any(ch.isalnum() for ch in linha)  # antes de ocultar: linha só de ••• não vira "[oculto]"
        linha = _limpar(linha, ocultar=True)
        if tem_texto and len(linha) > 1 and linha.casefold() not in vistos:
            vistos.add(linha.casefold())
            linhas.append(linha)
    return " | ".join(linhas)


def ocr(img):
    """Texto da imagem pelo OCR do próprio Windows (pt-BR), sem internet. No Linux, pelo Tesseract (também local)."""
    fd, tmp = tempfile.mkstemp(suffix=".png")
    if not plataforma.WINDOWS:
        os.close(fd)
        try:
            try:
                img = _preparar_ocr(img)
            except Exception:
                pass
            img.save(tmp)
            r = subprocess.run(["tesseract", tmp, "stdout", "-l", "por+eng"], capture_output=True, timeout=60)
            if r.returncode:  # sem o pacote de português: tenta só inglês
                r = subprocess.run(["tesseract", tmp, "stdout"], capture_output=True, timeout=60)
            if r.returncode:
                raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[:200] or f"tesseract saiu com {r.returncode}")
            return r.stdout.decode("utf-8", "replace").strip()
        finally:
            os.remove(tmp)  # captura de tela nunca fica no disco
    os.close(fd)
    try:
        try:
            img = _preparar_ocr(img)
        except Exception:
            pass  # sem pré-processamento ainda vale tentar o OCR na captura original
        img.save(tmp)
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_PS1), tmp],
                           capture_output=True, timeout=40, creationflags=0x08000000)
        if r.returncode:
            raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[:200] or f"powershell saiu com {r.returncode}")
        return r.stdout.decode("utf-8", "replace").strip()
    finally:
        os.remove(tmp)  # captura de tela nunca fica no disco


def _png64(img, lado=1280):
    img = img.convert("RGB")
    img.thumbnail((lado, lado))
    b = io.BytesIO()
    img.save(b, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def _perguntar_imagem(cfg, img, pergunta):
    import core
    r = core.http_json(cfg["remoto_url"].rstrip("/") + "/chat/completions",
                       {"model": cfg.get("remoto_modelo") or "auto", "messages": [{"role": "user", "content": [
                           {"type": "text", "text": pergunta},
                           {"type": "image_url", "image_url": {"url": _png64(img)}}]}]},
                       {"Authorization": "Bearer " + core.get_key()}, timeout=150)
    return (r["choices"][0]["message"]["content"] or "").strip()


def _prova():
    """Imagem sintética com números: só um modelo que de fato vê a imagem acerta."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (420, 160), "white")
    try:
        f = ImageFont.truetype("arial.ttf", 90)
    except OSError:
        f = ImageFont.load_default()
    ImageDraw.Draw(img).text((40, 25), "7 3 9", fill="black", font=f)
    return img


def visao(cfg, img, pergunta):
    """Manda a pergunta + imagem ao provedor configurado e, ao mesmo tempo, uma prova sintética.
    Devolve (texto, erro): sem prova certa, a descrição não é usada."""
    res = {}
    def prova():
        try:
            res["prova"] = _perguntar_imagem(cfg, _prova(), "Quais números aparecem na imagem? Responda só os números.")
        except Exception as e:
            res["prova_erro"] = e
    t = threading.Thread(target=prova, daemon=True)
    t.start()
    try:
        texto = _perguntar_imagem(cfg, img, pergunta)
    except Exception as e:
        return None, f"o provedor não respondeu à imagem ({e})"
    t.join(160)
    if "739" not in re.sub(r"\D", "", res.get("prova", "")):
        motivo = res.get("prova_erro") or f"errou a imagem de teste (respondeu “{res.get('prova', '')[:40]}”)"
        return None, f"o provedor configurado não mostrou que enxerga imagens: {motivo}"
    return texto, None


def _trecho(t, limite):
    """(trecho, cortado): corte em fronteira de palavra, avisado no relatório em vez de silencioso."""
    return (_cortar(t, limite), True) if len(t) > limite else (t, False)


def ver(h, pergunta, cfg, perguntar_envio, avisar=lambda s: None):
    """Relatório para o JARVIS: diz de onde veio cada coisa (título, acessibilidade, OCR, visão)."""
    if not h:
        return "Não há nenhuma janela de programa aberta além do JARVIS."
    partes = [f"Janela ativa: “{pc.titulo(h)}” (programa {pc.exe_de(h) or 'desconhecido'})."]
    outras = list(dict.fromkeys(t.strip() for t in (pc.titulo(x) for x in pc.janelas() if x != h) if t.strip()))[:8]
    if outras:
        partes.append("Outras janelas abertas: " + "; ".join(outras) + ".")
    try:
        principal = texto_principal(h)
    except Exception:
        principal = ""
    try:  # com o conteúdo em mãos, a barra do programa (botões do Edge, abas) só confunde
        nomes = [] if principal else controles(h)
    except Exception:
        nomes = []
    focado = _focado_da_janela(h)
    if focado and focado.casefold() in (principal + " | ".join(nomes)).casefold():
        focado = ""  # já está no conteúdo ou na lista de controles
    leu_algo = bool(principal or nomes or focado)
    if principal:
        trecho, cortado = _trecho(principal, 2500)
        partes.append("Conteúdo principal da janela (documento ou página aberta, pela acessibilidade): " + trecho
                      + (" (texto cortado)" if cortado else ""))
    if focado:
        partes.append("Elemento focado nesta janela (acessibilidade): " + focado)
    if nomes:
        trecho, cortado = _trecho(" | ".join(nomes), 1200)
        partes.append("Abas, menus e botões da janela (acessibilidade; não são o conteúdo): " + trecho
                      + (" (lista cortada)" if cortado else ""))
    pouco_texto = len(principal) < 40 and len(principal) + len(" ".join(nomes)) < 80
    quer_imagem = bool(IMAGEM.search(pergunta or "")) or (pouco_texto and bool(VAGO.search(pergunta or "")))
    img, captura_falhou = None, False
    if quer_imagem or pouco_texto:  # pouco texto acessível: jogo, vídeo, imagem ou app sem acessibilidade
        try:
            img = captura(h)
        except Exception as e:
            captura_falhou = True
            partes.append(f"(Não consegui capturar a imagem da janela: {e})")
        if img is None and not captura_falhou:
            partes.append("A janela está minimizada: não dá para ver o conteúdo.")
        elif img is not None:
            try:
                lido = _limpar_ocr(ocr(img))
            except Exception as e:
                lido = ""
                partes.append(f"(OCR falhou: {e})")
            if lido:
                leu_algo = True
                trecho, cortado = _trecho(lido, 1200)
                partes.append(f"Texto lido nos pixels (OCR do {'Windows' if plataforma.WINDOWS else 'Tesseract'}; "
                              "pode ter erros de leitura): " + trecho + (" (texto cortado)" if cortado else ""))
    if img is not None and quer_imagem:
        import core
        if not core.get_key():
            partes.append("Descrever a imagem exige o FreeLLMAPI, que não está configurado.")
        elif not perguntar_envio("Para descrever a imagem preciso mandar uma captura desta janela ao FreeLLMAPI, "
                                 "fora do seu PC. Posso enviar esta captura?"):
            partes.append("Sem autorização para enviar a imagem: a imagem não foi vista, então não dá para dizer o que acontece "
                          "nela (personagens, ações, cores). Só o texto acima é confiável.")
        else:
            avisar("Enviando a captura desta janela ao FreeLLMAPI (fora do PC)…")  # aviso visível a cada envio
            texto, erro = visao(cfg, img, (pergunta or "Descreva o que aparece nesta captura de tela.") +
                                " Responda em português, em até 4 frases, só o que dá para ver na imagem.")
            leu_algo = leu_algo or bool(texto)
            partes.append(f"Descrição pelo modelo de visão (FreeLLMAPI): {texto}" if texto else f"Visão indisponível: {erro}.")
    if not leu_algo:
        partes.append("Só consegui ler o título da janela; o conteúdo não tem texto acessível.")
    return "\n".join(partes)
