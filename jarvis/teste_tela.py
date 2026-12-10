"""Leitura de tela sem Windows: controles falsos para senha oculta, prioridade focado/visível,
documento/botões numa varredura só, foco da janela, OCR e relatório. Rode: python teste_tela.py"""
import os
import sys
import types

pc_falso = types.ModuleType("pc")  # pc.py usa ctypes.windll: no Linux, entra um dublê antes de importar tela
pc_falso.titulo = lambda h: "Página de exemplo - Chrome"
pc_falso.exe_de = lambda h: "chrome.exe"
pc_falso.janelas = lambda: []
sys.modules["pc"] = pc_falso

import tela  # noqa: E402

tela.plataforma.WINDOWS = True  # este teste confere o caminho do Windows (UI Automation, OCR do Windows)

SEGREDO = "minha-senha-secreta-123"


class Controle:
    """Controle acessível falso, só com o que tela.py lê."""

    def __init__(self, tipo, nome="", valor=None, texto=None, senha=False, focado=False, fora=False,
                 automation_id="", topo=None, pai=None, topo_erro=False, handle=None):
        self.ControlTypeName, self.Name = tipo, nome
        self.IsPassword, self.HasKeyboardFocus, self.IsOffscreen = senha, focado, fora
        self.AutomationId, self.NativeWindowHandle = automation_id, handle
        self.BoundingRectangle = types.SimpleNamespace(left=0, top=0, right=100, bottom=20)
        self._valor, self._texto = valor, texto
        self._topo, self._pai, self._topo_erro = topo, pai, topo_erro
        self.leu_valor = self.leu_texto = False

    def GetValuePattern(self):
        self.leu_valor = True
        if self._valor is None:
            raise Exception("sem ValuePattern")
        return types.SimpleNamespace(Value=self._valor)

    def GetTextPattern(self):
        self.leu_texto = True
        if self._texto is None:
            raise Exception("sem TextPattern")
        return types.SimpleNamespace(DocumentRange=types.SimpleNamespace(GetText=lambda limite: self._texto[:limite]))

    def GetTopLevelControl(self):
        if self._topo_erro:
            raise Exception("sem GetTopLevelControl")
        return self._topo

    def GetParentControl(self):
        return self._pai


# --- senha nunca vaza: nem o valor, nem o comprimento da máscara, e o padrão nem é lido ---
for campo in (Controle("EditControl", "Senha", valor=SEGREDO, senha=True),
              Controle("EditControl", "Senha", valor=SEGREDO),  # app não marcou IsPassword: vale o rótulo
              Controle("EditControl", "", valor=SEGREDO, automation_id="txtPassword"),
              Controle("EditControl", "Código", valor="••••••••••")):  # mascarado sem marca nenhuma
    saida = tela.extrair_controles([(campo, 1)])
    assert SEGREDO not in " ".join(saida) and "•" not in " ".join(saida), saida
    assert "oculto" in saida[0], saida
assert not Controle("EditControl", "Senha", valor=SEGREDO, senha=True).leu_valor
campo_senha = Controle("EditControl", "Senha", valor=SEGREDO, senha=True)
tela.extrair_controles([(campo_senha, 1)])
assert not campo_senha.leu_valor and not campo_senha.leu_texto  # nem para conferir
# documento sobre senhas continua legível (a heurística de rótulo é só para campo editável)
doc_senha = Controle("DocumentControl", "Como criar uma senha forte", texto="Use frases longas e únicas.")
assert "frases longas" in tela._principal_de([(doc_senha, 1)], "Como criar uma senha forte - Chrome")[0]

# --- focado primeiro, visível antes do fora da tela, sem repetição nem ruído ---
pares = [(Controle("ButtonControl", "Oculto da aba", fora=True), 1),
         (Controle("ButtonControl", "Salvar"), 1),
         (Controle("ButtonControl", "salvar…"), 1),  # repetido com outra pontuação
         (Controle("ButtonControl", "Fechar"), 1),  # ruído da janela
         (Controle("TextControl", "•••"), 1),  # só símbolo
         (Controle("EditControl", "Buscar", valor="gatos", focado=True), 1)]
assert tela.extrair_controles(pares) == ["(focado) Buscar: gatos", "Salvar", "Oculto da aba"]
assert tela.extrair_controles(pares, limite=2) == ["(focado) Buscar: gatos", "Salvar"]

# --- página do navegador: documento + botões da mesma varredura; botão de fora da página fica fora ---
pagina = Controle("DocumentControl", "Página de exemplo", texto="Conteúdo da página com texto suficiente.")
senha_na_pagina = Controle("EditControl", "Senha", valor=SEGREDO, senha=True)
pares = [(Controle("ButtonControl", "Voltar"), 1),
         (pagina, 2),
         (Controle("ButtonControl", "Enviar"), 3),
         (Controle("HyperlinkControl", "Ajuda"), 3),
         (Controle("ButtonControl", "enviar"), 4),  # repetido dentro da página
         (senha_na_pagina, 3),
         (Controle("ButtonControl", "Fora da página"), 1)]  # profundidade voltou: não é da página
texto, campo, tem_doc, cortada = tela._principal_de(pares, "Página de exemplo - Chrome")
assert texto.startswith("Conteúdo da página") and tem_doc and not cortada, texto
assert "Botões e links da página: Enviar | Ajuda" in texto and "Fora da página" not in texto, texto
assert SEGREDO not in texto and not senha_na_pagina.leu_valor

# --- sem documento: campo focado vence campo mais longo; senha não é lida nem escolhida ---
senha = Controle("EditControl", "Senha", valor=SEGREDO, senha=True, focado=True)
pares = [(Controle("EditControl", "Endereço", valor="https://exemplo.com/pagina-bem-longa"), 1),
         (Controle("EditControl", "Buscar", valor="gatos", focado=True), 1),
         (senha, 1)]
texto, campo, tem_doc, _ = tela._principal_de(pares, "Janela qualquer")
assert (texto, campo, tem_doc) == ("", "gatos", False) and not senha.leu_valor and not senha.leu_texto

# --- documento visível vence documento fora da tela mais longo ---
pares = [(Controle("DocumentControl", "Aba escondida", texto="x" * 500, fora=True), 1),
         (Controle("DocumentControl", "Editor", texto="texto do editor visível"), 1)]
assert tela._principal_de(pares, "Editor - Bloco de notas")[0] == "texto do editor visível"

# --- foco só é atribuído à janela se o elemento pertencer a ela ---
janela = Controle("WindowControl", "Página de exemplo - Chrome", handle=42)
outra = Controle("WindowControl", "JARVIS", handle=7)
assert tela._descricao_foco(Controle("EditControl", "Buscar", valor="gatos", topo=janela), 42) == "Buscar: gatos"
assert tela._descricao_foco(Controle("EditControl", "Buscar", valor="gatos", topo=outra), 42) == ""
pai = Controle("PaneControl", "", pai=janela, topo_erro=True)
assert tela._descricao_foco(Controle("ButtonControl", "Enviar", pai=pai, topo_erro=True), 42) == "Enviar"
foco_senha = Controle("EditControl", "Senha", valor=SEGREDO, senha=True, topo=janela)
assert SEGREDO not in tela._descricao_foco(foco_senha, 42) and not foco_senha.leu_valor
assert tela._descricao_foco(None, 42) == ""

# --- OCR: limpeza, tamanho e pré-processamento ---
assert tela._limpar_ocr("Título\nTítulo\n••• •••\nSenha ••••••••\n\nOk") == "Título | Senha [oculto] | Ok"
assert tela._tamanho_ocr(800, 600) == (1200, 900)  # amplia texto pequeno
assert tela._tamanho_ocr(4000, 2000) == (2600, 1300)  # teto do OCR do Windows
assert tela._tamanho_ocr(1920, 1080) == (1920, 1080)
from PIL import Image, ImageStat  # noqa: E402
escura = Image.new("RGB", (400, 200), (20, 20, 20))  # tema escuro, imagem pequena
preparada = tela._preparar_ocr(escura)
assert preparada.size == (800, 400) and ImageStat.Stat(preparada).mean[0] > 200, preparada.size
assert escura.size == (400, 200)  # captura original intacta


class ImagemFalsa:
    caminho = None

    def save(self, caminho):
        ImagemFalsa.caminho = caminho


run_original = tela.subprocess.run
tela.subprocess.run = lambda *a, **k: types.SimpleNamespace(returncode=1, stdout=b"", stderr="sem OCR".encode())
try:
    tela.ocr(ImagemFalsa())
    raise AssertionError("OCR com erro devia levantar")
except RuntimeError as e:
    assert "sem OCR" in str(e)
finally:
    tela.subprocess.run = run_original
assert not os.path.exists(ImagemFalsa.caminho)  # captura temporária apagada mesmo com erro

# --- relatório: fonte, corte avisado e foco; sem capturar imagem quando já há texto ---
tela.texto_principal = lambda h: "palavra " * 400
tela.controles = lambda h: []
tela._focado_da_janela = lambda h: "Buscar: gatos"
tela.captura = lambda h: (_ for _ in ()).throw(AssertionError("não devia capturar"))
relatorio = tela.ver(42, "o que está aberto?", {}, lambda q: False)
assert "Conteúdo principal" in relatorio and "(texto cortado)" in relatorio, relatorio
assert "Elemento focado nesta janela (acessibilidade): Buscar: gatos" in relatorio, relatorio

# pouco texto acessível: cai para OCR limpo, com aviso de que pode errar
tela.texto_principal = lambda h: ""
tela._focado_da_janela = lambda h: ""
tela.captura = lambda h: object()
tela.ocr = lambda img: "Menu do jogo\nMenu do jogo\nJogar"
relatorio = tela.ver(42, "o que está aberto?", {}, lambda q: False)
assert "OCR do Windows; pode ter erros de leitura): Menu do jogo | Jogar" in relatorio, relatorio

# nada legível: relatório honesto, sem inventar conteúdo
tela.ocr = lambda img: ""
relatorio = tela.ver(42, "o que está aberto?", {}, lambda q: False)
assert "Só consegui ler o título da janela" in relatorio, relatorio
assert tela.ver(0, "", {}, lambda q: False).startswith("Não há nenhuma janela")

print("tela ok")
