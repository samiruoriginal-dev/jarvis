"""Planejamento com Codex CLI; as ações são executadas pelo JARVIS."""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


class Indisponivel(Exception):
    pass


def preparar(mensagens, ferramentas):
    funcoes = {f["function"]["name"]: f["function"] for f in ferramentas}
    schema = {"type":"object","additionalProperties":False,"required":["texto","acao","argumentos"],
              "properties":{"texto":{"type":"string"},"acao":{"type":"string","enum":["",*funcoes]},
                            "argumentos":{"type":"string"}}}
    prompt = ("Responda em português como JARVIS. Use o diálogo e o catálogo JSON abaixo. "
              "Para conversar, use acao vazia. Para agir, escolha uma função e serialize seus argumentos "
              "como objeto JSON em argumentos. Respeite os resultados das ações já executadas.\n"
              + json.dumps([mensagens, ferramentas], ensure_ascii=False))
    return funcoes, schema, prompt


def interpretar(r, funcoes):
    if not r["acao"] and isinstance(r["texto"],str) and r["texto"].strip():
        return {"content":r["texto"]}
    spec = funcoes[r["acao"]]["parameters"]
    dados = json.loads(r["argumentos"])
    if not isinstance(dados,dict) or set(dados)-set(spec["properties"]) or set(spec.get("required",[]))-set(dados):
        raise ValueError("argumentos inválidos")
    return {"content":"","tool_calls":[{"function":{"name":r["acao"],"arguments":dados}}]}


def _comando():
    exe = shutil.which("codex.exe")
    script = Path(os.environ.get("APPDATA", "")) / "npm/node_modules/@openai/codex/bin/codex.js"
    node = shutil.which("node.exe")
    if exe:
        return [exe]
    if node and script.is_file():
        return [node, str(script)]
    return None


def disponivel():
    return _comando() is not None


def responder(mensagens, ferramentas):
    comando = _comando()
    if not comando:
        raise Indisponivel("CLI ausente")
    funcoes, schema, prompt = preparar(mensagens, ferramentas)
    with tempfile.TemporaryDirectory(prefix="jarvis-") as work:
        pasta = Path(work)
        (pasta/"schema.json").write_text(json.dumps(schema),"utf8")
        env = os.environ.copy()
        for chave in ("OPENAI_API_KEY","CODEX_API_KEY"):
            env.pop(chave,None)
        args = comando + ["exec","--ephemeral","--ignore-user-config","--skip-git-repo-check",
                          "--sandbox","read-only","--disable","shell_tool","--disable","plugins",
                          "-c",'forced_login_method="chatgpt"',"--output-schema","schema.json",
                          "--output-last-message","resposta.json","-"]
        try:
            proc = subprocess.run(args,input=prompt,encoding="utf8",errors="replace",capture_output=True,
                                  cwd=work,env=env,timeout=55,creationflags=subprocess.CREATE_NO_WINDOW)
            if proc.returncode:
                raise Indisponivel("CLI indisponível nesta sessão")
            r = json.loads((pasta/"resposta.json").read_text("utf8"))
            return interpretar(r, funcoes)
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as e:
            raise Indisponivel("resposta indisponível") from e
