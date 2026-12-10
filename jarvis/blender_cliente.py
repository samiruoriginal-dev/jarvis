"""Fala com o complemento jarvis_blender.py dentro do Blender (127.0.0.1:9877, senha local)."""
import json, os, shutil, socket, subprocess, time
from pathlib import Path

PORTA = 9877
TOKEN_FILE = (Path.home() / "AppData" / "Roaming" / "Jarvis" if os.name == "nt" else  # Linux: ~/.config/jarvis
              Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "jarvis") / "blender.token"
ADDON = Path(__file__).with_name("jarvis_blender.py")


class SemConexao(Exception):
    pass


def executavel():
    if os.name != "nt":  # Linux: blender no PATH (apt, snap) ou o .tar.xz oficial descompactado em ~/blender*
        soltos = sorted(Path.home().glob("blender*/blender"))
        return shutil.which("blender") or (str(soltos[-1]) if soltos else None)
    achados = sorted(Path(r"C:\Program Files\Blender Foundation").glob("Blender*/blender.exe"))
    return str(achados[-1]) if achados else None


def enviar(acao, params=None, timeout=120):
    try:
        senha = TOKEN_FILE.read_text("utf-8").strip()
        s = socket.create_connection(("127.0.0.1", PORTA), timeout=3)
    except OSError as e:
        raise SemConexao(str(e))
    with s:
        s.settimeout(timeout)
        s.sendall((json.dumps({"senha": senha, "acao": acao, "params": params or {}}) + "\n").encode())
        dados = b""
        while not dados.endswith(b"\n"):
            parte = s.recv(65536)
            if not parte:
                break
            dados += parte
    r = json.loads(dados or b"{}")
    if "erro" in r:
        raise ValueError(r["erro"])
    return r.get("ok")


def abrir(espera=60):
    """Abre o Blender com o complemento ligado só nesta sessão (não mexe nas preferências)."""
    exe = executavel()
    if not exe:
        raise SemConexao("o Blender não está instalado em C:\\Program Files\\Blender Foundation" if os.name == "nt"
                         else "não achei o Blender (instale com o gerenciador de pacotes ou ponha o comando blender no PATH)")
    subprocess.Popen([exe, "--python", str(ADDON)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    fim = time.time() + espera
    while time.time() < fim:
        try:
            return enviar("cena", timeout=10)
        except (SemConexao, ValueError):
            time.sleep(1)
    raise SemConexao(f"o Blender abriu, mas o complemento não respondeu em {espera} s")
