"""Conversa de várias falas para mandar mensagem no WhatsApp, sem o modelo de IA no meio.

O texto enviado é sempre o que você ditou (nunca inventado), o contato e o texto ficam guardados entre as falas,
e cada resposta diz só o que foi conferido na tela: rascunho pronto, mensagem na conversa ou incerto."""
import re
import time
import unicodedata

ESPERA_S = 180  # cada etapa espera sua resposta por até 3 min

VERBO = r"(?:manda|mande|mandar|envia|envie|enviar|escreve|escreva|escrever|fala|fale)"
WHATS = r"(?:whats(?:app)?|zap(?:zap)?|u?at[iz]*(?:s|z)a?pe?|wat[iz]*(?:s|z)a?p)"  # inclui o que o Whisper escreve: uatizap, watsap...
OBJETO = rf"(?:uma?\s+)?(?:mensagem|msg|recado|{WHATS})"
ONDE = rf"(?:\s+(?:no|pelo|via)\s+{WHATS})?"
SEP = r"\s*[:,]\s*|\s+(?:dizendo|falando|com o texto|que diz|escrito)\s+(?:que\s+)?"
PEDIDO = re.compile(rf"^(?:jarvis[,!\s]+)?{VERBO}\s+(?:(?P<obj>{OBJETO}){ONDE}\s+)?(?:pra|para|pro|pros|ao|à|a)\s+"
                    rf"(?:(?:o|a)\s+)?(?P<resto>.+)$", re.I | re.S)
PRONOMES = {"ela", "ele", "dela", "dele"}
SIM = re.compile(r"^(?:sim|pode|pode enviar|pode mandar|envia|enviar|envie|manda|mande|confirmo|confirma|isso|ok|certo|"
                 r"beleza|claro|positivo|manda ver|vai)\b", re.I)
CANCELA = re.compile(r"^(?:cancela|cancelar|cancele|nao|não|deixa|esquece|esqueça|nao envia|não envia|nao manda|não manda|"
                     r"para|pare|desiste|deixa pra la|deixa pra lá|melhor nao|melhor não)\b", re.I)
TROCA = re.compile(r"^(?:troca|droca|troque|trocar|muda|mude|substitui|substitua)\s+(?:o\s+|a\s+)?[\"“']?(.+?)[\"”']?\s+"
                   r"(?:por|pra|para)\s+[\"“']?(.+?)[\"”']?[.!]?$", re.I)
REESCREVE = re.compile(r"^(?:(?:o\s+)?texto\s+(?:é|e|fica)|escreve|escreva|muda\s+(?:o\s+texto\s+)?para|na verdade|troca(?:r)?\s+(?:o\s+texto\s+|tudo\s+)?(?:por|pra|para))[:,]?\s+[\"“']?(.+?)[\"”']?[.!]?$", re.I)
ORDINAL = {"primeira": 0, "primeiro": 0, "1": 0, "um": 0, "uma": 0, "de cima": 0,
           "segunda": 1, "segundo": 1, "2": 1, "dois": 1, "duas": 1, "de baixo": -1, "ultima": -1, "ultimo": -1,
           "terceira": 2, "terceiro": 2, "3": 2, "tres": 2}


def norm(s):
    s = unicodedata.normalize("NFKD", (s or "").casefold())
    return re.sub(r"\s+", " ", "".join(c for c in s if not unicodedata.combining(c))).strip(" .,!?;")


def _numeros():
    from core import _ext  # "dez" <-> "10"
    return {norm(_ext(i)): str(i) for i in range(0, 1001)}


def trocar(texto, de, para):
    """Troca a primeira ocorrência de `de` por `para`, aceitando número por extenso ou em algarismos."""
    nums = _numeros()
    inv = {v: k for k, v in nums.items()}
    variantes = [(de, para)]
    if norm(de) in nums:
        variantes.append((nums[norm(de)], nums.get(norm(para), para)))
    if de.strip() in inv:
        variantes.append((inv[de.strip()], inv.get(para.strip(), para)))
    for a, b in variantes:
        m = re.search(r"(?<!\w)" + re.escape(a.strip()) + r"(?!\w)", texto, re.I)
        if m:
            return texto[:m.start()] + b.strip() + texto[m.end():]
    return None


class Dialogo:
    def __init__(self, abrir_whatsapp, log=lambda m: None):
        self.abrir_whatsapp = abrir_whatsapp  # () -> objeto com procurar/abrir/rascunho/apagar/enviar/_minhas
        self.log = log
        self.c = None            # conversa em andamento
        self.ultimo = None       # último contato confirmado (para "manda pra ela")
        self.incerto = None      # (titulo, texto, quantas já havia): clique feito, resultado não visto
        self.parado = None       # quando o último pedido parou por erro, sem enviar

    def ativo(self):
        if self.c and time.monotonic() > self.c["ate"]:
            self.log(f"[whatsapp] tempo esgotado na etapa {self.c['etapa']}")
            self.c = None
        return self.c is not None

    def cancelar(self):
        self.c = None

    # ---------- entrada ----------
    def tratar(self, fala):
        """Devolve a resposta do JARVIS, ou None se a fala não é deste fluxo."""
        t = (fala or "").strip()
        t = re.sub(r"^jarvis[,!\s]+", "", t, flags=re.I)
        m = PEDIDO.match(t)
        if m and (m["obj"] or re.search(SEP, m["resto"]) or (self.ultimo and norm(m["resto"]) in PRONOMES)):
            return self._comecar(m["resto"])
        if not self.ativo():
            # o pedido anterior parou com erro: "pode enviar"/"troca por…" não podem cair no modelo, que fingiria ter feito
            if self.parado and time.monotonic() - self.parado < ESPERA_S and (
                    TROCA.match(t) or REESCREVE.match(t) or re.fullmatch(r"(?:pode )?(?:envia|enviar|envie|manda|mandar|mande)", norm(t))):
                self.parado = None
                return "Não tem nenhum rascunho aberto: o último pedido de mensagem parou antes e não enviei nada. Se quiser, é só pedir de novo."
            return None
        self.c["ate"] = time.monotonic() + ESPERA_S
        n = norm(t)
        etapa = self.c["etapa"]
        if CANCELA.match(n) and not (etapa == "texto" and len(n.split()) > 3):
            return self._cancelar()
        if etapa == "contato":
            return self._comecar(t)
        if etapa == "escolher":
            return self._escolher(n)
        if etapa == "texto":
            return self._rascunho(t)
        # etapa == "confirmar"
        if SIM.match(n):
            return self._enviar()
        tr = TROCA.match(t)
        if tr:
            novo = trocar(self.c["texto"], tr[1], tr[2])
            if novo is None:
                return f"Não achei “{tr[1]}” no rascunho. Ele está assim: “{self.c['texto']}”."
            return self._rascunho(novo, substituir=True)
        rw = REESCREVE.match(t)
        if rw:
            return self._rascunho(rw[1].strip(), substituir=True)
        return (f"O rascunho para {self.c['titulo']} continua: “{self.c['texto']}”. "
                "Diga “pode enviar”, “troca X por Y” ou “cancela”.")

    # ---------- etapas ----------
    def _comecar(self, resto):
        partes = re.split(SEP, resto.strip(), maxsplit=1)
        contato = re.sub(rf"\s+(?:no|pelo|via)\s+{WHATS}$", "", partes[0].strip(" .,!?"), flags=re.I)
        texto = partes[1].strip() if len(partes) > 1 and partes[1] and partes[1].strip() else ""
        if norm(contato) in PRONOMES:
            if not self.ultimo:
                self.c = {"etapa": "contato", "texto": texto, "ate": time.monotonic() + ESPERA_S}
                return "Pra quem vai a mensagem?"
            contato = self.ultimo
        if not contato:
            self.c = {"etapa": "contato", "texto": texto, "ate": time.monotonic() + ESPERA_S}
            return "Pra quem vai a mensagem?"
        self.c ={"etapa": "texto", "contato": contato, "titulo": None, "item": None, "texto": "",
                  "ate": time.monotonic() + ESPERA_S}
        self.log("[whatsapp] pedido de mensagem; contato guardado")
        if texto:
            return self._rascunho(texto)
        if norm(contato) in ("mim", "eu", "eu mesmo", "minha conta", "meu numero", "meu whatsapp"):
            return "O que você quer enviar para a sua própria conversa?"
        return f"O que você quer enviar pra {contato}?"

    def _resolver(self, wa):
        """Acha a conversa; devolve None (pronto) ou uma pergunta/erro."""
        candidatos = wa.procurar(self.c["contato"])
        if not candidatos and " " in self.c["contato"]:
            candidatos = wa.procurar(self.c["contato"].replace(" ", ""))  # "da cota" → "dacota"
        if not candidatos:
            contato, self.c, self.parado = self.c["contato"], None, time.monotonic()
            return f"Não achei nenhuma conversa com “{contato}” no WhatsApp. Não escrevi nada."
        if len(candidatos) > 1:
            self.c.update(etapa="escolher", candidatos=candidatos)
            nomes = [c[0] for c in candidatos[:4]]
            lista = ", ".join(nomes[:-1]) + " e " + nomes[-1]
            return f"Encontrei {len(candidatos)} conversas: {lista}. Qual delas?"
        self.c["titulo"], self.c["voce"], self.c["item"] = candidatos[0]
        return None

    def _escolher(self, n):
        cand = self.c["candidatos"]
        escolha = next((cand[i] for k, i in ORDINAL.items() if re.search(rf"\b{k}\b", n) and -len(cand) <= i < len(cand)), None)
        if escolha is None:
            achou = [c for c in cand if any(p in norm(c[0]).split() for p in n.split() if len(p) > 2)]
            escolha = achou[0] if len(achou) == 1 else None
        if escolha is None:
            return "Não entendi qual. Diga “a primeira”, “a segunda” ou o sobrenome."
        self.c.update(titulo=escolha[0], item=escolha[2], candidatos=None, etapa="texto")
        if self.c.get("pendente"):
            return self._rascunho(self.c.pop("pendente"))
        return f"O que você quer enviar pra {escolha[0]}?"

    def _rascunho(self, texto, substituir=False):
        texto = texto.strip()
        if not texto:
            return f"Não ouvi o texto. O que você quer enviar pra {self.c.get('titulo') or self.c['contato']}?"
        wa = self.abrir_whatsapp()
        try:
            if not self.c["titulo"]:
                pergunta = self._resolver(wa)
                if pergunta:
                    if self.c and self.c["etapa"] == "escolher":
                        self.c["pendente"] = texto
                    return pergunta
            if not self.c.get("aberto"):
                wa.abrir(self.c["item"], self.c["titulo"])
                self.c["aberto"] = True
            if self.incerto and norm(self.incerto[0]) == norm(self.c["titulo"]) and norm(self.incerto[1]) == norm(texto):
                ja = len(wa._minhas(texto))
                if ja > self.incerto[2]:
                    titulo, self.c, self.incerto = self.c["titulo"], None, None
                    return f"Aquela mensagem já aparece enviada na conversa com {titulo}. Não mandei de novo."
            lido = wa.rascunho(self.c["titulo"], texto, substituir=substituir)
        except Exception as e:  # Falha do WhatsApp: já explica onde parou
            self.log(f"[whatsapp] parou no rascunho: {type(e).__name__}")
            self.c, self.parado = None, time.monotonic()
            return f"{e}" if type(e).__name__ == "Falha" else f"O WhatsApp não respondeu como esperado ({e}). Não enviei nada."
        self.c.update(etapa="confirmar", texto=lido)
        self.log("[whatsapp] rascunho conferido no campo da conversa; aguardando confirmação")
        quem = f"da sua própria conversa ({self.c['titulo']})" if self.c.get("voce") else f"da conversa com {self.c['titulo']}"
        return f"O texto “{lido}” já está no campo {quem}. Posso enviar?"

    def _enviar(self):
        wa = self.abrir_whatsapp()
        titulo, texto = self.c["titulo"], self.c["texto"]
        self.c = None
        try:
            antes = len(wa._minhas(texto))
            estado, frase = wa.enviar(titulo, texto)
        except Exception as e:
            self.log(f"[whatsapp] envio não feito: {type(e).__name__}")
            self.parado = time.monotonic()
            return f"{e}" if type(e).__name__ == "Falha" else f"Não enviei: {e}"
        self.ultimo = titulo
        if estado == "incerto":
            self.incerto = (titulo, texto, antes)
        self.log(f"[whatsapp] envio: {estado}")
        return frase

    def _cancelar(self):
        c, self.c = self.c, None
        if c.get("etapa") == "confirmar" and c.get("titulo"):
            try:
                if self.abrir_whatsapp().apagar(c["titulo"], c["texto"]):
                    return "Beleza, cancelei. Tirei o texto do campo e não enviei nada."
            except Exception:
                pass
            return "Beleza, cancelei e não enviei nada. O texto pode ter ficado no campo."
        return "Beleza, cancelei. Não enviei nada."
