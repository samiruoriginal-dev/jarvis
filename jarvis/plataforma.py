"""O que muda entre Windows e Linux, num lugar só.

No Windows nada muda: os mesmos caminhos, os.startfile e o Gerenciador de Credenciais de sempre.
No Linux (sessão X11): pastas do padrão XDG, xdg-open, atalhos .desktop e o chaveiro do sistema (Secret Service).
Importar este módulo também faz o `import pc` dos outros módulos usar o pc_linux.py no Linux."""
import json, os, re, shlex, shutil, subprocess, sys
from pathlib import Path

WINDOWS = sys.platform == "win32"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # só existe no Windows; no Linux vale 0 (nenhuma flag)

if not WINDOWS:
    import pc_linux
    sys.modules.setdefault("pc", pc_linux)  # todo `import pc` passa a ser o pc_linux (o pc.py do Windows fica intacto)


# ---------- pastas do JARVIS ----------
def _xdg(var, padrao):
    return Path(os.environ.get(var) or Path.home() / padrao)


def pasta_config():
    """Config, log, memória e lembretes. Windows: %APPDATA%\\Jarvis. Linux: ~/.config/jarvis."""
    if WINDOWS:
        return Path(os.environ.get("APPDATA", Path.home())) / "Jarvis"
    return _xdg("XDG_CONFIG_HOME", ".config") / "jarvis"


def pasta_dados():
    """Rascunhos e vozes. Windows: %LOCALAPPDATA%\\Jarvis. Linux: ~/.local/share/jarvis."""
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Jarvis"
    return _xdg("XDG_DATA_HOME", ".local/share") / "jarvis"


# ---------- abrir arquivos, pastas e endereços ----------
def abrir(alvo):
    """Abre com o programa padrão. Windows: os.startfile (igual a antes). Linux: xdg-open."""
    if WINDOWS:
        return os.startfile(alvo)
    exe = shutil.which("xdg-open") or shutil.which("gio")
    if not exe:
        raise OSError("não achei o xdg-open para abrir arquivos (instale o pacote xdg-utils)")
    args = [exe, str(alvo)] if exe.endswith("xdg-open") else [exe, "open", str(alvo)]
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


# ---------- programas (Linux: atalhos .desktop) ----------
PASTAS_APPS = [Path.home() / ".local/share/applications", Path("/usr/local/share/applications"),
               Path("/usr/share/applications"), Path("/var/lib/flatpak/exports/share/applications"),
               Path.home() / ".local/share/flatpak/exports/share/applications",
               Path("/var/lib/snapd/desktop/applications")]

# Nome falado → programas equivalentes no Linux, na ordem de preferência (o primeiro instalado vence).
EQUIVALENTES = {
    "bloco de notas": ["gnome-text-editor", "gedit", "mousepad", "kate", "kwrite", "xed", "pluma", "featherpad", "leafpad"],
    "notepad": ["gnome-text-editor", "gedit", "mousepad", "kate", "kwrite", "xed", "pluma", "featherpad", "leafpad"],
    "calculadora": ["gnome-calculator", "kcalc", "galculator", "qalculate-gtk", "mate-calc", "xcalc"],
    "explorador": ["nautilus", "dolphin", "thunar", "nemo", "caja", "pcmanfm"],
    "explorador de arquivos": ["nautilus", "dolphin", "thunar", "nemo", "caja", "pcmanfm"],
    "gerenciador de arquivos": ["nautilus", "dolphin", "thunar", "nemo", "caja", "pcmanfm"],
    "terminal": ["gnome-terminal", "konsole", "xfce4-terminal", "mate-terminal", "tilix", "xterm", "x-terminal-emulator"],
    "prompt de comando": ["gnome-terminal", "konsole", "xfce4-terminal", "mate-terminal", "xterm", "x-terminal-emulator"],
    "configuracoes": ["gnome-control-center", "systemsettings", "xfce4-settings-manager", "cinnamon-settings"],
    "gerenciador de tarefas": ["gnome-system-monitor", "plasma-systemmonitor", "ksysguard", "xfce4-taskmanager"],
    "paint": ["pinta", "kolourpaint", "drawing", "gimp"],
}


def ler_desktop(p):
    """Campos úteis de um .desktop: nomes (em pt e padrão), Exec e se deve aparecer."""
    campos, secao = {}, None
    try:
        linhas = Path(p).read_text("utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for linha in linhas:
        linha = linha.strip()
        if linha.startswith("["):
            secao = linha
            continue
        if secao != "[Desktop Entry]" or "=" not in linha:
            continue
        k, v = linha.split("=", 1)
        campos.setdefault(k.strip(), v.strip())
    if campos.get("Type", "Application") != "Application" or not campos.get("Exec"):
        return None
    if campos.get("NoDisplay", "").lower() == "true" or campos.get("Hidden", "").lower() == "true":
        return None
    nomes = [campos.get(k) for k in ("Name[pt_BR]", "Name[pt]", "Name", "GenericName[pt_BR]", "GenericName") if campos.get(k)]
    return {"nomes": list(dict.fromkeys(nomes)), "exec": campos["Exec"], "arquivo": str(p),
            "keywords": campos.get("Keywords[pt_BR]", "") + ";" + campos.get("Keywords", "")}


def desktops():
    vistos, out = set(), []
    for pasta in PASTAS_APPS:
        for p in sorted(pasta.glob("*.desktop")) if pasta.is_dir() else []:
            if p.name in vistos:  # o do usuário (~/.local) tem prioridade sobre o do sistema
                continue
            vistos.add(p.name)
            d = ler_desktop(p)
            if d:
                out.append(d)
    return out


def comando_exec(exec_linha):
    """Exec=“mousepad %U” → ["mousepad"] (tira os códigos de campo do padrão .desktop)."""
    partes = [a for a in shlex.split(exec_linha) if not re.fullmatch(r"%[a-zA-Z]", a)]
    if partes and partes[0] == "env":  # Exec=env VAR=1 programa
        partes = partes[1:]
        while partes and "=" in partes[0]:
            partes = partes[1:]
    return partes


def exe_do_programa(alvo):
    """Nome do executável de um alvo (.desktop ou caminho), para achar a janela pelo processo."""
    if not alvo:
        return None
    if alvo.endswith(".desktop"):
        d = ler_desktop(alvo)
        cmd = comando_exec(d["exec"]) if d else []
        if not cmd:
            return None
        if Path(cmd[0]).name in ("flatpak", "snap"):
            return None  # o processo real tem outro nome
        return Path(cmd[0]).name.lower()
    return Path(alvo).name.lower()


def lancar(alvo):
    """Abre um programa achado por achar_programa (arquivo .desktop ou executável)."""
    if alvo.endswith(".desktop"):
        d = ler_desktop(alvo)
        cmd = comando_exec(d["exec"]) if d else []
        if not cmd:
            raise OSError(f"o atalho {Path(alvo).name} não tem um comando válido")
    else:
        cmd = [alvo]
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, cwd=str(Path.home()))


def achar_programa(nome, norm, tokens, parecido):
    """Linux: (alvo, nome bonito) ou (None, None). norm/tokens/parecido vêm do core (mesma regra do Windows)."""
    n = norm(nome).strip(" .!?")
    lista = desktops()
    for exe in EQUIVALENTES.get(n, []):  # "bloco de notas" → o editor de texto instalado
        # o atalho principal do programa, não os extras (ex.: “mousepad --preferences”, “Configurações do Editor”)
        cands = sorted((d for d in lista if exe_do_programa(d["arquivo"]) == exe),
                       key=lambda d: (len(comando_exec(d["exec"])) > 1, Path(d["arquivo"]).stem.split(".")[-1] != exe))
        if cands:
            return cands[0]["arquivo"], cands[0]["nomes"][0]
        caminho = shutil.which(exe)
        if caminho:
            return caminho, exe
    want = tokens(nome) or [n]
    exato = aproximado = None
    for d in lista:
        for rotulo in d["nomes"]:
            r = norm(rotulo)
            if r == n:
                exato = exato or (d["arquivo"], d["nomes"][0])
            palavras = r.split() + [norm(k) for k in d["keywords"].split(";") if k]
            if not aproximado and all(t in palavras or parecido(t, palavras) for t in want):
                aproximado = (d["arquivo"], d["nomes"][0])
    if exato or aproximado:
        return exato or aproximado
    caminho = shutil.which(n.replace(" ", "-")) or shutil.which(n.replace(" ", ""))  # "blender", "code"…
    return (caminho, nome) if caminho else (None, None)


# ---------- chaves (Linux: chaveiro do sistema) ----------
def _arquivo_reserva():
    return pasta_config() / "chaves.json"


def set_key(valor, alvo):
    """Guarda a chave no chaveiro (Secret Service, via secret-tool). Sem chaveiro: arquivo 0600 em ~/.config/jarvis.
    valor vazio apaga a chave (do chaveiro e da reserva)."""
    if shutil.which("secret-tool"):
        try:
            if not valor:
                subprocess.run(["secret-tool", "clear", "servico", "jarvis", "alvo", alvo], capture_output=True, timeout=10)
            else:
                r = subprocess.run(["secret-tool", "store", "--label", alvo, "servico", "jarvis", "alvo", alvo],
                                   input=valor.encode("utf-8"), capture_output=True, timeout=15)
                if r.returncode == 0:
                    if alvo in _ler_reserva():
                        _gravar_reserva({k: v for k, v in _ler_reserva().items() if k != alvo})
                    return
        except (OSError, subprocess.TimeoutExpired):
            pass  # chaveiro travado ou ausente: usa a reserva
    dados = _ler_reserva()
    if valor:
        dados[alvo] = valor
    else:
        dados.pop(alvo, None)
    _gravar_reserva(dados)


def _gravar_reserva(dados):
    arq = _arquivo_reserva()
    arq.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(arq, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(dados, f)
    os.chmod(arq, 0o600)


def _ler_reserva():
    try:
        return json.loads(_arquivo_reserva().read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def get_key(alvo):
    if shutil.which("secret-tool"):
        try:
            r = subprocess.run(["secret-tool", "lookup", "servico", "jarvis", "alvo", alvo], capture_output=True, timeout=10)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.decode("utf-8").strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    return _ler_reserva().get(alvo, "")
