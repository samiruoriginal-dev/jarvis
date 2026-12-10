"""Planejamento com Codex CLI; as ações são executadas pelo JARVIS."""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # só existe no Windows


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
    exe = shutil.which("codex.exe") or (shutil.which("codex") if os.name != "nt" else None)  # Linux: codex no PATH
    script = Path(os.environ.get("APPDATA", "")) / "npm/node_modules/@openai/codex/bin/codex.js"
    node = shutil.which("node.exe")
    if exe:
        return [exe]
    if node and script.is_file():
        return [node, str(script)]
    return None


def disponivel():
    return _comando() is not None


def responder(mensagens, ferramentas, api_key=""):
    comando = _comando()
    if not comando:
        raise Indisponivel("CLI ausente")
    funcoes, schema, prompt = preparar(mensagens, ferramentas)
    with tempfile.TemporaryDirectory(prefix="jarvis-") as work:
        pasta = Path(work)
        (pasta/"schema.json").write_text(json.dumps(schema),"utf8")
        env = os.environ.copy()
        chave = api_key or env.get("CODEX_API_KEY") or env.get("OPENAI_API_KEY")
        if chave:
            env["CODEX_API_KEY"] = chave
        args = comando + ["exec","--ephemeral","--ignore-user-config","--skip-git-repo-check",
                          "--sandbox","read-only","--disable","shell_tool","--disable","plugins",
                          "--output-schema","schema.json",
                          "--output-last-message","resposta.json","-"]
        try:
            proc = subprocess.run(args,input=prompt,encoding="utf8",errors="replace",capture_output=True,
                                  cwd=work,env=env,timeout=55,creationflags=NO_WINDOW)
            if proc.returncode:
                erro = proc.stderr.lower()
                if any(t in erro for t in ("401", "unauthorized", "invalid_api_key", "not logged in")):
                    raise Indisponivel("autenticação recusada. Confira a chave OpenAI ou execute codex login.")
                if any(t in erro for t in ("429", "quota", "usage limit")):
                    raise Indisponivel("limite de uso atingido. Confira a cota da conta.")
                if "os error 5" in erro and "failed to initialize" in erro:
                    raise Indisponivel("o Windows negou acesso ao iniciar o Codex. Verifique as permissões da pasta do Codex.")
                raise Indisponivel(f"falha do CLI (código {proc.returncode}). Confira a conexão e o login.")

            r = json.loads((pasta/"resposta.json").read_text("utf8"))
            return interpretar(r, funcoes)
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as e:
            raise Indisponivel("resposta indisponível") from e
