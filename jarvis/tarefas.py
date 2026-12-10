"""Fila de tarefas em segundo plano, sem interface gráfica e sem repetir nada sozinha.

Três níveis que não devem ser confundidos:
- "fundo": trabalho sem janela nem foco (pesquisa, arquivo, modelo). Pode rodar com o JARVIS
  minimizado ou na bandeja e, se houver mais de um trabalhador, em paralelo com outra tarefa.
- "exclusiva": automação que mexe numa janela (ex.: WhatsApp). Nunca roda ao mesmo tempo que
  outra exclusiva, mesmo com vários trabalhadores — mas ainda pode roubar o foco; a fila não
  transforma automação de janela em envio invisível.
- Envio realmente sem trazer janela à frente depende do canal (ex.: WhatsApp Web já aberto num
  perfil dedicado, controlado por CDP), não desta fila.

Regras de segurança: nenhuma tarefa é repetida automaticamente; cancelar é cooperativo (a
função precisa chamar tarefa.verificar() nos pontos seguros); depois de
tarefa.marcar_sem_retorno() — ex.: o clique em Enviar — cancelar não finge que desfez, e um
resultado que não pôde ser conferido deve levantar Incerta em vez de tentar de novo.
A descrição é para mostrar/falar: não ponha nela texto de mensagem nem outro conteúdo privado.
"""
import queue
import threading
import time

TIPOS = ("fundo", "exclusiva")
ESTADOS = ("aguardando", "executando", "concluida", "falhou", "cancelada", "incerta")
_FINAIS = frozenset(ESTADOS[2:])


class Cancelada(Exception):
    """A tarefa parou num ponto seguro, antes da ação que não daria para desfazer."""


class Incerta(Exception):
    """A ação irreversível pode ter acontecido, mas o resultado não pôde ser conferido."""


class FilaCheia(RuntimeError):
    pass


class FilaFechada(RuntimeError):
    pass


class Tarefa:
    def __init__(self, numero, descricao, funcao, tipo, chave):
        self.id, self.descricao, self.tipo, self.chave = numero, descricao, tipo, chave
        self.estado, self.resultado, self.erro = "aguardando", None, ""
        self.criada_em, self.iniciada_em, self.terminada_em = time.monotonic(), None, None
        self._funcao = funcao
        self._trava = threading.Lock()
        self._cancelar = threading.Event()
        self._pronta = threading.Event()
        self._sem_retorno = False
        self._notificada = False

    @property
    def ativa(self):
        return self.estado not in _FINAIS

    @property
    def sem_retorno(self):
        with self._trava:
            return self._sem_retorno

    def verificar(self):
        """Chame antes de cada etapa que ainda pode ser abandonada sem efeito colateral."""
        if self._cancelar.is_set() and not self.sem_retorno:
            raise Cancelada("cancelada antes de concluir")

    def marcar_sem_retorno(self):
        """Marca o ponto irreversível (ex.: logo antes do clique em Enviar).

        Devolve False se o cancelamento chegou antes: nesse caso NÃO faça a ação.
        Devolve True se pode seguir; a partir daí cancelar() devolve False."""
        with self._trava:
            if self._cancelar.is_set():
                return False
            self._sem_retorno = True
            return True

    def aguardar(self, timeout=None):
        self._pronta.wait(timeout)
        return self.estado

    def resumo(self):
        rotulo = {"aguardando": "aguardando na fila", "executando": "executando",
                  "concluida": "concluída", "cancelada": "cancelada",
                  "falhou": f"falhou ({self.erro})" if self.erro else "falhou",
                  "incerta": "resultado incerto — confira antes de repetir"}[self.estado]
        return f"“{self.descricao}”: {rotulo}."


class FilaTarefas:
    """Trabalhadores daemon em duas filas separadas: `trabalhadores` para tarefas de fundo
    (padrão 1, serial entre si) e sempre 1 para exclusivas. Assim uma automação de janela
    aguardando não bloqueia pesquisa/arquivo, e vice-versa; a ordem de chegada só vale
    dentro de cada tipo.

    ao_terminar(tarefa) é chamado uma única vez por tarefa, fora das travas, na thread do
    trabalhador (ou na de quem cancelou uma tarefa ainda aguardando): quem usa interface
    gráfica deve só enfileirar o aviso para a thread principal, nunca mexer nela direto."""

    def __init__(self, trabalhadores=1, max_pendentes=20, ao_terminar=None):
        if trabalhadores < 1 or max_pendentes < 1:
            raise ValueError("trabalhadores e max_pendentes precisam ser pelo menos 1")
        self.max_pendentes, self.ao_terminar = max_pendentes, ao_terminar
        self._trabalhadores = trabalhadores
        self._filas = {"fundo": queue.Queue(), "exclusiva": queue.Queue()}
        self._trava = threading.Lock()
        self._tarefas = []
        self._proximo_id = 0
        self._fechada = False
        for i in range(trabalhadores):
            threading.Thread(target=self._trabalhador, args=("fundo",), daemon=True,
                             name=f"tarefa-fundo-{i + 1}").start()
        threading.Thread(target=self._trabalhador, args=("exclusiva",), daemon=True,
                         name="tarefa-exclusiva").start()

    def enfileirar(self, descricao, funcao, tipo="fundo", chave=None):
        """Agenda funcao(tarefa) e devolve a Tarefa sem esperar.

        Com `chave`, um pedido igual ainda ativo devolve a tarefa existente em vez de
        enfileirar duplicado (proteção contra clique/fala repetidos); depois que ela
        termina, a mesma chave pode ser usada de novo."""
        descricao = (descricao or "").strip()
        if not descricao or not callable(funcao) or tipo not in TIPOS:
            raise ValueError("descrição, função e tipo ('fundo' ou 'exclusiva') são obrigatórios")
        with self._trava:
            if self._fechada:
                raise FilaFechada("a fila de tarefas já foi fechada")
            if chave is not None:
                existente = next((t for t in self._tarefas if t.chave == chave and t.ativa), None)
                if existente is not None:
                    return existente
            if sum(1 for t in self._tarefas if t.estado == "aguardando") >= self.max_pendentes:
                raise FilaCheia(f"já há {self.max_pendentes} tarefas aguardando")
            self._proximo_id += 1
            tarefa = Tarefa(self._proximo_id, descricao, funcao, tipo, chave)
            self._tarefas.append(tarefa)
            prontas = [t for t in self._tarefas if not t.ativa]
            for velha in prontas[:-50]:  # guarda só as 50 últimas terminadas, para consulta
                self._tarefas.remove(velha)
        self._filas[tipo].put(tarefa)
        return tarefa

    def listar(self):
        with self._trava:
            return list(self._tarefas)

    def cancelar(self, tarefa):
        """Cancela se ainda der: aguardando nunca roda; executando para no próximo
        verificar(). Devolve False se já terminou ou já passou do ponto sem retorno."""
        with tarefa._trava:
            if not tarefa.ativa or tarefa._sem_retorno:
                return False
            tarefa._cancelar.set()
            aguardando = tarefa.estado == "aguardando"
        if aguardando:
            self._terminar(tarefa, "cancelada")
        return True

    def fechar(self):
        """Não aceita tarefas novas e cancela as aguardando; as executando terminam sozinhas
        (thread não se mata com segurança)."""
        with self._trava:
            if self._fechada:
                return
            self._fechada = True
            pendentes = [t for t in self._tarefas if t.estado == "aguardando"]
        for t in pendentes:
            self.cancelar(t)
        # sentinelas depois das pendentes canceladas: o trabalhador as pula e sai
        for _ in range(self._trabalhadores):
            self._filas["fundo"].put(None)
        self._filas["exclusiva"].put(None)

    # ---------- trabalhadores ----------
    def _terminar(self, tarefa, estado, resultado=None, erro=""):
        with tarefa._trava:
            if tarefa._notificada:
                return
            tarefa._notificada = True
            tarefa.estado, tarefa.resultado, tarefa.erro = estado, resultado, erro
            tarefa.terminada_em = time.monotonic()
        tarefa._pronta.set()
        if self.ao_terminar:
            try:
                self.ao_terminar(tarefa)
            except Exception:
                pass  # aviso que falha não pode derrubar o trabalhador nem mudar o resultado

    def _trabalhador(self, tipo):
        while True:
            tarefa = self._filas[tipo].get()
            if tarefa is None:
                return
            if not tarefa.ativa:  # cancelada enquanto aguardava
                continue
            try:
                with tarefa._trava:
                    if not tarefa.ativa:
                        continue
                    tarefa.estado, tarefa.iniciada_em = "executando", time.monotonic()
                tarefa.verificar()
                resultado = tarefa._funcao(tarefa)
            except Cancelada:
                self._terminar(tarefa, "cancelada")
            except Incerta as e:
                self._terminar(tarefa, "incerta", erro=str(e))
            except Exception as e:
                self._terminar(tarefa, "falhou", erro=str(e) or type(e).__name__)
            else:
                # se a função concluiu apesar de um pedido de cancelamento, o fato é
                # "concluída" — dizer "cancelada" esconderia um efeito que já aconteceu
                self._terminar(tarefa, "concluida", resultado=resultado)
