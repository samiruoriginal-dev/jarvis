"""Fala com o complemento jarvis_blender.py dentro do Blender (127.0.0.1:9877, senha local)."""
import json, socket, subprocess, time
from pathlib import Path

PORTA = 9877
TOKEN_FILE = Path.home() / "AppData" / "Roaming" / "Jarvis" / "blender.token"
ADDON = Path(__file__).with_name("jarvis_blender.py")


class SemConexao(Exception):
    pass


def executavel():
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
        raise SemConexao("o Blender não está instalado em C:\\Program Files\\Blender Foundation")
    subprocess.Popen([exe, "--python", str(ADDON)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    fim = time.time() + espera
    while time.time() < fim:
        try:
            return enviar("cena", timeout=10)
        except (SemConexao, ValueError):
            time.sleep(1)
    raise SemConexao(f"o Blender abriu, mas o complemento não respondeu em {espera} s")
