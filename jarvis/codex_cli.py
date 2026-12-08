"""Adaptador do Codex CLI autenticado com o ChatGPT."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def comando():
    launcher = shutil.which("codex.exe")
    if launcher:
        return [launcher]
    script = Path(os.environ.get("APPDATA", "")) / "npm/node_modules/@openai/codex/bin/codex.js"
    node = shutil.which("node")
    if node and script.is_file():
        return [node, str(script)]
    raise RuntimeError("Codex CLI indisponível. Instale @openai/codex e use codex login.")


def conversar(mensagens, ferramentas):
    nomes = [f["function"]["name"] for f in ferramentas]
    formato = {"type":"object","additionalProperties":False,"required":["content","acao","argumentos"],
               "properties":{"content":{"type":"string"}, "acao":{"type":"string","enum":[""]+nomes},
                             "argumentos":{"type":"string"}}}
    prompt = ("Você interpreta pedidos do JARVIS em português. Leia o diálogo abaixo. "
              "Responda com content para conversa ou escolha uma única ação do catálogo em acao, "
              "com argumentos como objeto JSON serializado. Para conversa use acao vazia e argumentos '{}'. "
              "O JARVIS executa as ações. Só confirme sucesso após receber o resultado.\n"
              + json.dumps({"dialogo":mensagens,"catalogo":ferramentas},ensure_ascii=False))
    env = os.environ.copy()
    for key in ("OPENAI_API_KEY","CODEX_API_KEY"):
        env.pop(key,None)
    with tempfile.TemporaryDirectory(prefix="jarvis-codex-") as pasta:
        raiz = Path(pasta)
        schema, saida = raiz/"formato.json", raiz/"resposta.json"
        schema.write_text(json.dumps(formato),"utf8")
        args = comando()+["exec","--ignore-user-config","--ephemeral","--skip-git-repo-check",
                          "--sandbox","read-only","--disable","shell_tool","--disable","plugins",
                          "-c",'forced_login_method="chatgpt"', "--output-schema",str(schema),
                          "--output-last-message",str(saida),"-"]
        try:
            proc = subprocess.run(args,input=prompt,encoding="utf-8",errors="replace",capture_output=True,
                                  cwd=pasta,env=env,timeout=100,creationflags=subprocess.CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise RuntimeError("O Codex demorou para responder. Tente novamente.")
        if proc.returncode or not saida.is_file():
            erros = [l for l in proc.stderr.splitlines() if "error" in l.lower() or "failed" in l.lower()]
            raise RuntimeError("Codex CLI: "+ (erros[-1][:250] if erros else "verifique a conexão e o login do ChatGPT."))
        resposta = json.loads(saida.read_text("utf8"))
    nome = resposta["acao"]
    if not nome:
        return {"content":resposta["content"]}
    argumentos = json.loads(resposta["argumentos"])
    spec = next(f["function"]["parameters"] for f in ferramentas if f["function"]["name"]==nome)
    if not isinstance(argumentos,dict) or set(argumentos)-set(spec["properties"]) or set(spec.get("required",[]))-set(argumentos):
        raise ValueError("O Codex retornou argumentos inválidos.")
    return {"content":"","tool_calls":[{"function":{"name":nome,"arguments":argumentos}}]}
