"""Regressão da fila em segundo plano e do caminho WhatsApp Web sem focar janela (tudo simulado).

Nada aqui abre Edge/WhatsApp de verdade: subprocess e a consulta CDP são substituídos.
Rode: python teste_tarefas.py"""
import json
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import tarefas
import whatsapp_web


def espera(condicao, limite=5.0):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if condicao():
            return True
        time.sleep(0.01)
    return False


def main():
    # 1) tarefa de fundo conclui, avisa uma vez e resume sem expor o resultado
    avisos = []
    fila = tarefas.FilaTarefas(ao_terminar=avisos.append)
    t = fila.enfileirar("pesquisar anotações", lambda tarefa: "achou 3")
    assert t.aguardar(5) == "concluida" and t.resultado == "achou 3"
    assert avisos == [t] and t.resumo() == "“pesquisar anotações”: concluída."
    assert fila.cancelar(t) is False  # já terminou
    fila.fechar()

    # 2) cancelar aguardando: nunca roda; cancelar executando: para no verificar()
    fila = tarefas.FilaTarefas()
    libera, rodou = threading.Event(), []
    primeira = fila.enfileirar("longa", lambda tarefa: (libera.wait(5), tarefa.verificar(), "fim")[2])
    assert espera(lambda: primeira.estado == "executando")
    segunda = fila.enfileirar("não deve rodar", lambda tarefa: rodou.append(1))
    assert fila.cancelar(segunda) and segunda.aguardar(5) == "cancelada" and not rodou
    assert fila.cancelar(primeira)
    libera.set()
    assert primeira.aguardar(5) == "cancelada"
    fila.fechar()

    # 3) ponto sem retorno: depois dele não cancela; antes dele, cancelamento impede a ação
    fila = tarefas.FilaTarefas()
    clicou = []
    def envia(tarefa):
        if not tarefa.marcar_sem_retorno():
            raise tarefas.Cancelada()
        clicou.append(1)
        time.sleep(0.2)
        return "confirmado"
    t = fila.enfileirar("enviar mensagem", envia, tipo="exclusiva", chave="envio-1")
    assert espera(lambda: bool(clicou))
    assert fila.cancelar(t) is False and t.aguardar(5) == "concluida" and t.resultado == "confirmado"

    libera = threading.Event()
    def nem_clica(tarefa):
        libera.wait(5)
        if not tarefa.marcar_sem_retorno():
            raise tarefas.Cancelada()
        clicou.append(2)
    t = fila.enfileirar("enviar outra", nem_clica, tipo="exclusiva")
    assert espera(lambda: t.estado == "executando")
    assert fila.cancelar(t)
    libera.set()
    assert t.aguardar(5) == "cancelada" and clicou == [1]
    fila.fechar()

    # 4) chave igual ainda ativa não duplica (fala/clique repetidos); depois de terminar, pode
    fila = tarefas.FilaTarefas()
    libera, vezes = threading.Event(), []
    def uma_vez(tarefa):
        vezes.append(1)
        libera.wait(5)
    a = fila.enfileirar("enviar mensagem", uma_vez, tipo="exclusiva", chave="mesmo-pedido")
    b = fila.enfileirar("enviar mensagem", uma_vez, tipo="exclusiva", chave="mesmo-pedido")
    assert a is b
    libera.set()
    assert a.aguardar(5) == "concluida" and vezes == [1]
    c = fila.enfileirar("enviar mensagem", lambda tarefa: "de novo", tipo="exclusiva", chave="mesmo-pedido")
    assert c is not a and c.aguardar(5) == "concluida"
    fila.fechar()

    # 5) incerta e falha não são repetidas sozinhas
    fila = tarefas.FilaTarefas()
    tentativas = []
    def incerto(tarefa):
        tentativas.append(1)
        tarefa.marcar_sem_retorno()
        raise tarefas.Incerta("clique feito, conversa não conferida")
    t = fila.enfileirar("enviar mensagem", incerto, tipo="exclusiva")
    assert t.aguardar(5) == "incerta" and tentativas == [1] and "incerto" in t.resumo()
    t = fila.enfileirar("quebra", lambda tarefa: 1 / 0)
    assert t.aguardar(5) == "falhou" and t.erro
    fila.fechar()

    # 6) exclusivas nunca juntas, mesmo com 2 trabalhadores; fundo pode andar ao lado
    fila = tarefas.FilaTarefas(trabalhadores=2)
    dentro, maximo, libera = [], [], threading.Event()
    def exclusiva(tarefa):
        dentro.append(1)
        maximo.append(len(dentro))
        libera.wait(5)
        dentro.pop()
    e1 = fila.enfileirar("whatsapp 1", exclusiva, tipo="exclusiva")
    e2 = fila.enfileirar("whatsapp 2", exclusiva, tipo="exclusiva")
    fundo = fila.enfileirar("pesquisa", lambda tarefa: "ok")
    assert fundo.aguardar(5) == "concluida"  # não esperou as exclusivas
    time.sleep(0.2)
    assert maximo == [1], maximo
    libera.set()
    assert e1.aguardar(5) == e2.aguardar(5) == "concluida" and maximo == [1, 1]
    fila.fechar()

    # 7) fila cheia e fechada recusam sem rodar nada a mais
    fila = tarefas.FilaTarefas(max_pendentes=1)
    libera = threading.Event()
    ocupada = fila.enfileirar("longa", lambda tarefa: libera.wait(5))
    assert espera(lambda: ocupada.estado == "executando")
    pendente = fila.enfileirar("pendente", lambda tarefa: "x")
    try:
        fila.enfileirar("excesso", lambda tarefa: "x")
        raise AssertionError("aceitou além do limite")
    except tarefas.FilaCheia:
        pass
    fila.fechar()
    assert pendente.aguardar(5) == "cancelada"
    try:
        fila.enfileirar("tarde demais", lambda tarefa: "x")
        raise AssertionError("aceitou depois de fechar")
    except tarefas.FilaFechada:
        pass
    libera.set()
    assert ocupada.aguardar(5) == "concluida"

    # ---------- WhatsApp Web: comando e aba já aberta ----------
    perfil = Path("/perfil")
    assert "--start-minimized" not in whatsapp_web.comando_edge("msedge.exe", perfil)
    assert "--start-minimized" in whatsapp_web.comando_edge("msedge.exe", perfil, segundo_plano=True)

    with tempfile.TemporaryDirectory() as tmp:
        perfil = Path(tmp)
        assert whatsapp_web._aba_whatsapp_aberta(perfil) is False  # sem arquivo: lança normalmente
        (perfil / "DevToolsActivePort").write_text("99999\n/devtools/browser/x\n", encoding="utf-8")
        assert whatsapp_web._aba_whatsapp_aberta(perfil) is False  # porta inválida
        (perfil / "DevToolsActivePort").write_text("9222\n/devtools/browser/x\n", encoding="utf-8")
        original = whatsapp_web.urllib.request.urlopen
        try:
            class Resposta:
                def __init__(self, abas): self.abas = abas
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def read(self): return json.dumps(self.abas).encode()
            whatsapp_web.urllib.request.urlopen = lambda url, timeout: Resposta(
                [{"type": "page", "url": "https://web.whatsapp.com/"}])
            assert whatsapp_web._aba_whatsapp_aberta(perfil) is True
            whatsapp_web.urllib.request.urlopen = lambda url, timeout: Resposta(
                [{"type": "page", "url": "https://web.whatsapp.com.evil.example/"}])
            assert whatsapp_web._aba_whatsapp_aberta(perfil) is False  # origem parecida não vale
            def sem_resposta(url, timeout): raise OSError("sessão encerrada")
            whatsapp_web.urllib.request.urlopen = sem_resposta
            assert whatsapp_web._aba_whatsapp_aberta(perfil) is False  # arquivo velho: lança de novo
        finally:
            whatsapp_web.urllib.request.urlopen = original

    # ---------- WhatsApp Web: envio simulado (confirmação, reaproveitamento, incerto) ----------
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        edge = base / "Microsoft/Edge/Application/msedge.exe"
        edge.parent.mkdir(parents=True)
        edge.write_text("", encoding="utf-8")
        pasta = base / "dados"
        pasta.mkdir()
        lancamentos, etapas = [], []

        class Proc:
            def __init__(self, saida): self.returncode, self.stdout, self.stderr = 0, json.dumps(saida), ""

        def run_falso(cmd, input, **kw):
            pedido = json.loads(input)
            etapas.append(pedido["acao"])
            if pedido["acao"] == "preparar":
                return Proc({"ok": True, "aba": "aba-1"})
            return Proc({"msg": "A mensagem apareceu entre as enviadas para Dakota."})

        env_original = os.environ.get("ProgramFiles(x86)")
        popen_original, run_original = whatsapp_web.subprocess.Popen, whatsapp_web.subprocess.run
        aberta_original = whatsapp_web._aba_whatsapp_aberta
        os.environ["ProgramFiles(x86)"] = str(base)
        whatsapp_web.subprocess.Popen = lambda cmd: lancamentos.append(cmd)
        whatsapp_web.subprocess.run = run_falso
        try:
            # aba já aberta: não relança o Edge (não traz janela à frente) e só envia após confirmar
            whatsapp_web._aba_whatsapp_aberta = lambda perfil: True
            r = whatsapp_web.enviar(pasta, "Dakota", "oi", lambda pergunta: True, lambda: None,
                                    segundo_plano=True)
            assert "apareceu" in r and not lancamentos and etapas == ["preparar", "enviar"], (r, etapas)

            # sem confirmação: prepara o rascunho, mas a etapa de envio nem é chamada
            etapas.clear()
            r = whatsapp_web.enviar(pasta, "Dakota", "oi", lambda pergunta: False, lambda: None)
            assert r.startswith("Envio cancelado") and etapas == ["preparar"], (r, etapas)

            # aba fechada + segundo plano: lança minimizado, uma vez
            whatsapp_web._aba_whatsapp_aberta = lambda perfil: False
            etapas.clear()
            whatsapp_web.enviar(pasta, "Dakota", "oi", lambda pergunta: True, lambda: None,
                                segundo_plano=True)
            assert len(lancamentos) == 1 and "--start-minimized" in lancamentos[0], lancamentos

            # aba fechada sem opt-in: comportamento antigo, janela visível
            lancamentos.clear()
            whatsapp_web.enviar(pasta, "Dakota", "oi", lambda pergunta: True, lambda: None)
            assert len(lancamentos) == 1 and "--start-minimized" not in lancamentos[0], lancamentos

            # tempo esgotado na etapa de envio: incerto, sem repetir a etapa
            whatsapp_web._aba_whatsapp_aberta = lambda perfil: True
            etapas.clear()
            def run_timeout(cmd, input, **kw):
                pedido = json.loads(input)
                etapas.append(pedido["acao"])
                if pedido["acao"] == "preparar":
                    return Proc({"ok": True, "aba": "aba-1"})
                raise subprocess.TimeoutExpired(cmd, 75)
            whatsapp_web.subprocess.run = run_timeout
            r = whatsapp_web.enviar(pasta, "Dakota", "oi", lambda pergunta: True, lambda: None)
            assert "pode ter acontecido" in r and etapas == ["preparar", "enviar"], (r, etapas)
        finally:
            whatsapp_web.subprocess.Popen, whatsapp_web.subprocess.run = popen_original, run_original
            whatsapp_web._aba_whatsapp_aberta = aberta_original
            if env_original is None:
                os.environ.pop("ProgramFiles(x86)", None)
            else:
                os.environ["ProgramFiles(x86)"] = env_original

    print("tarefas ok")


if __name__ == "__main__":
    main()
