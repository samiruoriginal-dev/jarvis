"""Tarefa de várias etapas sem modelo: 'os N mais recentes' por data e resumo reaproveitado na retomada (sem 2ª cópia).
Rode: python teste_etapas.py <pasta de teste>"""
import os, shutil, sys, time
home = sys.argv[1]
shutil.rmtree(home, ignore_errors=True); os.makedirs(home)
os.environ["JARVIS_HOME"] = home
import core  # noqa: E402

notas = os.path.join(home, "Projetos"); os.makedirs(notas)
for i, nome in enumerate(["SuperPulo fases", "SuperPulo bota", "SuperPulo musica"]):
    p = os.path.join(notas, nome + ".txt")
    open(p, "w", encoding="utf-8").write(f"anotação {nome}")
    os.utime(p, (time.time() - 1000 + i, time.time() - 1000 + i))  # musica é a mais nova

class UI:
    log = progress = choices = action = opened = lambda *a: None
cfg = dict(core.DEFAULT_CONFIG, usar_remoto=False, pastas=[{"caminho": notas, "remoto": False}])
a = core.Agent(cfg, UI())

r = a.t_buscar_arquivos("SuperPulo", mais_recentes=2)
assert r.index("musica") < r.index("bota") and "fases" not in r, r

chamadas = []
core.local_chat = lambda cfg, msgs, *a, **k: chamadas.append(1) or {"content": "## SuperPulo bota\nok\n## SuperPulo musica\nok"}
fontes = [os.path.join(notas, "SuperPulo musica.txt"), os.path.join(notas, "SuperPulo bota.txt")]
r1 = a.t_gerar_documento("resuma as anotações", "resumo SuperPulo", fontes)
assert "gerado e conferido" in r1, r1
r2 = a.t_gerar_documento("faz um resumo das duas", "resumo superpulo", list(reversed(fontes)))  # retomada com outras palavras
assert r2.startswith("Já estava pronto") and len(chamadas) == 1, r2
assert os.listdir(core.DRAFTS) == ["resumo SuperPulo.md"], os.listdir(core.DRAFTS)
r3 = a.t_gerar_documento("faz perguntas de prova", "prova SuperPulo", fontes)  # outro pedido, mesmas fontes: gera
assert "gerado" in r3 and len(chamadas) == 2, r3
assert "Já estava pronto" not in a.t_gerar_documento("resuma as anotações", "resumo SuperPulo", fontes, refazer=True)
print("etapas ok")
