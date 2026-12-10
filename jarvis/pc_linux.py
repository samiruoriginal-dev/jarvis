"""Ações reais no Linux (sessão X11; no Wayland só os apps que rodam pelo XWayland): janelas, digitação conferida,
Salvar como, volume, mídia e pastas pessoais. Mesmas funções e mesmas respostas do pc.py do Windows.

Ferramentas usadas: python-xlib (ler janelas), xdotool (foco e teclas), xclip (área de transferência),
pactl/amixer (volume) e playerctl (mídia, pelo MPRIS). Tudo com a conta normal do usuário."""
import os, re, shutil, subprocess, threading, time
from pathlib import Path

MEU_PID = os.getpid()
_lock = threading.RLock()     # só para sequências de teclado/área de transferência (uma ação de cada vez)
_local = threading.local()    # uma conexão X por thread: o python-xlib não é seguro entre threads


class SemX11(RuntimeError):
    pass


def _d():
    d = getattr(_local, "d", None)
    if d is None:
        from Xlib import display
        try:
            d = _local.d = display.Display()
        except Exception as e:
            raise SemX11(f"não consegui falar com a tela (X11/XWayland): {e}")
    return d


def _atomo(nome):
    return _d().intern_atom(nome)


def _prop(h, nome, tipo=0):
    from Xlib import X, error
    try:
        w = _d().create_resource_object("window", h)
        p = w.get_full_property(_atomo(nome), tipo or X.AnyPropertyType)
        return p.value if p else None
    except (error.BadWindow, error.BadMatch, error.BadValue):
        return None


def existe(h):
    from Xlib import error
    if not h:
        return False
    try:
        _d().create_resource_object("window", h).get_attributes()
        return True
    except (error.BadWindow, error.BadValue, error.BadDrawable):
        return False


class _User32:
    """Só o que o core usa do user32 do Windows: IsWindow."""
    IsWindow = staticmethod(existe)


user32 = _User32()


# ---------- janelas ----------
def titulo(h):
    v = _prop(h, "_NET_WM_NAME") or _prop(h, "WM_NAME")
    if v is None:
        return ""
    return v.decode("utf-8", "replace") if isinstance(v, (bytes, bytearray)) else str(v)


def pid_de(h):
    v = _prop(h, "_NET_WM_PID")
    if v is not None and len(v):
        return int(v[0])
    try:  # janelas que não anunciam o PID (ex.: Tk, o próprio JARVIS): pergunta ao servidor X (extensão X-Resource)
        from Xlib.ext import res
        r = _d().res_query_client_ids([{"client": h, "mask": res.LocalClientPIDMask}])
        return next((int(i.value[0]) for i in r.ids if i.spec.mask == res.LocalClientPIDMask and len(i.value)), 0)
    except Exception:
        return 0


def exe_de(h):
    pid = pid_de(h)
    if not pid:
        cls = _prop(h, "WM_CLASS")
        if cls:
            partes = (cls.decode("utf-8", "replace") if isinstance(cls, (bytes, bytearray)) else str(cls)).split("\0")
            return (partes[1] if len(partes) > 1 and partes[1] else partes[0]).lower()
        return ""
    try:
        return Path(os.readlink(f"/proc/{pid}/exe")).name.lower()
    except OSError:
        try:
            return Path(f"/proc/{pid}/comm").read_text().strip().lower()
        except OSError:
            return ""


def _estado(h):
    v = _prop(h, "_NET_WM_STATE")
    if v is None:
        return set()
    return {_d().get_atom_name(a) for a in v}


def minimizada(h):
    return "_NET_WM_STATE_HIDDEN" in _estado(h)


def _visivel(h):
    if not titulo(h):
        return False
    tipos = _prop(h, "_NET_WM_WINDOW_TYPE")
    if tipos is not None and len(tipos):
        nomes = {_d().get_atom_name(a) for a in tipos}
        if nomes and not nomes & {"_NET_WM_WINDOW_TYPE_NORMAL", "_NET_WM_WINDOW_TYPE_DIALOG"}:
            return False  # painéis, área de trabalho, menus
    if _prop(h, "WM_TRANSIENT_FOR"):
        return False  # diálogos de outra janela (como o GW_OWNER do Windows)
    return "_NET_WM_STATE_SKIP_TASKBAR" not in _estado(h)


def janelas():
    """Janelas de aplicativo visíveis (ordem Z: a de cima primeiro), sem as do próprio JARVIS."""
    raiz = _d().screen().root
    p = raiz.get_full_property(_atomo("_NET_CLIENT_LIST_STACKING"), 0) or \
        raiz.get_full_property(_atomo("_NET_CLIENT_LIST"), 0)
    lista = list(p.value) if p else []
    return [h for h in reversed(lista) if _visivel(h) and pid_de(h) != MEU_PID]


def descrever(h):
    return {"hwnd": h, "titulo": titulo(h), "exe": exe_de(h)}


def ativa():
    raiz = _d().screen().root
    p = raiz.get_full_property(_atomo("_NET_ACTIVE_WINDOW"), 0)
    h = int(p.value[0]) if p and len(p.value) else 0
    if not h:
        r = _run(["xdotool", "getactivewindow"])
        h = int(r) if r and r.isdigit() else 0
    return h


def _run(args, entrada=None, timeout=10):
    if not shutil.which(args[0]):
        raise RuntimeError(f"falta o programa “{args[0]}” (veja o instalar-linux.sh)")
    r = subprocess.run(args, input=entrada, capture_output=True, timeout=timeout)
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else None


def focar(h):
    """Traz a janela para a frente e confere. Devolve True se ela ficou em primeiro plano."""
    if not existe(h):
        return False
    for _ in range(3):
        if ativa() == h:
            return True
        _run(["xdotool", "windowactivate", "--sync", str(h)], timeout=5)
        time.sleep(0.25)
    return ativa() == h


def geometria(h):
    """(x, y, largura, altura) da janela na tela."""
    w = _d().create_resource_object("window", h)
    g = w.get_geometry()
    pos = w.translate_coords(_d().screen().root, 0, 0)
    return -pos.x, -pos.y, g.width, g.height


class Historico:
    """Acompanha a janela em primeiro plano para entender 'volta pra janela anterior'."""
    def __init__(self):
        self.lista, self.lock = [], threading.Lock()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                h = ativa()
                if h and pid_de(h) != MEU_PID and _visivel(h):
                    with self.lock:
                        if not self.lista or self.lista[0] != h:
                            self.lista = [h] + [x for x in self.lista if x != h and existe(x)][:15]
            except Exception:
                pass  # sem tela por um instante (troca de sessão): tenta de novo
            time.sleep(0.3)

    def recentes(self, n=6):
        with self.lock:
            return [h for h in self.lista if existe(h)][:n]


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
        if existe(h) and alvo and all(t in n(titulo(h) + " " + exe_de(h)) for t in alvo):
            return h
    return None


# ---------- teclado e área de transferência ----------
CTRL, SHIFT, ALT = 0x11, 0x10, 0x12
_TECLAS = {0x11: "ctrl", 0x10: "shift", 0x12: "alt", 0x0D: "Return", 0x1B: "Escape", 0x2E: "Delete", 0x08: "BackSpace",
           0x09: "Tab", 0x20: "space", 0x23: "End", 0x24: "Home", 0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down"}


def teclas(*vks):
    """Pressiona uma combinação. Aceita os mesmos códigos do Windows (CTRL, SHIFT, ord('S'), 0x0D…) ou nomes do xdotool."""
    nomes = []
    for k in vks:
        if isinstance(k, str):
            nomes.append(k)
        elif k in _TECLAS:
            nomes.append(_TECLAS[k])
        elif 0x30 <= k <= 0x5A:
            nomes.append(chr(k).lower())
        elif 0x70 <= k <= 0x7B:
            nomes.append(f"F{k - 0x6F}")
        else:
            raise ValueError(f"tecla desconhecida: {k:#x}")
    _run(["xdotool", "key", "--clearmodifiers", "+".join(nomes)])
    time.sleep(0.15)


def copiar(texto):
    """Põe o texto na área de transferência (o xclip fica servindo até outro programa copiar algo)."""
    if not shutil.which("xclip"):
        raise RuntimeError("falta o programa “xclip” (veja o instalar-linux.sh)")
    p = subprocess.Popen(["xclip", "-selection", "clipboard", "-in"], stdin=subprocess.PIPE,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    p.communicate(texto.encode("utf-8"), timeout=5)


def colado():
    r = subprocess.run(["xclip", "-selection", "clipboard", "-out"], capture_output=True, timeout=5)
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""


# ---------- digitação conferida ----------
def texto_de(h):
    """Texto do documento aberto na janela h: seleciona tudo, copia e lê da área de transferência.
    Devolve None se não deu para conferir (janela não veio para a frente)."""
    marca = f"<<jarvis-vazio-{time.time_ns()}>>"
    with _lock:
        if not focar(h):
            return None
        try:
            copiar(marca)
            teclas(CTRL, ord("A"))
            teclas(CTRL, ord("C"))
            time.sleep(0.25)
            lido = colado()
        finally:
            if ativa() == h:
                teclas(CTRL, 0x23)  # Ctrl+End: tira a seleção e deixa o cursor no fim
    if lido == marca:
        return ""  # nada para copiar: o documento está vazio
    return lido


def novo_documento(h):
    """Cria um documento vazio no app (Ctrl+N) e confere que o documento ativo está vazio."""
    if not focar(h):
        return False, f"não consegui trazer “{titulo(h)}” para a frente"
    if (texto_de(h) or "").strip() == "":
        return True, "documento vazio pronto"
    teclas(CTRL, ord("N"))
    fim = time.time() + 4
    while time.time() < fim:
        time.sleep(0.4)
        nova = ativa()  # alguns editores abrem outra janela, outros uma aba nova na mesma
        if pid_de(nova) == pid_de(h) and (texto_de(nova) or "").strip() == "":
            return True, "documento novo e vazio pronto"
    return False, f"não consegui abrir um documento vazio em “{titulo(h)}”"


def escrever(h, texto, exigir_vazio=True):
    """Cola o texto no documento da janela h, UMA vez. Antes confere janela e (por padrão) que o documento está vazio;
    depois lê de volta."""
    antes = texto_de(h)
    if antes is None:
        return False, f"não consegui trazer “{titulo(h)}” para a frente; não escrevi nada"
    if exigir_vazio and antes.strip():
        return False, f"o documento de “{titulo(h)}” já tem conteúdo; não escrevi nada para não misturar"
    with _lock:
        if not focar(h) or ativa() != h:
            return False, f"não consegui pôr o cursor no texto de “{titulo(h)}” (o foco mudou); nada foi colado"
        copiar(texto)
        teclas(CTRL, ord("V"))
    time.sleep(0.4)
    depois = texto_de(h) or ""
    if _limpa(texto) in _limpa(depois):
        return True, "texto inserido e conferido"
    return False, f"colei em “{titulo(h)}”, mas não consegui confirmar o texto no documento"


def _limpa(s):
    return re.sub(r"\s+", " ", (s or "").replace("\r", "\n")).strip()


def _dialogo_de(h, ignorar=()):
    """Janela de diálogo (transitória) do mesmo processo da janela h, se houver."""
    raiz = _d().screen().root
    p = raiz.get_full_property(_atomo("_NET_CLIENT_LIST_STACKING"), 0) or \
        raiz.get_full_property(_atomo("_NET_CLIENT_LIST"), 0)
    for x in reversed(list(p.value) if p else []):
        if x != h and x not in ignorar and pid_de(x) == pid_de(h) and (_prop(x, "WM_TRANSIENT_FOR") or
                "_NET_WM_WINDOW_TYPE_DIALOG" in {_d().get_atom_name(a) for a in (_prop(x, "_NET_WM_WINDOW_TYPE") or [])}):
            return x
    return None


def salvar_como(h, caminho):
    """Salva um documento novo pelo 'Salvar como' do próprio app e confere o arquivo no disco."""
    caminho = str(caminho)
    texto = texto_de(h)
    if not focar(h):
        return False, f"não consegui trazer “{titulo(h)}” para a frente"
    teclas(CTRL, ord("S"))  # só é usado em documentos criados pelo JARVIS (nunca salvos): abre o Salvar como
    dlg, fim = None, time.time() + 8
    while time.time() < fim and not dlg:
        time.sleep(0.3)
        dlg = _dialogo_de(h)
    if not dlg:
        return False, "a janela de Salvar como não abriu"
    focar(dlg)
    # GTK e Qt aceitam o caminho completo no campo de nome: seleciona tudo, cola o caminho e confirma
    copiar(caminho)
    teclas(CTRL, ord("A"))
    teclas(CTRL, ord("V")); time.sleep(0.3)
    teclas(0x0D)  # Enter
    fim = time.time() + 4
    while time.time() < fim:
        time.sleep(0.3)
        outro = _dialogo_de(h, ignorar=(dlg,))
        if outro:  # "Substituir?" — o JARVIS já perguntou ao usuário antes de chegar aqui
            focar(outro)
            teclas(0x0D)
            break
        if Path(caminho).exists() and not _dialogo_de(h):
            break
    fim = time.time() + 5
    while time.time() < fim and (not Path(caminho).exists() or _dialogo_de(h)):
        time.sleep(0.2)
    if _dialogo_de(h):
        focar(_dialogo_de(h)); teclas(0x1B)  # Esc: não deixa um diálogo pendurado
    p = Path(caminho)
    if not p.exists():
        return False, f"confirmei o Salvar como, mas {p.name} não apareceu em {p.parent}"
    if time.time() - p.stat().st_mtime > 30:
        return False, f"{p.name} existe, mas não foi gravado agora"
    if texto is not None:
        disco = p.read_text("utf-8", errors="replace")
        if _limpa(disco.lstrip("﻿")) != _limpa(texto):
            return False, f"salvei {p.name}, mas o conteúdo no disco não confere com o da janela"
    return True, f"salvo e conferido: {p}"


# ---------- volume (PulseAudio/PipeWire pelo pactl; ALSA pelo amixer) ----------
def _pactl():
    return shutil.which("pactl")


def _usa_pactl():
    """PulseAudio/PipeWire respondendo? (o pactl pode estar instalado sem servidor de som rodando)"""
    return bool(_pactl()) and _run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"]) is not None


def volume():
    if _usa_pactl():
        v = _run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"]) or ""
        m = _run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"]) or ""
        pcts = [int(x) for x in re.findall(r"(\d+)%", v)]
        if pcts:
            return round(sum(pcts) / len(pcts)), m.strip().lower().endswith(("yes", "sim"))
    if not shutil.which("amixer"):
        raise RuntimeError("não consegui falar com o som do sistema (PulseAudio/PipeWire pelo pactl, ou ALSA pelo amixer)")
    s = _run(["amixer", "get", "Master"]) or ""
    pcts = re.findall(r"\[(\d+)%\]", s)
    if not pcts:
        raise RuntimeError("não achei o controle de volume Master no ALSA")
    return int(pcts[0]), "[off]" in s


def definir_volume(pct):
    pct = max(0, min(100, int(round(pct))))
    if _usa_pactl():
        _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"])
        _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{pct}%"])
    else:
        _run(["amixer", "-q", "set", "Master", f"{pct}%", "unmute"])
    time.sleep(0.05)
    return volume()[0]


def mudo(ligar):
    if _usa_pactl():
        _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if ligar else "0"])
    else:
        _run(["amixer", "-q", "set", "Master", "mute" if ligar else "unmute"])
    return volume()[1]


# ---------- mídia (MPRIS pelo playerctl: Spotify, VLC, navegadores…) ----------
STATUS = {"playing": "tocando", "paused": "pausada", "stopped": "parada"}


def midia(acao):
    """acao: pausar | continuar | proxima | anterior | estado. Devolve (ok, mensagem)."""
    if not shutil.which("playerctl"):
        return False, "falta o programa playerctl para controlar a mídia (veja o instalar-linux.sh)"
    app = _run(["playerctl", "metadata", "--format", "{{playerName}}"]) or _run(["playerctl", "-l"])
    if not app:
        return False, "nenhum aplicativo está tocando mídia agora"
    app = app.splitlines()[0].split(".")[0]
    st = lambda: STATUS.get((_run(["playerctl", "status"]) or "").lower(), "?")
    antes = st()
    if acao == "estado":
        return True, f"{app}: {antes}, “{_run(['playerctl', 'metadata', 'title']) or 'sem título'}”"
    if acao == "pausar" and antes != "tocando":
        return True, f"{app} já está {antes}"
    if acao == "continuar" and antes == "tocando":
        return True, f"{app} já está tocando"
    cmd = {"pausar": "pause", "continuar": "play", "proxima": "next", "anterior": "previous"}[acao]
    if _run(["playerctl", cmd]) is None:
        return False, f"{app} não aceitou o comando ({acao})"
    time.sleep(0.6)
    depois = st()
    if acao == "pausar" and depois != "pausada":
        return False, f"pedi para pausar o {app}, mas ele continua {depois}"
    if acao == "continuar" and depois != "tocando":
        return False, f"pedi para continuar o {app}, mas ele está {depois}"
    return True, f"{app}: {depois}"


# ---------- pastas pessoais (padrão XDG: respeita o nome no idioma do sistema) ----------
CONHECIDAS = {"Documentos": ("DOCUMENTS", "Documentos", "Documents"), "Downloads": ("DOWNLOAD", "Downloads", "Transferências"),
              "Área de Trabalho": ("DESKTOP", "Área de Trabalho", "Desktop", "Área de trabalho"),
              "Imagens": ("PICTURES", "Imagens", "Pictures"), "Músicas": ("MUSIC", "Músicas", "Música", "Music"),
              "Vídeos": ("VIDEOS", "Vídeos", "Videos")}
SINONIMOS = {"documents": "Documentos", "documento": "Documentos", "download": "Downloads", "desktop": "Área de Trabalho",
             "area de trabalho": "Área de Trabalho", "imagem": "Imagens", "fotos": "Imagens", "pictures": "Imagens",
             "musica": "Músicas", "music": "Músicas", "video": "Vídeos", "videos": "Vídeos"}


def _user_dirs():
    arq = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "user-dirs.dirs"
    out = {}
    try:
        for linha in arq.read_text("utf-8").splitlines():
            m = re.match(r'XDG_(\w+)_DIR="(.*)"', linha.strip())
            if m:
                out[m[1]] = Path(m[2].replace("$HOME", str(Path.home())))
    except OSError:
        pass
    return out


def pasta_conhecida(nome):
    import unicodedata
    sem = lambda s: "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))
    n = sem(nome.strip(" /\\"))
    chave = next((k for k in CONHECIDAS if n == sem(k)), None)
    chave = chave or next((v for k, v in SINONIMOS.items() if n == k or n.rstrip("s") == k), None)
    if not chave:
        return None
    xdg, *nomes = CONHECIDAS[chave]
    p = _user_dirs().get(xdg)
    if p and p != Path.home() and p.is_dir():
        return p
    return next((Path.home() / x for x in nomes if (Path.home() / x).is_dir()), None)


def recentes(pasta, extensao=None, n=5):
    ext = ("." + extensao.lower().lstrip(".")) if extensao else None
    arqs = [p for p in Path(pasta).rglob("*") if p.is_file() and (not ext or p.suffix.lower() == ext)]
    return sorted(arqs, key=lambda p: p.stat().st_mtime, reverse=True)[:n]


# ---------- atalho global (XGrabKey: vale em qualquer programa, como o RegisterHotKey do Windows) ----------
def atalho_global(mods, tecla, aoapertar):
    """mods: nomes ("ctrl", "alt", "shift", "win"); tecla: "j", "f9", "space"…
    Liga o atalho numa thread própria. Devolve (parar, erro): erro é texto se outro programa já usa o atalho."""
    from Xlib import X, XK, display, error
    d = display.Display()
    raiz = d.screen().root
    nome = {"espaco": "space"}.get(tecla, tecla)
    sym = XK.string_to_keysym(nome.upper() if re.fullmatch(r"f\d+", nome) else nome)
    codigo = d.keysym_to_keycode(sym) if sym else 0
    if not codigo:
        d.close()
        return None, f"tecla desconhecida “{tecla}”"
    mascara = 0
    for m in mods:
        mascara |= {"ctrl": X.ControlMask, "control": X.ControlMask, "alt": X.Mod1Mask, "shift": X.ShiftMask,
                    "win": X.Mod4Mask}[m]
    variantes = [mascara | extra for extra in (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)]  # Caps/NumLock
    falhou = []
    d.set_error_handler(lambda err, *_: falhou.append(err))
    for v in variantes:
        raiz.grab_key(codigo, v, True, X.GrabModeAsync, X.GrabModeAsync)
    d.sync()
    if falhou:
        d.close()
        return None, "o atalho já está em uso por outro programa"
    parado = threading.Event()

    def loop():
        try:
            while not parado.is_set():
                while d.pending_events():
                    ev = d.next_event()
                    if ev.type == X.KeyPress and ev.detail == codigo:
                        aoapertar()
                time.sleep(0.05)
        finally:
            for v in variantes:
                raiz.ungrab_key(codigo, v)
            d.close()
    threading.Thread(target=loop, daemon=True, name="atalho").start()
    return parado.set, None


def enviar_whatsapp_aberto(contato, texto, confirmar, verificar):
    return "No Linux não existe o WhatsApp Desktop. Diga o número com DDD que eu abro o rascunho no WhatsApp Web."


if __name__ == "__main__":
    assert _limpa("- a\r- b") == _limpa("- a\n- b")
    print("ok")
