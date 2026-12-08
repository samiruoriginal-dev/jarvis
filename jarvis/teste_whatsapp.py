"""Regressão do fluxo de WhatsApp com um WhatsApp SIMULADO (nada é enviado de verdade).

Casos reais que falharam: “envia uma mensagem para a Dakota” virou “Oi, como você está?” inventado e nada foi escrito;
o ditado “A-B” foi descartado. Rode: python teste_whatsapp.py"""
import dialogo_whatsapp as dw


class Falha(Exception):
    pass


class WhatsAppFalso:
    def __init__(self, contatos=("Dakota",), incerto=False):
        self.contatos, self.incerto = list(contatos), incerto
        self.aberta, self.campo, self.conversa, self.acoes = None, "", [], []

    def procurar(self, nome):
        a = dw.norm(nome)
        if a == "mim":  # a conversa da própria conta tem o nome da pessoa, marcada "(você)"
            return [("Eu Mesmo", True, "Eu Mesmo")]
        r =[(c, False, c) for c in self.contatos if dw.norm(c) == a]
        return r or [(c, False, c) for c in self.contatos if dw.norm(c).startswith(a + " ")]

    def abrir(self, item, titulo):
        self.aberta = titulo; self.acoes.append(("abrir", titulo))

    def rascunho(self, titulo, texto, substituir=False):
        assert titulo == self.aberta, "escreveu na conversa errada"
        if self.campo and not substituir and self.campo != texto:
            raise Falha("campo com outro texto")
        self.campo = texto; self.acoes.append(("rascunho", texto))
        return self.campo

    def apagar(self, titulo, texto):
        if self.campo == texto:
            self.campo = ""
            return True
        return False

    def _minhas(self, texto):
        return [m for m in self.conversa if m == (self.aberta, texto)]

    def enviar(self, titulo, texto):
        assert self.campo == texto and self.aberta == titulo
        self.acoes.append(("enviar", texto))
        self.campo = ""
        if self.incerto:
            return "incerto", "Cliquei em Enviar, mas ainda não consegui conferir se a mensagem apareceu."
        self.conversa.append((titulo, texto))
        return "confirmado", f"A mensagem apareceu na conversa com {titulo}: entregue."


def novo(**kw):
    wa = WhatsAppFalso(**kw)
    return dw.Dialogo(lambda: wa), wa


def main():
    # 1) a conversa pedida, em quatro falas, com o nome e o texto associados o tempo todo
    d, wa = novo()
    assert d.tratar("Jarvis, manda uma mensagem pra Dakota.") == "O que você quer enviar pra Dakota?"
    r = d.tratar("Vou atrasar dez minutos.")
    assert r == "O texto “Vou atrasar dez minutos.” já está no campo da conversa com Dakota. Posso enviar?", r
    assert wa.campo == "Vou atrasar dez minutos." and wa.aberta == "Dakota"
    r = d.tratar("troca dez por quinze")
    assert r == "O texto “Vou atrasar quinze minutos.” já está no campo da conversa com Dakota. Posso enviar?", r
    r = d.tratar("Pode enviar.")
    assert "apareceu na conversa com Dakota" in r and wa.conversa == [("Dakota", "Vou atrasar quinze minutos.")], r
    assert not d.ativo()

    # 2) regressão: nunca inventa texto ("Oi, como você está?"); sem texto, pergunta
    d, wa = novo()
    r = d.tratar("envia uma mensagem para a Dakota")
    assert r == "O que você quer enviar pra Dakota?" and not wa.acoes, r

    # 3) regressão: ditado curto "A-B" vira o texto, não é descartado
    r = d.tratar("A-B")
    assert wa.campo == "A-B" and "“A-B” já está no campo da conversa com Dakota" in r, r

    # 4) cancelar encerra e tira o rascunho
    r = d.tratar("cancela")
    assert "cancelei" in r and wa.campo == "" and not d.ativo() and not wa.conversa, r

    # 5) dois contatos com o mesmo nome: pergunta qual
    d, wa = novo(contatos=("Dakota Silva", "Dakota Souza"))
    d.tratar("manda uma mensagem pra Dakota")
    r = d.tratar("Chego já")
    assert r.startswith("Encontrei 2 conversas") and not wa.campo, r
    r = d.tratar("a segunda")
    assert wa.aberta == "Dakota Souza" and wa.campo == "Chego já", r

    # 6) número: "10" no ditado, "troca dez por quinze" na fala
    d, wa = novo()
    d.tratar("manda mensagem pra Dakota: vou atrasar 10 minutos")
    r = d.tratar("troca dez por quinze")
    assert wa.campo == "vou atrasar 15 minutos", r

    # 7) resultado incerto: não repete sozinho; nova tentativa confere a conversa antes
    d, wa = novo(incerto=True)
    d.tratar("manda uma mensagem pra Dakota")
    d.tratar("oi")
    r = d.tratar("pode enviar")
    assert "Cliquei em Enviar" in r and d.incerto, r
    assert sum(1 for a in wa.acoes if a[0] == "enviar") == 1
    wa.conversa.append(("Dakota", "oi"))  # a mensagem apareceu depois
    d.tratar("manda uma mensagem pra Dakota")
    r = d.tratar("oi")
    assert "já aparece enviada" in r and sum(1 for a in wa.acoes if a[0] == "enviar") == 1, r

    # 8) "manda pra ela" usa o último contato confirmado
    d, wa = novo()
    d.tratar("manda mensagem pra Dakota: oi"); d.tratar("pode")
    r = d.tratar("manda uma mensagem pra ela")
    assert r == "O que você quer enviar pra Dakota?", r
    d.cancelar()
    assert d.tratar("manda pra ela") == "O que você quer enviar pra Dakota?"  # continuação curta da conversa
    assert novo()[0].tratar("manda pra ela") is None  # sem contato anterior, não é do fluxo

    # 9) a própria conversa: deixa claro que é a sua, mesmo com o seu nome no título
    d, wa = novo()
    assert d.tratar("manda uma mensagem pra mim") == "O que você quer enviar para a sua própria conversa?"
    r = d.tratar("teste")
    assert r == "O texto “teste” já está no campo da sua própria conversa (Eu Mesmo). Posso enviar?" and wa.aberta == "Eu Mesmo", r
    for apelido in ("uatizap", "watsap", "zap", "whatsapp"):  # como o Whisper escreve o nome do app
        assert novo()[0].tratar(f"manda uma mensagem pra mim no {apelido}") == "O que você quer enviar para a sua própria conversa?", apelido

    # 10) pedido novo da avaliação: resposta curta é ditado; "troca por '...'" reescreve o texto todo
    d, wa = novo()
    assert d.tratar("manda uma mensagem pra Dakota") == "O que você quer enviar pra Dakota?"
    r = d.tratar("já cheguei")
    assert wa.campo == "já cheguei" and "Posso enviar?" in r, r
    r = d.tratar("troca por 'chego em dez minutos'")
    assert wa.campo == "chego em dez minutos" and "“chego em dez minutos”" in r, r

    # 10b) o pedido parou com erro: "troca por"/"pode enviar" não fingem rascunho (antes caíam no modelo, que inventava)
    d, wa = novo()
    wa.rascunho = lambda *a, **k: (_ for _ in ()).throw(LookupError("grade não achada"))
    d.tratar("manda uma mensagem pra Dakota")
    assert "Não enviei nada" in d.tratar("oi") and not d.ativo()
    r = d.tratar("troca por 'oi, tudo bem'")
    assert r.startswith("Não tem nenhum rascunho aberto") and not wa.conversa, r
    assert d.tratar("pode enviar") is None  # o aviso vale uma vez; depois a fala segue normal

    # 11) fala que não é do fluxo não é capturada
    d, wa = novo()
    assert d.tratar("quanto é oito mais cinco") is None
    print("whatsapp ok")


if __name__ == "__main__":
    main()
