import os
import subprocess
import json
from pathlib import Path


def enviar(pasta, contato, texto, confirmar, verificar):
    perfil = pasta / "WhatsAppWeb"
    edge = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft/Edge/Application/msedge.exe"
    if not edge.is_file():
        return "Não encontrei o Microsoft Edge para abrir o WhatsApp Web."
    perfil.mkdir(parents=True, exist_ok=True)
    verificar()
    subprocess.Popen([str(edge), f"--user-data-dir={perfil}", "--remote-debugging-port=0",
                      "--no-first-run", "--app=https://web.whatsapp.com/"])
    def etapa(acao, aba=None):
        verificar()
        proc = subprocess.run(["node", str(Path(__file__).with_name("whatsapp.mjs"))],
                              input=json.dumps(dict(acao=acao, perfil=str(perfil), contato=contato,
                                                    texto=texto, aba=aba)), capture_output=True,
                              encoding="utf-8", timeout=75, creationflags=subprocess.CREATE_NO_WINDOW)
        if proc.returncode:
            raise RuntimeError(proc.stderr.strip() or "Falha ao controlar o WhatsApp Web.")
        return json.loads(proc.stdout)
    pronto = etapa("preparar")
    if not pronto.get("ok"):
        return pronto["msg"]
    if not confirmar(f"Rascunho conferido no WhatsApp de {contato}: {texto}. Enviar?"):
        return "Envio cancelado. O texto ficou no campo de mensagem."
    return etapa("enviar", pronto["aba"])["msg"]
