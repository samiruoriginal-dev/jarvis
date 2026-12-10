"""WhatsApp Web num perfil dedicado do Edge, controlado por CDP (whatsapp.mjs).

Alternativa ao WhatsApp Desktop (whatsapp_desktop.py), ainda não ligada ao fluxo principal.
Diferença para o segundo plano: os cliques são dentro da página, sem clique/teclado do Windows,
então — depois de vinculado — a janela não precisa vir para a frente. Por isso:
- se a aba do WhatsApp Web já estiver aberta nesse perfil, ela é reaproveitada e o Edge NÃO é
  relançado (relançar poderia trazer a janela para a frente);
- segundo_plano=True (opt-in, desligado por padrão) abre o Edge minimizado. Não é modo
  invisível/headless: a janela existe na barra de tarefas, e o primeiro vínculo pelo QR
  precisa ser feito com a janela visível (segundo_plano=False).
Confirmação explícita antes do envio e conferência depois continuam obrigatórias, e nada é
repetido sozinho: se a etapa de envio estourar o tempo, o resultado é tratado como incerto.
Chame um envio por vez (a trava abaixo serializa; a fila de tarefas.py, tipo "exclusiva",
também serve). Automação não oficial do WhatsApp Web pode quebrar com mudanças da página e
tem risco de restrição da conta — decisão de usar é do usuário, não padrão do JARVIS."""
import json
import os
import subprocess
import threading
import urllib.parse
import urllib.request
from pathlib import Path

_TRAVA = threading.Lock()  # um envio por vez neste perfil: nada de duas conversas ao mesmo tempo


def comando_edge(edge, perfil, segundo_plano=False):
    """Comando do Edge dedicado. Minimizado só quando pedido explicitamente."""
    comando = [str(edge), f"--user-data-dir={perfil}", "--remote-debugging-port=0", "--no-first-run"]
    if segundo_plano:
        comando.append("--start-minimized")
    comando.append("--app=https://web.whatsapp.com/")
    return comando


def _aba_whatsapp_aberta(perfil):
    """True se o Edge desse perfil já está de pé com a aba do WhatsApp Web (via CDP local).

    Arquivo velho de uma sessão encerrada, porta inválida ou aba de outro site: False,
    e aí o Edge é lançado normalmente."""
    try:
        porta = int((perfil / "DevToolsActivePort").read_text(encoding="utf-8").splitlines()[0])
        if not 1 <= porta <= 65535:
            return False
        with urllib.request.urlopen(f"http://127.0.0.1:{porta}/json/list", timeout=1) as resp:
            abas = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return False
    for aba in abas if isinstance(abas, list) else []:
        if not isinstance(aba, dict) or aba.get("type") != "page":
            continue
        url = urllib.parse.urlsplit(aba.get("url") or "")
        if url.scheme == "https" and url.netloc == "web.whatsapp.com":
            return True
    return False


def enviar(pasta, contato, texto, confirmar, verificar, segundo_plano=False):
    with _TRAVA:
        return _enviar(pasta, contato, texto, confirmar, verificar, segundo_plano)


def _enviar(pasta, contato, texto, confirmar, verificar, segundo_plano):
    perfil = pasta / "WhatsAppWeb"
    base = os.environ.get("ProgramFiles(x86)")
    edge = Path(base) / "Microsoft/Edge/Application/msedge.exe" if base else None
    if edge is None or not edge.is_file():
        return "Não encontrei o Microsoft Edge para abrir o WhatsApp Web."
    perfil.mkdir(parents=True, exist_ok=True)
    verificar()
    if not _aba_whatsapp_aberta(perfil):  # já aberta: não relança, não traz para a frente
        subprocess.Popen(comando_edge(edge, perfil, segundo_plano))

    def etapa(acao, aba=None):
        verificar()
        proc = subprocess.run(["node", str(Path(__file__).with_name("whatsapp.mjs"))],
                              input=json.dumps(dict(acao=acao, perfil=str(perfil), contato=contato,
                                                    texto=texto, aba=aba)), capture_output=True,
                              encoding="utf-8", timeout=75,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode:
            raise RuntimeError(proc.stderr.strip() or "Falha ao controlar o WhatsApp Web.")
        return json.loads(proc.stdout)

    try:
        pronto = etapa("preparar")  # acha a conversa única, escreve e relê o rascunho; não envia
    except subprocess.TimeoutExpired:
        return "Parei antes de enviar: o WhatsApp Web demorou demais para preparar. O texto pode ter ficado no campo."
    except OSError:
        return "Não enviei: não consegui executar o controlador do WhatsApp Web (Node)."
    if not pronto.get("ok"):
        return pronto["msg"]
    if not confirmar(f"Rascunho conferido no WhatsApp de {contato}: {texto}. Enviar?"):
        return "Envio cancelado. O texto ficou no campo de mensagem."
    try:
        return etapa("enviar", pronto["aba"])["msg"]  # um clique e conferência da mensagem na conversa
    except subprocess.TimeoutExpired:
        # o clique pode ter acontecido: nunca repetir sem conferir a conversa antes
        return ("O envio pode ter acontecido, mas não consegui conferir o resultado no WhatsApp Web. "
                "Não vou tentar de novo sozinho: confira a conversa.")
    except OSError:
        return "Não enviei: não consegui executar o controlador do WhatsApp Web (Node)."
