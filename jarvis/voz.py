"""Voz: fala com a voz neural Piper (ou a do sistema: Maria no Windows, eSpeak NG no Linux) e escuta com Whisper local."""
import base64, collections, os, re, shutil, subprocess, threading, time
from pathlib import Path

import plataforma

VOZES_DIR = plataforma.pasta_dados() / "vozes"
VOZ_WINDOWS = "Voz do Windows (Maria)" if plataforma.WINDOWS else "Voz do sistema (eSpeak NG)"  # a voz de reserva
SISTEMA = "do Windows" if plataforma.WINDOWS else "do sistema"


VOZ_NATURAL = "Faber (português brasileiro)"
MODELO_FABER = "pt_BR-faber-medium"
DOWNLOAD_VOZ = threading.Lock()


def preparar_faber():
    from tempfile import TemporaryDirectory
    from piper_tts.download_voices import download_voice
    with DOWNLOAD_VOZ:
        VOZES_DIR.mkdir(parents=True, exist_ok=True)
        destino = VOZES_DIR / (MODELO_FABER + ".onnx")
        if destino.exists() and destino.with_suffix(".onnx.json").exists():
            return
        with TemporaryDirectory(dir=VOZES_DIR) as tmp:
            pasta = Path(tmp)
            nome = download_voice(MODELO_FABER, pasta)
            for ext in (".onnx.json", ".onnx"):
                (pasta / (nome + ext)).replace(VOZES_DIR / (MODELO_FABER + ext))


def vozes():
    """Vozes disponíveis: as neurais (Piper) baixadas + a do sistema."""
    return [VOZ_NATURAL] + sorted(p.stem for p in VOZES_DIR.glob("*.onnx") if p.stem != MODELO_FABER) + [VOZ_WINDOWS]

# PowerShell que fica aberto: lê uma linha por fala e avisa S (começou) / E (terminou) / X (erro)
PS = r"""
$ErrorActionPreference='Stop'
try { Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer
  $v=$s.GetInstalledVoices()|?{$_.VoiceInfo.Culture.Name -eq 'pt-BR'}|select -First 1
  if(-not $v){ [Console]::Out.WriteLine('X Nenhuma voz em português (pt-BR) instalada no Windows.'); [Console]::Out.Flush() }
  else { $s.SelectVoice($v.VoiceInfo.Name) }; $s.Rate=1
} catch { [Console]::Out.WriteLine('X ' + $_.Exception.Message); [Console]::Out.Flush(); exit }
[Console]::Out.WriteLine('R'); [Console]::Out.Flush()
while(($l=[Console]::In.ReadLine()) -ne $null){
  try { $p=$l.Split(' '); $t=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($p[-1]))
    if($p[0] -eq 'WAV'){ $s.SetOutputToWaveFile([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($p[1]))); $s.Speak($t); $s.SetOutputToDefaultAudioDevice(); [Console]::Out.WriteLine('W') }
    else { [Console]::Out.WriteLine('S'); [Console]::Out.Flush(); $s.Speak($t); [Console]::Out.WriteLine('E') }
  } catch { [Console]::Out.WriteLine('X ' + $_.Exception.Message) }
  [Console]::Out.Flush() }
"""


def limpar(texto):
    return re.sub(r"[*#`_>]|https?://\S+|[A-Z]:\\\S+", "", texto).strip()


class FalanteWindows:
    """Voz do Windows num processo só. on_evento('S'|'E'|'X', detalhe) é chamado de outra thread."""
    def __init__(self, on_evento):
        self.on_evento, self.proc, self.falando = on_evento, None, False
        self.lock = threading.Lock()

    def _garantir(self):
        if self.proc and self.proc.poll() is None:
            return
        self.proc = subprocess.Popen(["powershell", "-NoProfile", "-Command", PS], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                                     creationflags=subprocess.CREATE_NO_WINDOW)
        proc = self.proc
        threading.Thread(target=self._ler, args=(proc,), daemon=True).start()

    def _ler(self, proc):
        for linha in proc.stdout:
            tipo, _, det = linha.strip().partition(" ")
            if tipo in ("S", "E", "X", "W"):
                self.falando = tipo == "S"
                if proc is self.proc:  # eventos de um processo já parado não contam
                    self.on_evento(tipo, det)
        if proc is self.proc and self.falando:
            self.falando = False
            self.on_evento("E", "")

    def aquecer(self):
        with self.lock:
            self._garantir()

    def falar(self, texto, wav=None):
        texto = limpar(texto)
        if not texto:
            return
        b = lambda s: base64.b64encode(s.encode("utf-8")).decode()
        with self.lock:
            try:
                self._garantir()
                self.proc.stdin.write((f"WAV {b(wav)} {b(texto)}" if wav else f"SAY {b(texto)}") + "\n")
                self.proc.stdin.flush()
            except OSError as e:
                self.on_evento("X", f"não consegui iniciar a voz do Windows ({e})")

    def parar(self):
        with self.lock:
            if self.proc and self.proc.poll() is None and self.falando:
                p, self.proc = self.proc, None  # mata no meio da fala; o próximo falar() abre outro
                p.kill()
                self.falando = False
                self.on_evento("E", "parado")


class FalanteSistema:
    """Linux: voz do eSpeak NG (pt-BR), um processo por fala. Mesma interface e eventos da FalanteWindows."""
    def __init__(self, on_evento):
        self.on_evento, self.proc, self.falando = on_evento, None, False
        self.lock = threading.Lock()

    def aquecer(self):
        if not (shutil.which("espeak-ng") or shutil.which("espeak")):
            self.on_evento("X", "Nenhuma voz do sistema instalada (instale o pacote espeak-ng).")

    def falar(self, texto, wav=None):
        texto = limpar(texto)
        if not texto:
            return
        exe = shutil.which("espeak-ng") or shutil.which("espeak")
        if not exe:
            return self.on_evento("X", "não achei o espeak-ng para falar (instale o pacote espeak-ng)")
        self.parar()
        args = [exe, "-v", "pt-br", "-s", "165"] + (["-w", wav] if wav else []) + ["--", texto]
        with self.lock:
            try:
                proc = self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                    stderr=subprocess.PIPE)
            except OSError as e:
                return self.on_evento("X", f"não consegui iniciar a voz do sistema ({e})")
            if not wav:
                self.falando = True
                self.on_evento("S", "")
        threading.Thread(target=self._esperar, args=(proc, wav), daemon=True).start()

    def _esperar(self, proc, wav):
        erro = proc.stderr.read().decode("utf-8", "replace").strip()
        codigo = proc.wait()
        if proc is not self.proc:  # foi parado e substituído: o evento de fim já saiu
            return
        if wav:
            return self.on_evento("W" if codigo == 0 else "X", erro)
        if codigo not in (0, -9, -15):
            self.on_evento("X", erro or f"o espeak-ng saiu com o código {codigo}")
        if self.falando:
            self.falando = False
            self.on_evento("E", "")

    def parar(self):
        with self.lock:
            if self.proc and self.proc.poll() is None and self.falando:
                p, self.proc = self.proc, None
                p.kill()
                self.falando = False
                self.on_evento("E", "parado")


class VAD:
    """Silero VAD (o mesmo que vem no faster-whisper) rodando em tempo real, quadro a quadro (32 ms)."""
    N, CTX = 512, 64

    def __init__(self):
        import faster_whisper, onnxruntime as ort, numpy as np
        self.np = np
        op = ort.SessionOptions(); op.inter_op_num_threads = 1; op.intra_op_num_threads = 1
        caminho = Path(faster_whisper.__file__).parent / "assets" / "silero_vad_v6.onnx"
        self.s = ort.InferenceSession(str(caminho), sess_options=op, providers=["CPUExecutionProvider"])
        self.reset()

    def reset(self):
        np = self.np
        self.h = np.zeros((1, 1, 128), "float32"); self.c = np.zeros((1, 1, 128), "float32")
        self.ctx = np.zeros(self.CTX, "float32"); self.buf = np.zeros(0, "float32")
        self.rms = []  # nível de cada quadro devolvido por push (quem lê esvazia)

    def push(self, x):
        """Recebe amostras (16 kHz) e devolve a probabilidade de fala de cada quadro completo."""
        np = self.np
        self.buf = np.concatenate([self.buf, x.astype("float32")])
        probs = []
        while len(self.buf) >= self.N:
            q, self.buf = self.buf[:self.N], self.buf[self.N:]
            inp = np.concatenate([self.ctx, q])[None, :]
            out, self.h, self.c = self.s.run(None, {"input": inp, "h": self.h, "c": self.c})
            self.ctx = q[-self.CTX:]
            probs.append(float(np.ravel(out)[0]))
            self.rms.append(float(np.sqrt(np.mean(q * q))))
        return probs


class FimDeFala:
    """Decide quando enviar, só por fala humana (VAD), não por volume.
    - a fala só 'começa' com ~0,2 s seguidos de voz (toque de teclado e estalo não contam);
    - envia após `espera_s` sem fala desde a última palavra; pausas menores juntam tudo;
    - sem nenhuma fala: desiste em `sem_voz_s` (None = espera para sempre) e não envia nada;
    - falas longas: depois de `max_s` só encerra numa pausa de 1 s (não corta no meio)."""
    Q = 0.032  # duração de um quadro do VAD

    def __init__(self, espera_s=4.0, sem_voz_s=8.0, max_s=120.0, teto_s=300.0, continuo=False):
        self.espera_s, self.sem_voz_s, self.max_s, self.teto_s = espera_s, sem_voz_s, max_s, teto_s
        self.continuo = continuo
        self.t, self.seguidos, self.baixos, self.ativo, self.falou = 0.0, 0, 0, False, False
        self.ultima_voz = self.inicio = None
        self.motivo = ""
        self.piso = None  # nível mínimo para contar como a SUA voz (definido quando há conversa ao fundo)

    def quadro(self, p, rms=None):
        """p = probabilidade de fala do quadro (rms = nível dele). Devolve True quando é hora de encerrar."""
        piso = self.piso or 0.0
        if self.continuo:
            piso = max(piso, 0.002 if self.ativo else 0.003)
        if rms is not None and rms < piso:
            p = 0.0
        self.t += self.Q
        if not self.ativo:
            self.seguidos = self.seguidos + 1 if p >= (0.65 if self.continuo else 0.5) else 0
            if self.seguidos >= 6:  # ~0,19 s de voz seguida
                self.ativo = True
                if not self.falou:
                    self.inicio = self.t - self.seguidos * self.Q
                self.falou = True
                self.ultima_voz = self.t
        else:
            if p >= 0.35:  # histerese: dentro da fala aceita prob. menor
                self.ultima_voz, self.baixos = self.t, 0
            else:
                self.baixos += 1
                if self.baixos >= 10:  # 0,32 s abaixo: a frase parou
                    self.ativo, self.seguidos, self.baixos = False, 0, 0
        if self.falou:
            pausa = self.t - self.ultima_voz
            if pausa >= self.espera_s:
                self.motivo = f"{pausa:.1f}s sem fala depois da última palavra"
                return True
            if not self.continuo and self.t >= self.max_s and pausa >= 1.0:
                self.motivo = f"fala longa ({self.t:.0f}s), encerrada numa pausa"
                return True
            if self.t >= self.teto_s:
                self.motivo = f"teto de {self.teto_s:.0f}s"
                return True
        elif self.sem_voz_s and self.t >= self.sem_voz_s:
            self.motivo = f"nenhuma voz em {self.sem_voz_s:.0f}s"
            return True
        return False

    def restante(self):
        """Segundos até o envio automático, durante a pausa; None se ainda está falando ou não falou."""
        if not self.falou or self.ativo:
            return None
        pausa = self.t - self.ultima_voz
        return max(0.0, self.espera_s - pausa) if pausa >= 0.4 else None


class Microfone:
    """Um fluxo do sounddevice alimenta o gráfico (picos), o VAD e a transcrição.
    Modo manual: grava uma fala e avisa em fim_fala. Modo contínuo: entrega cada fala completa em on_fala(audio)."""
    BLOCO = 320  # 20 ms a 16 kHz
    PREROLL = 0.6  # s guardados antes do início da fala (não perde a primeira sílaba)

    def __init__(self, modelo="small"):
        self.modelo_nome, self.model, self.frames, self.stream = modelo, None, [], None
        self.niveis = collections.deque(maxlen=600)
        self.carregando, self.lock_modelo = threading.Lock(), threading.Lock()
        self.nome, self.detector, self.fim_fala, self.vad = "", None, threading.Event(), None
        self.continuo, self.on_fala, self.espera_s = False, None, 4.0  # envia 4 s depois da última palavra
        self.fila_wav, self.t0_seg = collections.deque(), None
        self._lk = threading.Lock()  # callback do áudio x descartar() da interface
        self.hist = collections.deque(maxlen=200)  # (p, rms) dos últimos ~6 s
        self.tem_nome = None   # função(texto) -> bool: a fala chamou "Jarvis"? (modo contínuo)
        self.gatilho = False   # ouviu o nome no meio de uma fala longa
        self.on_gatilho = None
        self._fim_wav = threading.Event()

    def disponivel(self):
        try:
            import sounddevice, faster_whisper  # noqa: F401
            return ""
        except ImportError:
            return "Para usar o microfone instale: python -m pip install faster-whisper sounddevice"

    @staticmethod
    def dispositivos():
        import sounddevice as sd
        nomes = [d["name"] for d in sd.query_devices() if d["max_input_channels"] > 0 and d["hostapi"] == 0]
        return nomes[1:] if plataforma.WINDOWS else nomes  # no Windows o primeiro é o "Mapeador de som"; no Linux, não

    def carregar(self):
        """Carrega o Whisper (demora alguns segundos na primeira vez)."""
        with self.carregando:
            if self.model is None:
                from faster_whisper import WhisperModel
                self.model = WhisperModel(self.modelo_nome, device="cpu", compute_type="int8")

    def _novo_detector(self):
        return FimDeFala(espera_s=self.espera_s, sem_voz_s=None if self.continuo else 8.0, continuo=self.continuo)

    def _callback(self, dados, *_):
        import numpy as np
        # O driver reutiliza o buffer depois do callback. Preserve este bloco para o Whisper.
        x = np.asarray(dados, "float32").reshape(-1).copy()
        self.niveis.append(float(np.abs(x).max()) if len(x) else 0.0)
        if self.detector is None:  # só medidor (teste de microfone)
            self.frames.append(x)
            return
        with self._lk:
            self._processar(x)

    def _processar(self, x):
        d = self.detector
        if not d.falou and self.continuo:  # antes da fala guarda só um pouco (pré-rolagem)
            self.frames.append(x)
            excesso = sum(len(f) for f in self.frames) - int(self.PREROLL * 16000)
            while excesso > 0 and self.frames and len(self.frames[0]) <= excesso:
                excesso -= len(self.frames.pop(0))
        else:
            self.frames.append(x)
        probs = self.vad.push(x)
        niveis, self.vad.rms = self.vad.rms, []
        for p, r in zip(probs, niveis):
            self.hist.append((p, r))
            if not d.falou and d.seguidos == 5:
                self.t0_seg = time.time() - 0.16
            if d.quadro(p, r):
                self._fechar()
                break
        if not self.continuo and d.falou and d.piso is None and d.t - d.inicio > 1.2:
            self._medir_sua_voz(d, 1.2)  # manual: quem apertou o botão começou falando

    def _medir_sua_voz(self, d, janela_s, limitar=False):
        """Nível da sua voz = os quadros de voz mais fortes da janela; o que for bem mais baixo vira 'silêncio'."""
        import numpy as np
        n = int(janela_s / FimDeFala.Q)
        voz = [r for p, r in list(self.hist)[-n:] if p >= 0.5]
        if len(voz) >= 8:
            d.piso = 0.35 * float(np.percentile(voz, 90))
            if limitar:  # se o fundo for tão alto quanto você: encerra numa pausa de 1 s (só no modo "Jarvis")
                d.max_s = min(d.max_s, d.t + 12)
            return d.piso

    def _voz_perto(self):
        """Com conversa ao fundo: há ≥0,4 s de voz no último segundo bem mais forte (2,5×) que a voz de fundo?
        Quem fala perto do microfone é você; amigos na sala ou numa chamada no alto-falante chegam mais baixo."""
        import numpy as np
        h = list(self.hist)
        voz = [r for p, r in h if p >= 0.5]
        if len(voz) < 40:  # pouca voz: não há 'fundo' para comparar
            return None
        fundo = float(np.percentile(voz, 40))
        forte = [r for p, r in h[-31:] if p >= 0.5 and r >= 2.5 * fundo]
        if len(forte) < 12:
            return None
        piso = max(0.35 * float(np.percentile(forte, 90)), 1.5 * fundo)
        i, fraco = len(h) - 1, 0  # volta até onde a voz forte começou (aceita respiros de até 0,4 s)
        while i > 0 and fraco < 13:
            fraco = 0 if h[i][1] >= piso else fraco + 1
            i -= 1
        return piso, (len(h) - i) * FimDeFala.Q + 0.8

    def _vigiar_nome(self, fim):
        """Modo contínuo: com gente falando ao fundo a pausa de silêncio nunca chega. A cada ~1,5 s de fala sem fim,
        procura 'Jarvis' nos últimos 4 s; achando, recorta a fala dali e passa a ignorar vozes mais baixas que a sua."""
        import numpy as np
        ultimo_whisper = 0.0
        while not fim.is_set():
            time.sleep(0.5)
            d = self.detector
            if not (self.continuo and self.tem_nome and d and d.falou and not self.gatilho):
                continue
            perto = self._voz_perto()
            if perto:
                piso, desde = perto
                with self._lk:
                    if self.detector is not d:
                        continue
                    self.gatilho, d.piso = True, piso
                    d.max_s = min(d.max_s, d.t + 15)
                    total, guardar = 0, []
                    for fr in reversed(self.frames):  # guarda desde onde a sua voz (mais forte) começou
                        guardar.append(fr); total += len(fr)
                        if total >= desde * 16000:
                            break
                    self.frames = guardar[::-1]
                if self.on_gatilho:
                    self.on_gatilho("(voz perto do microfone)", piso)
                continue
            # pedido comum (curto): não disputa o processador com a transcrição que vem a seguir
            if d.t - (d.inicio or d.t) < 6 or time.time() - ultimo_whisper < 1.5:
                continue
            ultimo_whisper = time.time()
            with self._lk:
                audio = np.concatenate(self.frames)[-4 * 16000:] if self.frames else None
            if audio is None or len(audio) < 16000:
                continue
            try:
                t, _ = self.transcrever(audio)
            except Exception:
                continue
            if not self.tem_nome(t):
                continue
            with self._lk:
                if self.detector is not d:
                    continue
                self.gatilho = True
                total, guardar = 0, []
                for fr in reversed(self.frames):  # a fala passa a começar ~5 s antes de agora (o nome está aí)
                    guardar.append(fr); total += len(fr)
                    if total >= 5 * 16000:
                        break
                self.frames = guardar[::-1]
                piso = self._medir_sua_voz(d, 4.0, limitar=True)
            if self.on_gatilho:
                self.on_gatilho(t, piso)

    def _fechar(self):
        import numpy as np
        d = self.detector
        audio = np.concatenate(self.frames) if self.frames else np.zeros(0, "float32")
        if d.piso:
            audio = limpar_fundo(audio, d.piso)
        if self.continuo:
            inicio = self.t0_seg
            self.frames, self.detector, self.t0_seg, self.gatilho = [], self._novo_detector(), None, False
            self.vad.reset(); self.hist.clear()
            if d.falou and self.on_fala:
                threading.Thread(target=self.on_fala, args=(audio, d.motivo, inicio), daemon=True).start()
        else:
            self.fim_fala.set()
            self.detector_final = d

    def iniciar(self, dispositivo=None, wav=None, auto=True, continuo=False, on_fala=None):
        self.frames = []
        self.niveis.clear()
        self.fim_fala, self.detector_final = threading.Event(), None
        self.continuo, self.on_fala = continuo, on_fala
        if auto:
            self.vad = self.vad or VAD()
            self.vad.reset()
            self.detector = self._novo_detector()
        else:
            self.detector = None
        self.t0_seg, self.gatilho = None, False
        self._fim_wav = threading.Event()
        if continuo:
            threading.Thread(target=self._vigiar_nome, args=(self._fim_wav,), daemon=True).start()
        if wav is not None or dispositivo == "@teste":  # teste: alimenta o MESMO callback, no ritmo real
            import numpy as np
            if wav:
                self.fila_wav.append(wav)
            self.nome = "arquivo de teste"
            self.stream = None
            def tocar():
                silencio = np.zeros(self.BLOCO, "float32")
                ocioso = 0.0
                while not self._fim_wav.is_set():
                    if self.fila_wav:
                        a = ler_wav(self.fila_wav.popleft())
                        for i in range(0, len(a), self.BLOCO):
                            if self._fim_wav.is_set():
                                break
                            self._callback(a[i:i + self.BLOCO])
                            time.sleep(self.BLOCO / 16000)
                        ocioso = 0.0
                    else:  # entre arquivos, silêncio digital
                        self._callback(silencio)
                        time.sleep(self.BLOCO / 16000)
                        ocioso += self.BLOCO / 16000
                        if not self.continuo and ocioso > 12:
                            break
            threading.Thread(target=tocar, daemon=True).start()
            return
        import sounddevice as sd
        dev = f"{dispositivo}, MME" if dispositivo else None
        self.nome = sd.query_devices(dev, "input")["name"]
        self.stream = sd.InputStream(samplerate=16000, channels=1, dtype="float32", device=dev,
                                     blocksize=self.BLOCO, callback=self._callback)
        self.stream.start()

    def descartar(self):
        """Modo contínuo: joga fora a fala em andamento (ex.: eco da própria voz do JARVIS)."""
        if self.continuo and self.detector is not None:
            with self._lk:
                self.frames, self.detector, self.t0_seg, self.gatilho = [], self._novo_detector(), None, False
                self.vad.reset(); self.hist.clear()

    def injetar(self, wav):
        """Teste: põe um WAV na fila do microfone contínuo."""
        self.fila_wav.append(wav)

    def parar(self):
        if self.stream:
            self.stream.stop(); self.stream.close(); self.stream = None
        self._fim_wav.set()

    def restante(self):
        return self.detector.restante() if self.detector else None

    def falando_agora(self):
        return bool(self.detector and self.detector.ativo)

    def audio_segmento(self, max_s=None):
        """Áudio da fala atual (para checagens rápidas, como 'Jarvis, para')."""
        import numpy as np
        a = np.concatenate(self.frames) if self.frames else np.zeros(0, "float32")
        return a[-int(max_s * 16000):] if max_s else a

    def transcrever(self, audio=None, filtro=True):  # filtro=False: sem o VAD do Whisper (ditado bem curto)
        """Devolve (texto, motivo). motivo explica quando não há texto."""
        import numpy as np
        if audio is None:
            if not self.frames:
                return "", "nenhum áudio chegou do microfone"
            d = getattr(self, "detector_final", None) or self.detector
            if d is not None and not d.falou:
                return "", ("o microfone não captou som" if max(self.niveis, default=0) < 0.02
                            else "só ouvi ruído, nenhuma fala")
            audio = np.concatenate(self.frames)
        pico = float(np.abs(audio).max()) if len(audio) else 0.0
        if pico < 0.002:  # silêncio digital: microfone mudo ou desligado
            return "", "o microfone não captou som"
        if pico < 0.25:  # microfone baixo (ex.: Realtek do notebook): o VAD já disse que é voz, então só aumenta o ganho
            audio = audio * min(30.0, 0.25 / pico)
        self.carregar()
        with self.lock_modelo:
            segs, _ = self.model.transcribe(
                audio, language="pt", beam_size=6, patience=1.2,
                temperature=0.0, condition_on_previous_text=False,
                hotwords="Jarvis, WhatsApp, Facebook, Roblox Studio",
                vad_filter=filtro, vad_parameters={"speech_pad_ms": 400, "threshold": 0.4},
            )  # sem initial_prompt: com ele o Whisper 'repete' o prompt em áudio curto/cortado
            t = " ".join(s.text.strip() for s in segs).strip()
        return t, ("" if t else "não entendi nenhuma palavra")


def nivel_fala(audio):
    """Nível típico da fala (p90 do RMS em janelas de 32 ms): quem fala perto do microfone fica alto; a sala, baixo."""
    import numpy as np
    n = 512
    r = [float(np.sqrt(np.mean(audio[i:i + n] ** 2))) for i in range(0, len(audio) - n + 1, n)]
    return float(np.percentile(r, 90)) if r else 0.0


def limpar_fundo(audio, piso):
    """Abaixa (não corta) os trechos mais fracos que a sua voz: o Whisper transcreve só o seu pedido."""
    import numpy as np
    a = audio.copy()
    n = 512
    forte = [float(np.sqrt(np.mean(a[i:i + n] ** 2))) >= piso for i in range(0, len(a), n)]
    for k, i in enumerate(range(0, len(a), n)):
        if not any(forte[max(0, k - 10):k + 11]):  # mantém 0,3 s em volta da sua voz (consoantes fracas como o "J")
            a[i:i + n] *= 0.05
    return a


def ler_wav(caminho):
    import numpy as np, wave
    with wave.open(caminho) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype("float32") / 32768
        sr = w.getframerate()
    if sr != 16000:
        a = np.interp(np.arange(0, len(a), sr / 16000), np.arange(len(a)), a).astype("float32")
    return a


class Falante:
    """Voz neural local (Piper) tocada pelo sounddevice; cai para a voz do sistema (Windows ou eSpeak NG) se faltar.
    on_evento('S'|'E'|'X'|'W', detalhe) é chamado de outra thread no início/fim reais da reprodução."""
    def __init__(self, on_evento, voz=None):
        self.on_evento, self.voz_nome = on_evento, voz
        self.win = FalanteWindows(on_evento) if plataforma.WINDOWS else FalanteSistema(on_evento)
        self.voice, self.carregada, self.lock = None, None, threading.Lock()
        self.gen, self.falando = 0, False
        self.nivel_fala = 0.0
        self.niveis_fala = collections.deque(maxlen=200)

    def _piper(self):
        nome = self.voz_nome or (vozes()[0] if vozes()[0] != VOZ_WINDOWS else None)
        if not nome or nome == VOZ_WINDOWS:
            return None
        if nome == VOZ_NATURAL:
            nome = MODELO_FABER
        if self.carregada != nome:
            import warnings
            warnings.filterwarnings("ignore", category=DeprecationWarning)
            from piper import PiperVoice
            self.voice, self.carregada = PiperVoice.load(str(VOZES_DIR / (nome + ".onnx"))), nome
        return self.voice

    def aquecer(self):
        try:
            if self.voz_nome in (None, VOZ_NATURAL):
                preparar_faber()
            with self.lock:
                v = self._piper()
            if v:
                list(v.synthesize("ok"))  # primeira síntese é mais lenta
            else:
                self.win.aquecer()
        except Exception as e:
            self.on_evento("X", f"Não consegui preparar a voz neural ({e}). Usando a voz {SISTEMA}.")
            self.win.aquecer()

    def falar(self, texto, wav=None):
        texto = limpar(texto)
        if not texto:
            return
        self.parar()
        try:
            with self.lock:
                v = self._piper()
        except Exception as e:
            v = None
            self.on_evento("X", f"voz neural indisponível ({e}); usando a voz {SISTEMA}")
        if not v:
            return self.win.falar(texto, wav)
        gen = self.gen
        threading.Thread(target=self._tocar, args=(v, texto, wav, gen), daemon=True).start()

    def _tocar(self, v, texto, wav, gen):
        import numpy as np, sounddevice as sd
        try:
            partes = []
            for ch in v.synthesize(texto):  # uma frase por vez: começa a tocar antes de sintetizar tudo
                if gen != self.gen:
                    return
                a = ch.audio_float_array.astype("float32")
                if wav:
                    partes.append(a); continue
                if not self.falando:
                    self.falando = True
                    self.on_evento("S", "")
                sr = ch.sample_rate
                bloco = max(1, int(sr * 0.02))  # ~20 ms por bloco para sincronizar com a animação
                with sd.OutputStream(samplerate=sr, channels=1, dtype="float32") as stream:
                    for i in range(0, len(a), bloco):
                        if gen != self.gen:
                            break
                        pedaco = a[i:i + bloco]
                        rms = float(np.sqrt(np.mean(pedaco * pedaco))) if len(pedaco) else 0.0
                        pico = float(np.abs(pedaco).max()) if len(pedaco) else 0.0
                        nv = min(1.0, max(rms * 3.2, pico * 0.85))
                        self.nivel_fala = nv
                        self.niveis_fala.append(nv)
                        stream.write(pedaco.reshape(-1, 1))
                self.nivel_fala = 0.0
            if wav:
                import wave
                pcm = (np.concatenate(partes) * 32767).clip(-32768, 32767).astype("<i2")
                with wave.open(wav, "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(ch.sample_rate); w.writeframes(pcm.tobytes())
                self.on_evento("W", "")
        except Exception as e:
            self.on_evento("X", f"não consegui tocar a voz ({e})")
        finally:
            self.nivel_fala = 0.0
            if self.falando and gen == self.gen:
                self.falando = False
                self.on_evento("E", "")

    def parar(self):
        self.win.parar()
        self.nivel_fala = 0.0
        if self.falando:
            import sounddevice as sd
            self.gen += 1
            self.falando = False
            sd.stop()
            self.on_evento("E", "parado")
        else:
            self.gen += 1


if __name__ == "__main__":  # autoteste do FimDeFala (probabilidades sintéticas, quadros de 32 ms)
    Q = FimDeFala.Q
    def rodar(seq, **kw):
        d = FimDeFala(**kw)
        for i, p in enumerate(seq):
            if d.quadro(p):
                return d, (i + 1) * Q
        return d, None
    fala = lambda s: [0.9] * int(s / Q)
    sil = lambda s: [0.02] * int(s / Q)
    # 1) envia 4 s depois da última palavra (não 1 s)
    d, t = rodar(sil(0.5) + fala(2) + sil(6))
    assert t and abs(t - (2.5 + 4.0)) < 0.1, t
    # 2) pausa de 3 s e mais fala: um envio só, no fim
    d, t = rodar(sil(0.5) + fala(1.5) + sil(3) + fala(1.5) + sil(6))
    assert t and abs(t - (6.5 + 4.0)) < 0.1, t
    # 3) só ruído: nunca 'fala' → desiste sem enviar
    d, t = rodar([0.3, 0.6, 0.2] * 200)
    assert not d.falou and "nenhuma voz" in d.motivo
    # 4) toques curtos (1-2 quadros) na pausa não reiniciam a contagem
    toques = (sil(0.4) + [0.8, 0.7]) * 5
    d, t = rodar(sil(0.3) + fala(2) + toques + sil(6))
    assert t and abs(t - (2.3 + 4.0)) < 0.15, t
    # 5) ditado de 40 s com pausas curtas: não corta aos 30 s
    dit = sil(0.3)
    for _ in range(20):
        dit += fala(1.6) + sil(0.4)
    d, t = rodar(dit + sil(6))
    assert t and t > 40 and abs(t - (len(dit) * Q - 0.4 + 4.0)) < 0.2, t
    # 6) contagem regressiva aparece na pausa e some quando volta a falar
    d = FimDeFala()
    for p in sil(0.2) + fala(1) + sil(2):
        d.quadro(p)
    assert 1.8 < d.restante() < 2.2
    for p in fala(0.5):
        d.quadro(p)
    assert d.restante() is None
    # 7) com piso: conversa ao fundo (nível baixo) não impede o envio 4 s depois da sua última palavra
    d = FimDeFala(sem_voz_s=None)
    seq = [(0.9, 0.2)] * int(2 / Q) + [(0.9, 0.02)] * int(8 / Q)
    fim = None
    for i, (p, r) in enumerate(seq):
        if i == int(1.5 / Q):
            d.piso = 0.07
        if d.quadro(p, r):
            fim = (i + 1) * Q; break
    assert fim and abs(fim - 6.0) < 0.15, fim
    print("ok")
