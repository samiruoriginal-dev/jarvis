"""“O que está aberto na minha tela?”: janela ativa, controles acessíveis, OCR do Windows e, só com sua autorização,
um modelo de visão. A captura fica só na memória (o PNG temporário do OCR é apagado na hora) e nunca vai para a memória."""
import base64, io, os, re, subprocess, tempfile, threading
from pathlib import Path
import pc

IMAGEM = re.compile(r"\b(imagem|imagens|foto|figura|desenho|jogo|game|video|vídeo|cor|cores|personagem|mapa|gráfico|grafico|"
                    r"aparecendo|aparece|mostrando)\b", re.I)
TIPOS = {"TextControl", "ButtonControl", "EditControl", "DocumentControl", "TabItemControl", "ListItemControl",
         "HyperlinkControl", "MenuItemControl", "TreeItemControl", "HeaderItemControl", "DataItemControl"}
RUIDO = {"sistema", "minimizar", "maximizar", "restaurar", "fechar", "system", "minimize", "maximize", "restore", "close"}
OCR_PS1 = Path(__file__).with_name("ocr.ps1")


def controles(h, limite=120, nos=2500):
    """Nomes e textos dos controles acessíveis da janela (UI Automation), sem repetição."""
    import uiautomation as auto
    vistos, out = set(), []
    for i, (c, _) in enumerate(auto.WalkControl(auto.ControlFromHandle(h), maxDepth=16)):
        if i > nos or len(out) >= limite:
            break
        if c.ControlTypeName not in TIPOS:
            continue
        t = (c.Name or "").strip()
        if c.ControlTypeName in ("EditControl", "DocumentControl"):
            try:
                t = (c.GetValuePattern().Value or t).strip()
            except Exception:
                pass
        t = re.sub(r"\s+", " ", t)[:160]
        if len(t) > 1 and t.casefold() not in vistos and t.casefold() not in RUIDO:
            vistos.add(t.casefold())
            out.append(t)
    return out


def captura(h):
    """Imagem da janela (só na memória). None se estiver minimizada."""
    from PIL import ImageGrab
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


def ocr(img):
    """Texto da imagem pelo OCR do próprio Windows (pt-BR), sem internet."""
    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        img.save(tmp)
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_PS1), tmp],
                           capture_output=True, timeout=40, creationflags=0x08000000)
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


def ver(h, pergunta, cfg, perguntar_envio):
    """Relatório para o JARVIS: diz de onde veio cada coisa (título, acessibilidade, OCR, visão)."""
    if not h:
        return "Não há nenhuma janela de programa aberta além do JARVIS."
    partes = [f"Janela ativa: “{pc.titulo(h)}” (programa {pc.exe_de(h) or 'desconhecido'})."]
    outras = [pc.titulo(x) for x in pc.janelas() if x != h][:8]
    if outras:
        partes.append("Outras janelas abertas: " + "; ".join(outras) + ".")
    try:
        nomes = controles(h)
    except Exception:
        nomes = []
    if nomes:
        partes.append("Controles e textos legíveis (acessibilidade): " + " | ".join(nomes)[:1500])
    quer_imagem = bool(IMAGEM.search(pergunta or ""))
    img = None
    if quer_imagem or len(" ".join(nomes)) < 80:  # pouco texto acessível: jogo, vídeo, imagem ou app sem acessibilidade
        img = captura(h)
        if img is None:
            partes.append("A janela está minimizada: não dá para ver o conteúdo.")
        else:
            try:
                lido = ocr(img)
            except Exception as e:
                lido, partes = "", partes + [f"(OCR falhou: {e})"]
            if lido:
                partes.append("Texto lido nos pixels (OCR do Windows): " + re.sub(r"\s+", " ", lido)[:1200])
    if img is not None and quer_imagem:
        import core
        if not core.get_key():
            partes.append("Descrever a imagem exige o FreeLLMAPI, que não está configurado.")
        elif not perguntar_envio("Para descrever a imagem preciso mandar uma captura desta janela ao FreeLLMAPI, "
                                 "fora do seu PC. Posso enviar esta captura?"):
            partes.append("Sem autorização para enviar a imagem: descrevi só pelo texto da janela.")
        else:
            texto, erro = visao(cfg, img, (pergunta or "Descreva o que aparece nesta captura de tela.") +
                                " Responda em português, em até 4 frases, só o que dá para ver na imagem.")
            partes.append(f"Descrição pelo modelo de visão (FreeLLMAPI): {texto}" if texto else f"Visão indisponível: {erro}.")
    if len(partes) == 1 or (not nomes and not any(p.startswith(("Texto lido", "Descrição")) for p in partes)):
        partes.append("Só consegui ler o título da janela; o conteúdo não tem texto acessível.")
    return "\n".join(partes)
