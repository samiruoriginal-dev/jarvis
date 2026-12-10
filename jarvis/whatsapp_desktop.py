"""WhatsApp Desktop (o app já instalado e vinculado) pela acessibilidade do Windows (UI Automation).

Cada etapa confere a tela antes de agir: destinatário no campo "Digite uma mensagem para …", rascunho lido de volta,
e o envio só conta quando uma NOVA mensagem sua com aquele texto aparece na conversa (campo vazio não prova nada)."""
import re
import subprocess
import time
import unicodedata

import plataforma  # no Linux, faz o `import pc` abaixo usar o pc_linux.py
import pc

APP_ID = r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"
PROPRIO = ("mim", "eu", "eu mesmo", "minha conta", "meu numero", "meu whatsapp")
STATUS = re.compile(r"^(pendente|enviada|entregue|lida|reproduzida|pending|sent|delivered|read)\b", re.I)
ESTADOS = {"pendente": "ainda pendente (o relógio na mensagem)", "pending": "ainda pendente",
           "enviada": "enviada ao servidor (um tique)", "sent": "enviada ao servidor (um tique)",
           "entregue": "entregue no aparelho dela (dois tiques)", "delivered": "entregue no aparelho dela (dois tiques)",
           "lida": "lida (tiques azuis)", "read": "lida (tiques azuis)"}


class Falha(Exception):
    """Etapa que não pôde ser conferida: a mensagem já diz onde parou e que nada foi enviado."""


def norm(s):
    s = unicodedata.normalize("NFKD", (s or "").casefold())
    return re.sub(r"\s+", " ", "".join(c for c in s if not unicodedata.combining(c))).strip()


def _auto():
    import uiautomation as auto
    return auto


class WhatsApp:
    def __init__(self, verificar=lambda: None):
        self.verificar = verificar  # levanta exceção se o usuário interromper
        self.h = None

    # ---------- janela e controles ----------
    def janela(self):
        if not plataforma.WINDOWS:
            raise Falha("No Linux não existe o WhatsApp Desktop, então não consigo procurar o contato pelo nome. "
                        "Me diga o número com DDD (ex.: “manda no WhatsApp para 11 91234-5678 dizendo oi”) "
                        "que eu abro o rascunho no WhatsApp Web. Não enviei nada.")
        h = next((w for w in pc.janelas() if pc.exe_de(w).lower() in ("whatsapp.root.exe", "whatsapp.exe")), None)
        if not h:
            subprocess.Popen(["explorer.exe", APP_ID])
            fim = time.time() + 20
            while time.time() < fim and not h:
                time.sleep(0.5)
                h = next((w for w in pc.janelas() if pc.exe_de(w).lower() in ("whatsapp.root.exe", "whatsapp.exe")), None)
        if not h:
            raise Falha("O WhatsApp do PC não abriu.")
        if not pc.focar(h):
            raise Falha("Não consegui trazer o WhatsApp para a frente.")
        self.h = h
        return h

    def _doc(self):
        auto = _auto()
        if not self.h:  # objeto novo (cada fala cria um): acha a janela antes de ler
            self.janela()
        raiz = auto.ControlFromHandle(self.h)
        doc = next((c for c, _ in auto.WalkControl(raiz, maxDepth=12) if c.ControlTypeName == "DocumentControl"), None)
        if doc is None:
            raise Falha("Não consegui ler a janela do WhatsApp.")
        return doc

    def _pronto(self, doc):
        """Lista de conversas visível = conta vinculada. Sem ela, provavelmente é a tela do QR."""
        if doc.GroupControl(AutomationId="side", searchDepth=10).Exists(3, 0.3):
            return
        raise Falha("O WhatsApp do PC não está vinculado: no celular, abra Aparelhos conectados, leia o QR que aparece "
                    "na janela do WhatsApp e depois repita o pedido.")

    def _compositor(self, doc):
        main = doc.GroupControl(AutomationId="main", searchDepth=10)
        if not main.Exists(3, 0.2):  # com 1 s falhou de vez em quando logo antes do envio
            return None, None
        auto = _auto()
        for c, _ in auto.WalkControl(main, maxDepth=25):
            n = c.Name or ""
            if c.ControlTypeName == "EditControl" and norm(n).startswith(("digite uma mensagem", "type a message")):
                return main, c
        return main, None

    @staticmethod
    def destinatario(campo):
        """'Digite uma mensagem para Fulano' → 'Fulano'."""
        m = re.match(r"^(?:digite uma mensagem para|type a message to)\s+(.+)$", (campo.Name or "").strip(), re.I)
        return m[1].strip() if m else ""

    @staticmethod
    def ler(campo):
        for f in (lambda: campo.GetValuePattern().Value, lambda: campo.GetTextPattern().DocumentRange.GetText(-1)):
            try:
                v = f()
                if v is not None:
                    return v.replace("\r", "").strip()
            except Exception:
                pass
        return None

    def _colar(self, texto):
        """Cola pelo teclado de verdade e devolve a área de transferência como estava."""
        auto = _auto()
        try:
            antes = auto.GetClipboardText()
        except Exception:
            antes = None
        auto.SetClipboardText(texto)
        pc.teclas(pc.CTRL, ord("V"))
        time.sleep(0.4)
        if antes is not None:
            auto.SetClipboardText(antes)

    def _focar_campo(self, campo):
        auto = _auto()
        for _ in range(3):
            pc.focar(self.h)
            campo.Click(simulateMove=False)  # o WebView2 só aceita teclado depois de um clique real no campo
            time.sleep(0.2)
            foco = auto.GetFocusedControl()
            # o WhatsApp (WebView2) põe outra janela interna na frente; vale o foco do teclado no próprio campo
            mesmo = foco and foco.ControlTypeName == "EditControl" and (auto.ControlsAreSame(foco, campo) or norm(foco.Name) == norm(campo.Name))
            if mesmo or campo.HasKeyboardFocus:  # depois do clique; o texto ainda é lido de volta em seguida
                return
        raise Falha("O cursor não ficou no campo certo do WhatsApp (o foco mudou). Não escrevi nada.")

    # ---------- conversas ----------
    def procurar(self, nome):
        """Pesquisa e devolve [(título, eh_voce, item)] das conversas cujo título bate com o nome."""
        self.janela()
        doc = self._doc()
        self._pronto(doc)
        auto = _auto()
        busca = next((c for c, _ in auto.WalkControl(doc, maxDepth=20)
                      if c.ControlTypeName == "EditControl" and norm(c.Name).startswith(("pesquisar", "search"))), None)
        if busca is None:  # versões novas deixam a pesquisa sem nome: é o campo da lista lateral ("side")
            side = doc.GroupControl(AutomationId="side", searchDepth=10)
            busca = next((c for c, _ in auto.WalkControl(side, maxDepth=20) if c.ControlTypeName == "EditControl"), None)
        if busca is None:
            raise Falha("Não achei a caixa de pesquisa do WhatsApp.")
        alvo = norm(nome)
        proprio = alvo in PROPRIO
        self._focar_campo(busca)
        pc.teclas(pc.CTRL, ord("A"))
        if proprio:  # a conversa da própria conta vem marcada "(você)" na lista; não há nome para pesquisar
            pc.teclas(0x2E)
        else:
            self._colar(nome)
        time.sleep(1.2)
        grade = doc.DataGridControl(searchDepth=15)
        achados = []
        for item, prof in auto.WalkControl(grade, maxDepth=2):
            if item.ControlTypeName != "DataItemControl" or prof != 1:
                continue
            titulo = next((c.Name for c, _ in auto.WalkControl(item, maxDepth=8) if c.ControlTypeName == "TextControl" and c.Name), "")
            eh_voce = "(voce)" in norm(item.Name) or "(you)" in norm(item.Name)
            t = norm(titulo)
            if t and (eh_voce if proprio else (t == alvo or t.startswith(alvo + " ") or (" " + alvo) in t)):
                achados.append((titulo.strip(), eh_voce, item))
        exatos = [a for a in achados if norm(a[0]) == alvo]
        return exatos or achados

    def abrir(self, item, titulo):
        self.verificar()
        try:
            item.GetScrollItemPattern().ScrollIntoView()  # lista virtual: o item pode estar fora da área visível
            time.sleep(0.4)
        except Exception:
            pass
        r, j = item.BoundingRectangle, _auto().ControlFromHandle(self.h).BoundingRectangle
        if not (j.top <= r.ycenter() <= j.bottom and j.left <= r.xcenter() <= j.right):
            raise Falha(f"A conversa de {titulo} está fora da área visível do WhatsApp. Não cliquei.")
        item.Click(simulateMove=False)
        fim = time.time() + 5
        while time.time() < fim:
            time.sleep(0.3)
            _, campo = self._compositor(self._doc())
            if campo is not None and norm(self.destinatario(campo)).startswith(norm(titulo)):
                return  # sem Esc: no WhatsApp do PC ele fecha a conversa aberta
        raise Falha(f"Abri a pesquisa, mas não consegui confirmar a conversa de {titulo}. Não escrevi nada.")

    def conferir(self, titulo):
        """Devolve o campo de mensagem SE a conversa aberta é a de `titulo`."""
        self.janela()
        _, campo = self._compositor(self._doc())
        if campo is None or not norm(self.destinatario(campo)).startswith(norm(titulo)):
            raise Falha(f"A conversa aberta no WhatsApp não é mais a de {titulo}. Não mexi em nada.")
        return campo

    # ---------- rascunho ----------
    def rascunho(self, titulo, texto, substituir=False):
        """Escreve o texto no campo da conversa conferida e devolve o que o campo mostra depois."""
        campo = self.conferir(titulo)
        atual = self.ler(campo)
        if atual is None:
            raise Falha("Não consigo ler o campo de mensagem do WhatsApp. Não escrevi nada.")
        if atual and not substituir and norm(atual) != norm(texto):
            raise Falha(f"O campo de mensagem de {titulo} já tem outro texto. Não misturei nada.")
        self.verificar()
        self._focar_campo(campo)
        if atual:
            pc.teclas(pc.CTRL, ord("A"))
        if norm(atual) != norm(texto):
            self._colar(texto)
        lido = self.ler(self.conferir(titulo)) or ""
        if norm(lido) != norm(texto):
            raise Falha(f"Colei o texto, mas o campo mostra “{lido[:80]}”. Confira antes de enviar.")
        return lido

    def apagar(self, titulo, texto):
        """Cancelamento: tira do campo só o rascunho que o JARVIS escreveu."""
        campo = self.conferir(titulo)
        if norm(self.ler(campo)) != norm(texto):
            return False
        self._focar_campo(campo)
        pc.teclas(pc.CTRL, ord("A"))
        pc.teclas(0x2E)  # Delete
        for _ in range(6):  # o campo do WebView2 demora um pouco para refletir o Delete
            time.sleep(0.25)
            if self.ler(self.conferir(titulo)) == "":
                return True
        return False

    # ---------- envio ----------
    def _minhas(self, texto):
        """Mensagens SUAS na conversa com exatamente esse texto: [(id estável, status)]."""
        auto = _auto()
        main, _ = self._compositor(self._doc())
        alvo, achadas = norm(texto), []
        if main is None:
            return achadas
        for c, _ in auto.WalkControl(main, maxDepth=30):
            if c.ControlTypeName != "GroupControl" or not norm(c.Name).startswith(("voce:", "you:")):
                continue
            linha = c.GetParentControl()
            nomes = [x.Name or "" for x, _ in auto.WalkControl(linha, maxDepth=10)]
            if any(norm(n) == alvo for n in nomes):
                status = next((STATUS.match(n.strip())[1].lower() for n in nomes if STATUS.match(n.strip())), "")
                r = linha.BoundingRectangle
                achadas.append((f"{r.top}:{'|'.join(nomes)[:200]}", status))
        return achadas

    def enviar(self, titulo, texto):
        """Um clique em Enviar e conferência na conversa. Devolve (estado, frase)."""
        self.janela()
        main, campo = self._compositor(self._doc())
        if campo is None or not norm(self.destinatario(campo)).startswith(norm(titulo)):
            raise Falha(f"A conversa aberta no WhatsApp não é mais a de {titulo}. Não enviei.")
        if norm(self.ler(campo)) != norm(texto):
            raise Falha("O rascunho mudou desde que li para você. Não enviei.")
        antes = len(self._minhas(texto))
        auto = _auto()
        botao = next((c for c, _ in auto.WalkControl(main, maxDepth=25)
                      if c.ControlTypeName == "ButtonControl" and norm(c.Name) in ("enviar", "send")), None)
        if botao is None:
            raise Falha("Não achei o botão Enviar ao lado do rascunho. Não enviei.")
        self.verificar()
        try:
            botao.GetInvokePattern().Invoke()
        except Exception:
            botao.Click(simulateMove=False)
        # a partir daqui o clique aconteceu: nada é repetido, só conferido
        fim = time.time() + 12
        while time.time() < fim:
            time.sleep(0.5)
            try:
                novas = self._minhas(texto)
            except Exception:
                continue
            if len(novas) > antes:
                status = novas[-1][1]
                if status in ("pendente", "pending", ""):
                    continue  # espera sair do relógio por mais um pouco
                return "confirmado", f"A mensagem apareceu na conversa com {titulo}: {ESTADOS.get(status, status)}."
        novas = self._minhas(texto)
        if len(novas) > antes:
            return "confirmado", f"A mensagem apareceu na conversa com {titulo}, {ESTADOS.get(novas[-1][1], 'sem status legível ainda')}."
        return "incerto", (f"Cliquei em Enviar, mas ainda não consegui conferir se a mensagem apareceu na conversa com {titulo}. "
                           "Não vou tentar de novo sozinho: confira o WhatsApp.")
