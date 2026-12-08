"""Ações reais no Windows: janelas, digitação verificada, Salvar como, volume, mídia e pastas pessoais.
Tudo roda com a conta normal do usuário, por APIs do Windows e UI Automation."""
import asyncio, ctypes, os, re, threading, time, uuid
import ctypes.wintypes as w
from pathlib import Path

user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
MEU_PID = os.getpid()


# ---------- janelas ----------
def titulo(h):
    n = user32.GetWindowTextLengthW(h)
    b = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(h, b, n + 1)
    return b.value


def pid_de(h):
    p = w.DWORD()
    user32.GetWindowThreadProcessId(h, ctypes.byref(p))
    return p.value


def exe_de(h):
    hp = kernel32.OpenProcess(0x1000, False, pid_de(h))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not hp:
        return ""
    try:
        b, n = ctypes.create_unicode_buffer(520), w.DWORD(520)
        return Path(b.value).name.lower() if kernel32.QueryFullProcessImageNameW(hp, 0, b, ctypes.byref(n)) else ""
    finally:
        kernel32.CloseHandle(hp)


def _visivel(h):
    if not user32.IsWindowVisible(h) or user32.GetWindow(h, 4) or not titulo(h):  # GW_OWNER: sem janelas filhas/diálogos
        return False
    cloaked = ctypes.c_int(0)
    ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), 4)  # DWMWA_CLOAKED
    ex = user32.GetWindowLongW(h, -20)
    return not cloaked.value and not ex & 0x80  # WS_EX_TOOLWINDOW


def janelas():
    """Janelas de aplicativo visíveis (ordem Z: a de cima primeiro), sem as do próprio JARVIS."""
    out = []
    cb = ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)(
        lambda h, _: (out.append(h) if _visivel(h) and pid_de(h) != MEU_PID else None) or True)
    user32.EnumWindows(cb, 0)
    return out


def descrever(h):
    return {"hwnd": h, "titulo": titulo(h), "exe": exe_de(h)}


def ativa():
    return user32.GetForegroundWindow()


def focar(h):
    """Traz a janela para a frente e confere. Devolve True se ela ficou em primeiro plano."""
    if not user32.IsWindow(h):
        return False
    if user32.IsIconic(h):
        user32.ShowWindow(h, 9)  # SW_RESTORE
    for _ in range(3):
        if ativa() == h:
            return True
        user32.keybd_event(0x12, 0, 0, 0); user32.keybd_event(0x12, 0, 2, 0)  # ALT libera a troca de foco
        user32.SetForegroundWindow(h)
        user32.BringWindowToTop(h)
        time.sleep(0.25)
    return ativa() == h


class Historico:
    """Acompanha a janela em primeiro plano para entender 'volta pra janela anterior'."""
    def __init__(self):
        self.lista, self.lock = [], threading.Lock()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            h = ativa()
            if h and pid_de(h) != MEU_PID and _visivel(h):
                with self.lock:
                    if not self.lista or self.lista[0] != h:
                        self.lista = [h] + [x for x in self.lista if x != h and user32.IsWindow(x)][:15]
            time.sleep(0.3)

    def recentes(self, n=6):
        with self.lock:
            return [h for h in self.lista if user32.IsWindow(h)][:n]


def esperar_janela(pred, antes, timeout=20):
    """Espera aparecer uma janela nova (que não estava em 'antes') e que satisfaça pred."""
    fim = time.time() + timeout
    while time.time() < fim:
        for h in janelas():
            if h not in antes and pred(h):
                return h
        time.sleep(0.3)
    for h in janelas():  # o app pode ter reaproveitado uma janela já aberta
        if pred(h):
            return h
    return None


def achar_janela(nome, historico=None):
    """Acha uma janela pelo título ou executável (sem acento/maiúscula)."""
    import unicodedata
    n = lambda s: "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))
    alvo = [t for t in re.findall(r"[a-z0-9]+", n(nome)) if len(t) > 2]
    ordem = (historico.recentes(15) if historico else []) + janelas()
    for h in dict.fromkeys(ordem):
        if user32.IsWindow(h) and alvo and all(t in n(titulo(h) + " " + exe_de(h)) for t in alvo):
            return h
    return None


# ---------- digitação verificada ----------
def _controle_texto(h):
    import uiautomation as auto
    raiz = auto.ControlFromHandle(h)
    for c in (raiz.DocumentControl(searchDepth=15), raiz.EditControl(searchDepth=15)):
        if c.Exists(0.5, 0.1):
            return c
    return None


def texto_de(h):
    c = _controle_texto(h)
    if not c:
        return None
    try:
        return c.GetTextPattern().DocumentRange.GetText(-1)
    except Exception:
        try:
            return c.GetValuePattern().Value
        except Exception:
            return None


def teclas(*vks):
    """Pressiona uma combinação (ex.: CTRL, SHIFT, ord('S')) de verdade, pela fila de entrada do Windows."""
    for k in vks:
        user32.keybd_event(k, 0, 0, 0)
    for k in reversed(vks):
        user32.keybd_event(k, 0, 2, 0)
    time.sleep(0.15)

CTRL, SHIFT = 0x11, 0x10


def novo_documento(h):
    """Cria um documento vazio no app (Ctrl+N) e confere que o campo ativo está vazio."""
    if not focar(h):
        return False, f"não consegui trazer “{titulo(h)}” para a frente"
    if (texto_de(h) or "").strip() == "":
        return True, "documento vazio pronto"
    teclas(CTRL, ord("N"))
    fim = time.time() + 4
    while time.time() < fim:
        time.sleep(0.3)
        if ativa() == h and (texto_de(h) or "").strip() == "":
            return True, "documento novo e vazio pronto"
    return False, f"não consegui abrir um documento vazio em “{titulo(h)}”"


def escrever(h, texto, exigir_vazio=True):
    """Cola o texto no campo de edição da janela h, UMA vez.
    Antes confere janela, campo e (por padrão) que o campo está vazio; depois lê de volta."""
    import uiautomation as auto
    campo = _controle_texto(h)
    if not campo:
        return False, f"não achei um campo de texto em “{titulo(h)}”"
    antes = texto_de(h)
    if antes is None:
        return False, f"não consigo ler o campo de texto de “{titulo(h)}”; não escrevi nada"
    if exigir_vazio and antes.strip():
        return False, f"o campo de “{titulo(h)}” já tem conteúdo; não escrevi nada para não misturar"
    for _ in range(3):  # só repete a CHECAGEM de foco; a colagem acontece no máximo uma vez
        if not focar(h):
            continue
        campo.SetFocus()
        time.sleep(0.15)
        foco = auto.GetFocusedControl()
        topo = foco.GetTopLevelControl() if foco else None
        if ativa() == h and topo and topo.NativeWindowHandle == h:
            break
    else:
        return False, f"não consegui pôr o cursor no texto de “{titulo(h)}” (o foco mudou); nada foi colado"
    auto.SetClipboardText(texto)
    teclas(CTRL, ord("V"))
    time.sleep(0.4)
    depois = texto_de(h) or ""
    if _limpa(texto) in _limpa(depois):
        return True, "texto inserido e conferido"
    return False, f"colei em “{titulo(h)}”, mas não consegui confirmar o texto no campo"


def _limpa(s):
    return re.sub(r"\s+", " ", (s or "").replace("\r", "\n")).strip()


def _dialogo_de(h):
    """Diálogo (#32770) visível do mesmo processo da janela h, se houver."""
    achado, cls = [], ctypes.create_unicode_buffer(64)
    def cb(x, _):
        user32.GetClassNameW(x, cls, 64)
        if cls.value == "#32770" and user32.IsWindowVisible(x) and pid_de(x) == pid_de(h):
            achado.append(x)
        return True
    user32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)(cb), 0)
    return achado[0] if achado else None


def salvar_como(h, caminho):
    """Salva um documento novo pelo 'Salvar como' do próprio app e confere o arquivo no disco."""
    import uiautomation as auto
    caminho = str(caminho)
    texto = texto_de(h)
    if not focar(h):
        return False, f"não consegui trazer “{titulo(h)}” para a frente"
    teclas(CTRL, ord("S"))  # só é usado em documentos criados pelo JARVIS (nunca salvos): abre o Salvar como
    dlg = None
    fim = time.time() + 8
    while time.time() < fim and not dlg:
        d = _dialogo_de(h)
        dlg = auto.ControlFromHandle(d) if d else None
        time.sleep(0.3)
    if not dlg:
        return False, "a janela de Salvar como não abriu"
    nome = dlg.EditControl(AutomationId="1001")
    if not nome.Exists(3, 0.2):
        return False, "não achei o campo Nome do arquivo no Salvar como"
    # preenche como uma pessoa: foca o campo, seleciona tudo, cola o caminho completo e confere antes de salvar
    focar(dlg.NativeWindowHandle)
    nome.SetFocus(); time.sleep(0.15)
    teclas(CTRL, ord("A"))
    auto.SetClipboardText(caminho)
    teclas(CTRL, ord("V")); time.sleep(0.3)
    if nome.GetValuePattern().Value.strip() != caminho:
        teclas(0x1B)  # Esc: não salva com nome errado
        return False, f"não consegui preencher o nome do arquivo no Salvar como (ficou “{nome.GetValuePattern().Value}”)"
    teclas(0x0D)  # Enter
    # confirmação de substituir (o JARVIS já perguntou ao usuário antes)
    fim = time.time() + 3
    while time.time() < fim:
        d = _dialogo_de(h)
        if d and d != dlg.NativeWindowHandle:  # "Deseja substituir?" — o JARVIS já perguntou ao usuário
            c = auto.ControlFromHandle(d)
            for nome in ("Sim", "Yes"):
                b = c.ButtonControl(Name=nome)
                if b.Exists(0, 0):
                    b.GetInvokePattern().Invoke()
        if Path(caminho).exists() and not _dialogo_de(h):
            break
        time.sleep(0.3)
    fim = time.time() + 5
    while time.time() < fim and not Path(caminho).exists():
        time.sleep(0.2)
    p = Path(caminho)
    if not p.exists():
        return False, f"cliquei em Salvar, mas {p.name} não apareceu em {p.parent}"
    if time.time() - p.stat().st_mtime > 30:
        return False, f"{p.name} existe, mas não foi gravado agora"
    if texto is not None:
        disco = p.read_text("utf-8", errors="replace")
        if _limpa(disco.lstrip("﻿")) != _limpa(texto):
            return False, f"salvei {p.name}, mas o conteúdo no disco não confere com o da janela"
    return True, f"salvo e conferido: {p}"


# ---------- volume ----------
def _vol():
    from pycaw.pycaw import AudioUtilities
    ctypes.windll.ole32.CoInitializeEx(None, 0)  # cada thread de trabalho precisa do COM (chamar de novo é inofensivo)
    return AudioUtilities.GetSpeakers().EndpointVolume


def volume():
    v = _vol()
    return round(v.GetMasterVolumeLevelScalar() * 100), bool(v.GetMute())


def definir_volume(pct):
    pct = max(0, min(100, int(round(pct))))
    v = _vol()
    v.SetMute(0, None)
    v.SetMasterVolumeLevelScalar(pct / 100, None)
    time.sleep(0.05)
    return volume()[0]


def mudo(ligar):
    _vol().SetMute(1 if ligar else 0, None)
    return volume()[1]


# ---------- mídia (Controles de Mídia do Windows) ----------
STATUS = {0: "fechada", 1: "aberta", 2: "mudando", 3: "parada", 4: "tocando", 5: "pausada"}


def midia(acao):
    """acao: pausar | continuar | proxima | anterior | estado. Devolve (ok, mensagem)."""
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as M
    async def run():
        s = (await M.request_async()).get_current_session()
        if not s:
            return False, "nenhum aplicativo está tocando mídia agora"
        app = s.source_app_user_model_id.split("!")[0].replace(".exe", "")
        st = lambda: STATUS.get(int(s.get_playback_info().playback_status), "?")
        antes = st()
        if acao == "estado":
            props = await s.try_get_media_properties_async()
            return True, f"{app}: {antes}, “{props.title}”"
        if acao == "pausar" and antes != "tocando":
            return True, f"{app} já está {antes}"
        if acao == "continuar" and antes == "tocando":
            return True, f"{app} já está tocando"
        fn = {"pausar": s.try_pause_async, "continuar": s.try_play_async,
              "proxima": s.try_skip_next_async, "anterior": s.try_skip_previous_async}[acao]
        if not await fn():
            return False, f"{app} não aceitou o comando ({acao})"
        await asyncio.sleep(0.6)
        depois = st()
        if acao == "pausar" and depois != "pausada":
            return False, f"pedi para pausar o {app}, mas ele continua {depois}"
        if acao == "continuar" and depois != "tocando":
            return False, f"pedi para continuar o {app}, mas ele está {depois}"
        return True, f"{app}: {depois}"
    return asyncio.run(run())


# ---------- pastas pessoais ----------
CONHECIDAS = {  # nome falado → Known Folder do Windows (respeita OneDrive/redirecionamento)
    "Documentos": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}", "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "Área de Trabalho": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", "Imagens": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "Músicas": "{4BD8D571-6D19-48D3-BE97-422220080E43}", "Vídeos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
}
SINONIMOS = {"documents": "Documentos", "documento": "Documentos", "download": "Downloads", "desktop": "Área de Trabalho",
             "area de trabalho": "Área de Trabalho", "imagem": "Imagens", "fotos": "Imagens", "pictures": "Imagens",
             "musica": "Músicas", "music": "Músicas", "video": "Vídeos", "videos": "Vídeos"}


def pasta_conhecida(nome):
    import unicodedata
    n = "".join(c for c in unicodedata.normalize("NFKD", nome.lower().strip(" /\\")) if not unicodedata.combining(c))
    chave = next((k for k in CONHECIDAS if n == "".join(c for c in unicodedata.normalize("NFKD", k.lower()) if not unicodedata.combining(c))), None)
    chave = chave or next((v for k, v in SINONIMOS.items() if n == k or n.rstrip("s") == k), None)
    if not chave:
        return None
    buf = ctypes.c_wchar_p()
    g = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(CONHECIDAS[chave]).bytes_le)
    if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(buf)) != 0:
        return None
    p = buf.value
    ctypes.windll.ole32.CoTaskMemFree(buf)
    return Path(p)


def recentes(pasta, extensao=None, n=5):
    ext = ("." + extensao.lower().lstrip(".")) if extensao else None
    arqs = [p for p in Path(pasta).rglob("*") if p.is_file() and (not ext or p.suffix.lower() == ext)]
    return sorted(arqs, key=lambda p: p.stat().st_mtime, reverse=True)[:n]


if __name__ == "__main__":
    assert _limpa("- a\r- b") == _limpa("- a\n- b")
    print("ok")

def enviar_whatsapp_aberto(contato, texto, confirmar, verificar):
    """Opera somente o compositor da conversa identificada no WhatsApp Desktop."""
    import uiautomation as auto
    from contextlib import suppress
    h = next((w for w in janelas() if exe_de(w).lower() in ("whatsapp.exe", "whatsapp.root.exe")
              or titulo(w).strip().casefold() == "whatsapp"), None)
    if not h or not focar(h):
        return "Abra a conversa no WhatsApp Desktop e tente novamente."
    raiz = auto.ControlFromHandle(h)

    def controles():
        campo = botao = None
        identificado = False
        for c, _ in auto.WalkControl(raiz, maxDepth=32):
            nome = (c.Name or "").strip().casefold()
            aid = (c.AutomationId or "").lower()
            if c.ControlTypeName == "EditControl" and any(x in nome for x in
                    ("digite uma mensagem", "type a message", "escreva uma mensagem", "mensagem para", "message to")):
                campo = c
                identificado |= nome.endswith((" para " + contato.casefold(), " to " + contato.casefold()))
            if nome == contato.casefold() and any(x in aid for x in ("header","chattitle","conversationtitle")):
                identificado = True
            if c.ControlTypeName == "ButtonControl" and nome in ("enviar", "send", "enviar mensagem", "send message"):
                botao = c
        return identificado, campo, botao

    def ler(c):
        with suppress(Exception):
            return c.GetValuePattern().Value.strip()
        with suppress(Exception):
            return c.GetTextPattern().DocumentRange.GetText(-1).strip()
        return None

    ok, campo, _ = controles()
    if not ok or campo is None:
        return f"Não consegui verificar que o campo de mensagem pertence a {contato}. Não enviei."
    atual = ler(campo)
    if atual not in ("", texto):
        return "Não consegui conferir o rascunho ou ele contém outro texto. Não enviei."
    if not confirmar(f"Enviar para {contato} no WhatsApp a mensagem: {texto}?"):
        return "Envio cancelado."
    verificar()
    if not focar(h):
        return "Não consegui voltar ao WhatsApp. Não enviei."
    ok, campo, botao = controles()
    if not ok or campo is None or ler(campo) not in ("", texto):
        return "A conversa ou o rascunho mudou. Não enviei."
    if ler(campo) == "":
        campo.SetFocus()
        if ativa() != h or not auto.ControlsAreSame(auto.GetFocusedControl(), campo):
            return "O foco mudou. Não enviei."
        auto.SetClipboardText(texto)
        teclas(CTRL, ord("V"))
        time.sleep(0.3)
    ok, campo, botao = controles()
    if not ok or campo is None or ler(campo) != texto or botao is None:
        return "Não consegui conferir o texto e o botão Enviar na conversa. Não enviei."
    verificar()
    botao.GetInvokePattern().Invoke()
    for _ in range(10):
        time.sleep(0.2)
        if ler(campo) == "":
            return f"Acionei Enviar para {contato} e o campo de mensagem ficou vazio."
    return "Acionei Enviar uma vez. Confira a conversa, pois não consegui verificar o resultado."
