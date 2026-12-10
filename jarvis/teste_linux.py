"""Teste do JARVIS no Linux, de verdade, numa sessão X11 (abre um editor, escreve, salva, mexe no volume…).
Rode dentro da sua sessão gráfica:  ../.venv/bin/python teste_linux.py
Ele não mexe nos seus arquivos: usa uma pasta temporária e devolve o volume como estava."""
import os, sys, tempfile, time
from pathlib import Path

if sys.platform == "win32":
    sys.exit("Este teste é só do Linux.")
pasta = Path(tempfile.mkdtemp(prefix="jarvis-teste-"))
os.environ["JARVIS_HOME"] = str(pasta / "config")
import plataforma, pc, core, tela, voz  # noqa: E402

ok = falhou = 0


def confere(nome, cond, detalhe=""):
    global ok, falhou
    print(("  ok   " if cond else "  FALHOU ") + nome + (f" — {detalhe}" if detalhe and not cond else ""))
    ok, falhou = ok + bool(cond), falhou + (not cond)


class UI:
    log = progress = choices = action = opened = lambda *a: None
    ask = lambda self, q: True


print("== camada Linux")
confere("o `import pc` usa o pc_linux", pc.__name__ == "pc_linux")
confere("pasta Documentos achada", pc.pasta_conhecida("Documentos") is not None or not (Path.home() / "Documents").exists())
alvo, nome = core.find_program("bloco de notas")
confere("“bloco de notas” vira um editor de texto instalado", bool(alvo), "instale gedit, gnome-text-editor ou mousepad")

print("== editor: abrir, escrever, ler de volta, salvar")
a = core.Agent(dict(core.DEFAULT_CONFIG, pastas=[{"caminho": str(pasta), "remoto": False}]), UI())
if alvo:
    r = a.t_abrir_programa("bloco de notas")
    confere("abriu e trouxe para a frente", "aberto e em primeiro plano" in r, r)
    texto = "Lista do teste:\n- arroz\n- feijão com açúcar"
    r = a.t_escrever_texto(texto)
    confere("escreveu e conferiu o texto", r.startswith("Texto escrito e conferido"), r)
    r = a.t_salvar_janela("teste-jarvis", str(pasta))
    arq = pasta / "teste-jarvis.txt"
    confere("salvou pelo Salvar como e conferiu no disco", r.startswith("Salvo e conferido") and arq.exists(), r)
    if arq.exists():
        confere("conteúdo no disco igual ao escrito", "feijão com açúcar" in arq.read_text("utf-8"))
    rel = a.t_ver_tela("o que está aberto?")
    confere("“o que está na tela” vê o editor (e não o JARVIS)", "teste-jarvis" in rel, rel[:200])

print("== volume")
try:
    antes = pc.volume()[0]
    confere("ajustou o volume para 35%", pc.definir_volume(35) == 35)
    pc.definir_volume(antes)
except Exception as e:
    confere("volume", False, str(e))

print("== mídia")
r = pc.midia("estado")
print("  (info)", r[1])

print("== voz do sistema")
eventos = []
f = voz.FalanteSistema(lambda k, d: eventos.append(k))
wav = pasta / "fala.wav"
f.falar("Teste do Jarvis no Linux.", wav=str(wav))
time.sleep(3)
confere("eSpeak NG gerou a fala", wav.exists() and wav.stat().st_size > 1000, "instale o pacote espeak-ng")

print("== OCR")
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
img = Image.new("RGB", (500, 120), "white")
try:
    fonte = ImageFont.truetype("DejaVuSans.ttf", 48)
except OSError:
    fonte = ImageFont.load_default()
ImageDraw.Draw(img).text((20, 30), "JARVIS 2026", fill="black", font=fonte)
lido = tela.ocr(img)
confere("Tesseract leu o texto da imagem", "JARVIS" in lido.upper(), repr(lido))

print("== senha nunca é lida da tela (AT-SPI)")
import types  # noqa: E402
import tela_linux  # noqa: E402


class No:
    def __init__(self, papel, nome="", texto="", filhos=()):
        self.papel, self.name, self.t, self.filhos = papel, nome, texto, list(filhos)
        self.childCount = len(self.filhos)

    def getRoleName(self):
        return self.papel

    def getChildAtIndex(self, i):
        return self.filhos[i]

    def queryText(self):
        return types.SimpleNamespace(characterCount=len(self.t), getText=lambda a, b: self.t[a:b])


arvore = No("frame", "Login", filhos=[No("password text", "Senha", "minha-senha-123"),
                                      No("entry", "Senha do banco", "outra-senha-456"),
                                      No("entry", "Usuário", "samuel ●●●●●●"), No("push button", "Entrar")])
app_original = tela_linux._app_da_janela
tela_linux._app_da_janela = lambda h: arvore
lido = tela_linux.texto_principal(1) + " ".join(tela_linux.controles(1))
tela_linux._app_da_janela = app_original
confere("conteúdo de campo de senha fica de fora", "minha-senha" not in lido and "outra-senha" not in lido, lido)
confere("máscara ●●● vira [oculto]", "●" not in lido and "[oculto]" in lido, lido)

print("== WhatsApp por número (rascunho no WhatsApp Web, nada é enviado)")
abertos, abrir_original = [], plataforma.abrir
plataforma.abrir = abertos.append
r = a.whatsapp_por_numero("manda no WhatsApp para 11 91234-5678 dizendo oi")
plataforma.abrir = abrir_original
confere("abriu o rascunho com número e texto", abertos and "phone=5511912345678" in abertos[0] and "text=oi" in abertos[0], r)

print("== chave (chaveiro do sistema ou reserva 0600)")
plataforma.set_key("valor-de-teste", "Jarvis/Teste-linux")
confere("guardou e leu a chave", plataforma.get_key("Jarvis/Teste-linux") == "valor-de-teste")
plataforma.set_key("", "Jarvis/Teste-linux")
confere("apagou a chave", plataforma.get_key("Jarvis/Teste-linux") == "")

print(f"\n{ok} ok, {falhou} falha(s). Arquivos do teste em {pasta}")
sys.exit(1 if falhou else 0)
