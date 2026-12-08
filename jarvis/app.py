"""Janela do JARVIS (tkinter): painel de voz, conversa e configurações."""
import ctypes, ctypes.wintypes, json, math, os, queue, re, shutil, subprocess, sys, threading, time, traceback
import tkinter as tk
from tkinter import ttk, filedialog
from pathlib import Path
import core, voz

BG, PANEL, PANEL_ALT, LINE, LINE_HI = "#050914", "#0b1322", "#101b30", "#183652", "#25547d"
FG, DIM, CYAN, CYAN_D, AMBER, GREEN = "#e2eff8", "#6f869e", "#3fd7ff", "#1a6885", "#ffb547", "#3ee8a5"
PLACEHOLDER = "Digite um comando ou pergunte algo ao Jarvis..."
LOG = core.APP_DIR / "jarvis.log"
NOME = r"(?:jarvis|jarbas|jarvas|jarves|jarvez|jarviz|javes|javis|jervis|djarvis|jarvi|járvis)"  # inclui erros comuns do Whisper com ruído
WAKE = re.compile(r"^\W*(?:\w+\W+){0,3}?" + NOME + r"\b[\s,.!?]*", re.I)  # nome nas 4 primeiras palavras: "Oi, Jarvis", "Bom dia Jarvis"
NOME_FIM = re.compile(r"[\s,]+" + NOME + r"\W*$", re.I)  # "quanto é oito mais cinco, Jarvis?"
SAUDACAO = re.compile(r"^\W*(?:oi|olá|ola|e aí|e ai|ei|hey|fala|bom dia|boa tarde|boa noite|tudo bem)\b", re.I)


def _parece_nome(palavra):
    import difflib
    p = palavra.lower()  # "Xarvis", "Carves", "Charvis": o Whisper erra o nome com ruído; "Jardins" não conta
    return bool(re.fullmatch(r"[cxjdgsz]h?[aeé]r?[vb][aeiíy][sz]", p)) and difflib.SequenceMatcher(None, p, "jarvis").ratio() >= 0.6


def chamado(t):
    """Devolve (disse o nome?, pedido sem o nome, trecho antes do nome)."""
    m = WAKE.match(t)
    if m:
        return True, t[m.end():].strip(" ,.!?"), t[:m.end()]
    m = NOME_FIM.search(t)
    if m:
        return True, t[:m.start()].strip(" ,.!?"), ""
    palavras = list(re.finditer(r"\w+", t))
    for p in palavras[:4]:
        if _parece_nome(p.group()):
            return True, t[p.end():].strip(" ,.!?"), t[:p.end()]
    if palavras and _parece_nome(palavras[-1].group()):
        return True, t[:palavras[-1].start()].strip(" ,.!?"), ""
    return False, t.strip(" ,.!?"), ""
PARA = re.compile(r"^(?:para|pare|parar|chega|silêncio|silencio|cala a boca|cala|stop|pode parar)\W*$", re.I)
DESCANSA = re.compile(r"^(?:pode )?(?:descansar|descansa|dormir|dorme)\W*$|^(?:obrigado|valeu)?,? ?pode descansar", re.I)
SIM = re.compile(r"^(?:sim|pode|claro|confirmo|confirma|isso|ok|manda|pode sim|sim,? pode|positivo)\b", re.I)
NAO = re.compile(r"^(?:não|nao|cancela|deixa|nem|negativo|melhor não)\b", re.I)
MODS = {"alt": 1, "ctrl": 2, "control": 2, "shift": 4, "win": 8}
ESTADOS = {"pronto": "Pronto", "ouvindo": "Ouvindo", "transcrevendo": "Transcrevendo", "pensando": "Pensando", "falando": "Falando"}


def nivel_visual(a):
    """Pico bruto (0..1) → altura da onda: tira o chiado de fundo e realça voz baixa."""
    return min(1.0, max(0.0, a - 0.01) / 0.35) ** 0.6


def desenhar_onda(cv, niveis, x0, x1, cy, altura, cor, largura=2, tag="onda"):
    """Envelope espelhado dos picos reais, avançando da direita para a esquerda."""
    cv.delete(tag)
    passo = 3
    n = max(2, int((x1 - x0) / passo))
    vals = list(niveis)[-n:]
    vals = [0.0] * (n - len(vals)) + vals
    env, suav = 0.0, []
    for v in vals:  # ataque imediato (não esconde o começo das palavras), queda suave
        env = max(nivel_visual(v), env * 0.75)
        suav.append(env)
    top = [(x0 + i * passo, cy - max(0.6, e * altura)) for i, e in enumerate(suav)]
    bot = [(x, 2 * cy - y) for x, y in reversed(top)]
    cv.create_polygon(*[c for p in top + bot for c in p], fill=cor, outline=cor, width=1, smooth=True, tags=tag)
    cv.create_line(x0, cy, x1, cy, fill=CYAN_D, tags=tag)


class App:
    def __init__(self, roteiro=None):
        self.cfg = core.load_config()
        self.roteiro = json.loads(Path(roteiro).read_text("utf-8")) if roteiro else None
        for k, v in (self.roteiro or {}).get("config", {}).items():
            self.cfg[k] = v
        self.q = queue.Queue()
        self.agent = core.Agent(self.cfg, self)
        self.mic = voz.Microfone(self.cfg.get("whisper_modelo", "small"))
        self.mic.espera_s = float(self.cfg.get("espera_s", 4.0))
        self.falante = voz.Falante(lambda k, d: self.q.put((None, "fala", k, d)), self.cfg.get("voz") or None)
        self.run_id, self.busy, self.recording, self.via_voz = 0, False, False, False
        self.state, self.t0, self.asks, self.queued, self.last_text = "pronto", time.time(), [], None, ""
        self.actions, self.pending_choices, self.transcript = {}, None, []
        self.ollama_lock, self.speak_pending = threading.Lock(), False
        self.escuta = False          # modo "Atender por Jarvis" ligado
        self.janela_ate = 0.0        # até quando aceito fala sem dizer "Jarvis" (conversa aberta)
        self.nivel_voce = None       # nível da sua voz nas falas aceitas (separa você de quem está longe do microfone)
        self.tts = [0.0, 0.0]        # início/fim da última fala do JARVIS (para ignorar o eco)
        self.voz_ask = None          # resposta por voz pendente (sim/não)
        self.segs = 0                # falas completas processadas no modo contínuo
        self.acao_atual, self._barge = "", None
        self._boot_done, self._boot_steps = False, {"voz": False, "whisper": False, "modelo": False}
        self._has_placeholder = False

        try:  # nitidez em 125%/150%: o Tk passa a escalar fontes pelo DPI real
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
        self.root = tk.Tk()
        if os.environ.get("JARVIS_ESCALA"):  # teste: simula a escala do Windows
            self.root.tk.call("tk", "scaling", float(os.environ["JARVIS_ESCALA"]) * 96 / 72)
        self.k = self.root.tk.call("tk", "scaling") / (96 / 72)  # 1.0 = 100%
        self.root.report_callback_exception = lambda *e: (
            self.write_log("".join(traceback.format_exception(*e))), self.say(f"Erro na interface: {e[1]}", "warn"))
        self.root.title("JARVIS")
        self.root.configure(bg=BG)
        self.root.geometry(os.environ.get("JARVIS_TAMANHO") or f"{self.px(1000)}x{self.px(680)}")
        self.root.minsize(self.px(420), self.px(460))
        self.build()
        self.root.after(30, self.pump)
        self.root.after(33, self.tick)
        self.root.after(200, self.startup)
        self.vivo = time.time()
        threading.Thread(target=self.vigia, daemon=True, name="vigia").start()

    def px(self, v):
        return int(v * self.k)

    # ---------- montagem ----------
    def _btn(self, parent, text, cmd, fg=FG, bg=PANEL, **kw):
        hover_bg = kw.pop("hover_bg", PANEL_ALT if bg == PANEL else bg)
        hover_bd = kw.pop("hover_bd", CYAN_D if bg == PANEL else CYAN)
        b = tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg, activebackground=LINE_HI, activeforeground=fg,
                      bd=0, padx=12, pady=5, font=("Segoe UI", 10), cursor="hand2", highlightthickness=1,
                      highlightbackground=LINE, **kw)
        b.bind("<Enter>", lambda e: b.config(bg=hover_bg, highlightbackground=hover_bd))
        b.bind("<Leave>", lambda e: b.config(bg=bg, highlightbackground=LINE))
        return b

    def build(self):
        st = ttk.Style(); st.theme_use("clam")
        st.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG, bordercolor=LINE, rowheight=self.px(24))
        st.configure("Treeview.Heading", background=BG, foreground=DIM, bordercolor=LINE, relief="flat")
        st.map("Treeview", background=[("selected", LINE)])
        st.configure("TCombobox", fieldbackground=PANEL, background=PANEL, foreground=FG, arrowcolor=CYAN, bordercolor=LINE)
        st.map("TCombobox", fieldbackground=[("readonly", PANEL)], foreground=[("readonly", FG)], selectbackground=[("readonly", PANEL)])
        st.configure("Vertical.TScrollbar", background=PANEL, troughcolor=BG, arrowcolor=DIM, bordercolor=BG)
        self.root.option_add("*TCombobox*Listbox.background", PANEL)
        self.root.option_add("*TCombobox*Listbox.foreground", FG)

        top = tk.Frame(self.root, bg=BG); top.pack(fill="x", padx=14, pady=(10, 6))
        tk.Label(top, text="J.A.R.V.I.S.", fg=CYAN, bg=BG, font=("Segoe UI Semibold", 14)).pack(side="left")
        self.state_lbl = tk.Label(top, text="● Pronto", fg=DIM, bg=PANEL, font=("Segoe UI Semibold", 9),
                                  padx=10, pady=3, highlightthickness=1, highlightbackground=LINE)
        self.state_lbl.pack(side="left", padx=12)
        self._btn(top, "Configurações", self.open_settings).pack(side="right")
        motor = self.cfg.get("modelo_local", "local")
        self.motor_lbl = tk.Label(top, text=motor, fg=DIM, bg=PANEL, font=("Segoe UI", 9),
                                  padx=8, pady=3, highlightthickness=1, highlightbackground=LINE)
        self.motor_lbl.pack(side="right", padx=(0, 8))
        tk.Frame(self.root, bg=LINE, height=1).pack(fill="x", padx=14, pady=(0, 6))

        # rodapé primeiro: sempre visível, mesmo em janela pequena
        bar = tk.Frame(self.root, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        bar.pack(side="bottom", fill="x", padx=12, pady=(4, 12))
        self.entry = tk.Entry(bar, bg=PANEL, fg=FG, bd=0, insertbackground=CYAN, font=("Segoe UI", 11))
        self.entry.pack(side="left", fill="x", expand=True, padx=12, pady=10)
        self.entry.bind("<Return>", lambda e: self.send())
        self.entry.bind("<FocusIn>", self._entry_focus_in)
        self.entry.bind("<FocusOut>", self._entry_focus_out)
        self._set_placeholder()
        self.mic_btn = self._btn(bar, "🎤 Microfone", self.toggle_mic); self.mic_btn.pack(side="left", padx=2)
        self._btn(bar, "Enviar", self.send, fg=BG, bg=CYAN, hover_bg="#6be2ff").pack(side="left", padx=2)
        self._btn(bar, "■ Parar", self.interrupt, fg=AMBER).pack(side="left", padx=(2, 8))

        # frase que chegou enquanto ele trabalhava (não some)
        self.pend = tk.Frame(self.root, bg=BG)
        self.pend_lbl = tk.Label(self.pend, fg=AMBER, bg=BG, font=("Segoe UI", 10), anchor="w", justify="left")
        self.pend_lbl.pack(side="left", fill="x", expand=True, padx=(14, 6))
        for t, c in (("Descartar", self.pend_drop), ("Parar e enviar agora", self.pend_now), ("Enviar quando terminar", self.pend_later)):
            self._btn(self.pend, t, c, fg=AMBER if "agora" in t else FG).pack(side="right", padx=3)

        self.main = tk.Frame(self.root, bg=BG); self.main.pack(fill="both", expand=True, padx=12)
        self.voice = tk.Frame(self.main, bg=BG)
        self.cv = tk.Canvas(self.voice, bg=BG, highlightthickness=0, height=self.px(300))
        self.cv.pack(fill="both", expand=True)
        self.end_btn = tk.Frame(self.voice, bg=BG)
        b = self._btn(self.end_btn, "Enviar agora", self.stop_listening, fg=BG, bg=CYAN, hover_bg="#6be2ff")
        b.config(font=("Segoe UI Semibold", 11), activebackground=CYAN); b.pack(side="left", padx=4)
        self._btn(self.end_btn, "Cancelar", self.cancelar_gravacao).pack(side="left", padx=4)
        self.cont_lbl = tk.Label(self.end_btn, text="", fg=CYAN, bg=BG, font=("Segoe UI", 10), width=16, anchor="w")
        self.cont_lbl.pack(side="left", padx=8)
        self.you = tk.Label(self.voice, fg=DIM, bg=BG, font=("Segoe UI", 11), anchor="w", justify="left", text="")
        self.you.pack(fill="x", padx=8, pady=(6, 0))
        self.him = tk.Label(self.voice, fg=FG, bg=BG, font=("Segoe UI", 14), anchor="w", justify="left", text="")
        self.him.pack(fill="x", padx=8, pady=(2, 8))

        self.side = tk.Frame(self.main, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        side_hdr = tk.Frame(self.side, bg=PANEL_ALT)
        side_hdr.pack(fill="x")
        tk.Label(side_hdr, text="CONVERSA", fg=DIM, bg=PANEL_ALT, font=("Segoe UI Semibold", 8), anchor="w").pack(side="left", padx=10, pady=6)
        clr = tk.Label(side_hdr, text="Limpar", fg=DIM, bg=PANEL_ALT, font=("Segoe UI", 8), cursor="hand2")
        clr.pack(side="right", padx=10, pady=6)
        clr.bind("<Button-1>", lambda e: self.clear_chat())
        clr.bind("<Enter>", lambda e: clr.config(fg=CYAN))
        clr.bind("<Leave>", lambda e: clr.config(fg=DIM))
        tk.Frame(self.side, bg=LINE, height=1).pack(fill="x")
        self.chat = tk.Text(self.side, bg=PANEL, fg=FG, bd=0, wrap="word", font=("Segoe UI", 10), padx=12, pady=8,
                            cursor="arrow", spacing3=6, highlightthickness=0)
        sb = ttk.Scrollbar(self.side, command=self.chat.yview); self.chat.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); self.chat.pack(fill="both", expand=True)
        self.chat.tag_config("user_lbl", foreground=CYAN, font=("Segoe UI Semibold", 9))
        self.chat.tag_config("bot_lbl", foreground=GREEN, font=("Segoe UI Semibold", 9))
        self.chat.tag_config("user", foreground=FG)
        self.chat.tag_config("bot", foreground=FG)
        self.chat.tag_config("prog", foreground=DIM, font=("Segoe UI", 9, "italic"))
        self.chat.tag_config("warn", foreground=AMBER)
        self.chat.configure(state="disabled")
        self.layout = None
        self.root.bind("<Configure>", self.relayout)
        self.cv.bind("<Configure>", lambda e: self.draw(force=True))
        if not self.roteiro:
            self._build_splash()

    def _set_placeholder(self):
        if not self.entry.get():
            self._has_placeholder = True
            self.entry.insert(0, PLACEHOLDER)
            self.entry.config(fg=DIM)

    def _entry_focus_in(self, _=None):
        if self._has_placeholder:
            self._has_placeholder = False
            self.entry.delete(0, "end")
            self.entry.config(fg=FG)

    def _entry_focus_out(self, _=None):
        if not self.entry.get().strip():
            self._set_placeholder()

    def clear_chat(self):
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")

    def relayout(self, _=None):
        wide = self.root.winfo_width() >= self.px(860)
        if wide == self.layout:
            return self.wrap_labels()
        self.layout = wide
        self.voice.pack_forget(); self.side.pack_forget()
        if wide:  # painel de voz à esquerda, conversa à direita
            self.voice.pack(side="left", fill="both", expand=True)
            self.side.pack(side="right", fill="both", padx=(10, 0), pady=(0, 4))
            self.side.config(width=self.px(360)); self.side.pack_propagate(False)
        else:  # empilhado: painel em cima, conversa embaixo
            self.side.pack_propagate(True)
            self.voice.pack(side="top", fill="both", expand=True)
            self.side.pack(side="top", fill="both", expand=False, pady=(0, 4))
            self.chat.config(height=6)
        self.root.after(10, self.wrap_labels)

    def wrap_labels(self):
        w = max(200, self.voice.winfo_width() - 20)
        self.you.config(wraplength=w); self.him.config(wraplength=w)

    # ---------- estados e painel ----------
    def set_state(self, s, detalhe=""):
        if s != self.state:
            self.write_log(f"[estado] {ESTADOS[s]}{' — ' + detalhe if detalhe else ''}")
            self.root.after(0, self.atualiza_bandeja)
        self.state = s
        cor = {"pronto": DIM, "ouvindo": CYAN, "transcrevendo": CYAN, "pensando": CYAN, "falando": GREEN}[s]
        bd = LINE if s == "pronto" else (GREEN if s == "falando" else CYAN_D)
        self.state_lbl.config(text="● " + (detalhe or ESTADOS[s]), fg=cor, highlightbackground=bd)
        if s == "ouvindo" and self.recording:
            self.end_btn.pack(before=self.you, pady=(2, 4))
            self.mic_btn.config(text="■ Enviar agora", fg=CYAN)
        else:
            self.end_btn.pack_forget()
            self.mic_btn.config(text="🎤 Microfone", fg=FG)
        self.draw(force=True)

    def contagem(self):
        """'Enviando em 3…' durante a pausa; vazio enquanto você fala."""
        r = self.mic.restante() if (self.recording or self.escuta) else None
        return f"Enviando em {math.ceil(r)}…" if r is not None and r > 0 else ""

    def vigia(self):
        """Thread: se a interface parar de responder por 8 s, registra a pilha de cada thread no log (uma vez por travamento)."""
        avisado = False
        while True:
            time.sleep(2)
            parado = time.time() - self.vivo
            if parado > 8 and not avisado:
                avisado = True
                nomes = {t.ident: t.name for t in threading.enumerate()}
                pilhas = "".join(f"\n--- {nomes.get(i, i)}\n" + "".join(traceback.format_stack(fr))
                                 for i, fr in sys._current_frames().items())
                self.write_log(f"[travou] a interface não responde há {parado:.0f}s (estado {self.state}).{pilhas}")
            elif parado < 2:
                avisado = False

    def tick(self):
        self.vivo = time.time()
        if self.recording and self.mic.fim_fala.is_set():  # 2 s sem fala desde a última palavra
            self.write_log(f"[fim da fala] {self.mic.detector_final.motivo}")
            self.stop_listening()
        if self.recording:
            self.cont_lbl.config(text=self.contagem())
        if self.escuta and self.falante.falando:
            self.checar_para()
        if self.escuta and self.state == "pronto" and time.time() > getattr(self, "_aviso_ate", 0):
            self.status_escuta()
        if self.state != "pronto" or self.escuta:
            self.draw()
        elif not self.roteiro and int((time.time() - self.t0) * 15) != getattr(self, "_idle_frame", -1):
            self._idle_frame = int((time.time() - self.t0) * 15)
            self.draw()
        self.painel()
        self.root.after(33, self.tick)

    def draw(self, force=False):
        cv = self.cv
        w, h = cv.winfo_width(), cv.winfo_height()
        if w < 10:
            return
        t = time.time() - self.t0
        cv.delete("all")
        wave_h = max(self.px(42), h * 0.18)
        core_h = h - wave_h - self.px(26)
        cx, cy = w / 2, core_h / 2 + self.px(6)
        R = max(18, min(w * 0.3, core_h * 0.42))
        s = self.state

        # marcações externas do HUD (retícula angular)
        rot = (t * 8) if s == "pensando" else (t * 2 if s != "pronto" else 0)
        for deg in range(0, 360, 15):
            a = math.radians(deg + rot)
            r0 = R * 1.07
            r1 = R * (1.14 if deg % 45 == 0 else 1.10)
            col = CYAN_D if (s != "pronto" or deg % 45 == 0) else LINE
            cv.create_line(cx + r0 * math.cos(a), cy + r0 * math.sin(a),
                           cx + r1 * math.cos(a), cy + r1 * math.sin(a), fill=col, width=1.5 if deg % 45 == 0 else 1)

        # anéis concêntricos: respiração suave em repouso, girando quando pensa
        for i, f in enumerate((1.0, 0.8, 0.62)):
            r = R * f
            cv.create_oval(cx - r, cy - r, cx + r, cy + r, outline=LINE_HI if s != "pronto" else LINE, width=1)
            if s == "pensando":
                ang = (t * (28 + 12 * i) * (-1 if i % 2 else 1)) % 360
                for k in range(3):
                    cv.create_arc(cx - r, cy - r, cx + r, cy + r, start=ang + k * 120, extent=42, style="arc",
                                  outline=CYAN, width=2)
            elif s in ("ouvindo", "transcrevendo"):
                ang = (t * 16 * (-1 if i % 2 else 1)) % 360
                cv.create_arc(cx - r, cy - r, cx + r, cy + r, start=ang, extent=110, style="arc", outline=CYAN, width=1.5)
                cv.create_arc(cx - r, cy - r, cx + r, cy + r, start=ang + 180, extent=110, style="arc", outline=CYAN_D, width=1.5)
            elif i == 0 and s == "pronto":
                ang = (t * 6) % 360
                cv.create_arc(cx - r, cy - r, cx + r, cy + r, start=ang, extent=40, style="arc", outline=CYAN_D, width=1.5)
                cv.create_arc(cx - r, cy - r, cx + r, cy + r, start=ang + 180, extent=40, style="arc", outline=CYAN_D, width=1.5)

        # núcleo
        rc = R * 0.42
        if s == "falando":  # ilumina enquanto a fala está realmente tocando
            pulso = 0.5 + 0.5 * math.sin(t * 5)
            for j, cor in enumerate(("#0b3a4d", "#13627d", "#2aa7cc", "#7fe6ff", "#d9f8ff")):
                rr = rc * (1.28 - j * 0.22) * (0.96 + 0.06 * pulso)
                cv.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, fill=cor, outline="")
        elif s == "ouvindo":
            lv = nivel_visual(self.mic.niveis[-1]) if self.mic.niveis else 0
            rr = rc * (0.92 + 0.35 * lv)
            cv.create_oval(cx - rr * 1.15, cy - rr * 1.15, cx + rr * 1.15, cy + rr * 1.15, outline=CYAN_D, width=1)
            cv.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, fill=PANEL_ALT, outline=CYAN, width=2)
        else:
            resp = 1.0 + 0.03 * math.sin(t * 2.2)
            rr = rc * resp
            cv.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, fill=PANEL_ALT,
                           outline=CYAN if s != "pronto" else CYAN_D, width=1.5)
        cv.create_text(cx, cy, text=ESTADOS[s].upper(), fill=BG if s == "falando" else (CYAN if s != "pronto" else DIM),
                       font=("Segoe UI Semibold", max(8, int(R / 9))))
        # onda real do microfone
        wy = core_h + self.px(10) + wave_h / 2
        x0, x1 = w * 0.08, w * 0.92
        if s == "ouvindo" or self.escuta:
            desenhar_onda(cv, self.mic.niveis, x0, x1, wy, wave_h / 2, CYAN if s == "ouvindo" else CYAN_D)
            dica = (self.contagem() or "envio 2 s depois da sua última palavra") if self.recording else \
                (self.contagem() or ("pode falar sem dizer “Jarvis”" if time.time() < self.janela_ate else "diga “Jarvis, …”"))
            cv.create_text(w / 2, h - self.px(8), text="Microfone: " + self.mic.nome + "  ·  " + dica, fill=DIM, font=("Segoe UI", 9))
        else:
            cv.create_line(x0, wy, x1, wy, fill=LINE)
            if self.escuta:
                cv.create_text(w / 2, h - self.px(8), text="Escuta ativa · diga “Jarvis, …”", fill=DIM, font=("Segoe UI", 9))

    # ---------- chamadas vindas das threads de trabalho ----------
    def _post(self, *item):
        self.q.put((self.run_id,) + item)

    def progress(self, t): self.acao_atual = t; self._post("prog", t)
    def log(self, t): self._post("log", t)
    def opened(self, p): self._post("log", "[aberto] " + p)
    def action(self, label, path): self._post("action", label, path)
    def choices(self, paths): self._post("choices", paths)

    def ask(self, question):
        ev, box = threading.Event(), {}
        self._post("ask", question, ev, box)
        ev.wait()
        return box.get("ok", False)

    def need_model(self):
        """Roda na thread de trabalho. Liga o Ollama se precisar; devolve '' ou o problema."""
        with self.ollama_lock:
            err = core.ollama_ok(self.cfg)
            if err and "desligado" in err:
                self.progress("Ligando o Ollama…")
                exe = shutil.which("ollama") or os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
                try:
                    subprocess.Popen([exe, "serve"], creationflags=subprocess.CREATE_NO_WINDOW)
                except OSError:
                    return "O Ollama não está instalado. Instale em ollama.com e rode: ollama pull " + self.cfg["modelo_local"]
                fim = time.time() + 15  # no máximo 15 s esperando o Ollama subir
                while time.time() < fim:
                    time.sleep(0.5)
                    err = core.ollama_ok(self.cfg)
                    if not err:
                        break
                if err and "desligado" in err:
                    err = "Não consegui ligar o Ollama. Abra o aplicativo Ollama pelo menu Iniciar e tente de novo."
            return err

    # ---------- fila (só a thread principal mexe no Tk) ----------
    def pump(self):
        try:
            while True:
                rid, kind, *a = self.q.get_nowait()
                if rid is not None and rid != self.run_id and kind != "ask":
                    continue  # sobra de uma tarefa interrompida
                if kind == "prog": self.say(a[0], "prog")
                elif kind == "log": self.write_log(a[0])
                elif kind == "action": self.actions[a[0]] = a[1]
                elif kind == "choices": self.pending_choices = a[0]
                elif kind == "ask":
                    if rid != self.run_id:
                        a[2]["ok"] = False; a[1].set()
                    else:
                        self.show_ask(*a)
                elif kind == "done": self.finish(*a)
                elif kind == "fala": self.on_fala(*a)
                elif kind == "voz": self.from_voice(*a)
                elif kind == "estado": self.set_state(*a)
                elif kind == "call": a[0]()
        except queue.Empty:
            pass
        self.root.after(30, self.pump)

    def say(self, text, tag="bot"):
        self.chat.configure(state="normal")
        if tag == "user":
            self.chat.insert("end", "Você\n", "user_lbl")
            self.chat.insert("end", text + "\n", "user")
        elif tag == "bot":
            self.chat.insert("end", "J.A.R.V.I.S.\n", "bot_lbl")
            self.chat.insert("end", text + "\n", "bot")
        else:
            self.chat.insert("end", text + "\n", tag)
        self.chat.configure(state="disabled"); self.chat.see("end")
        self.transcript.append(f"[{tag}] {text}")
        self.write_log(f"[{tag}] {text}")

    def add_buttons(self, items):
        self.chat.configure(state="normal")
        f = tk.Frame(self.chat, bg=PANEL)
        for label, cmd in items:
            self._btn(f, label, cmd, fg=CYAN).pack(side="left", padx=(0, 6), pady=2)
        self.chat.window_create("end", window=f); self.chat.insert("end", "\n")
        self.chat.configure(state="disabled"); self.chat.see("end")
        self.transcript.append("[botões] " + " | ".join(l for l, _ in items))
        return f

    def write_log(self, t):
        core.APP_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%H:%M:%S ") + t + "\n")

    def show_ask(self, question, ev, box):
        self.say("❓ " + question, "warn")
        holder = {}
        def answer(ok):
            if ev.is_set():
                return
            box["ok"] = ok; ev.set(); holder["f"].destroy()
            self.say("Sim." if ok else "Não.", "user")
        self.asks.append((ev, box))
        holder["f"] = self.add_buttons([("Sim", lambda: answer(True)), ("Não", lambda: answer(False))])
        if self.via_voz:  # pergunta em voz alta e escuta a resposta (sim/não)
            self.voz_ask = answer
            self.speak_pending = True
            self.falante.falar(question + " Sim ou não?")
            if self.roteiro and self.roteiro.get("resposta_voz"):
                self._wav_resposta = self.roteiro.pop("resposta_voz")
        elif self.roteiro:
            self.root.after(800, lambda: answer(self.roteiro.get("confirmar", True)))

    def resposta_voz(self, t):
        """Interpreta 'sim'/'não' falados para a pergunta pendente. Devolve True se usou a fala."""
        ans = self.voz_ask
        if not ans:
            return False
        t = WAKE.sub("", t).strip()
        if SIM.match(t) or NAO.match(t):
            self.voz_ask = None
            ans(bool(SIM.match(t)))
        else:
            self.say(f"Ouvi “{t}”. Responda sim ou não.", "prog")
            self.speak_pending = True
            self.falante.falar("Sim ou não?")
        return True

    # ---------- envio ----------
    def send(self, text=None, via_voz=False):
        if text is None and self._has_placeholder:
            return
        text = (text if text is not None else self.entry.get()).strip()
        if not text:
            return
        if not self._has_placeholder and text == self.entry.get().strip():
            self.entry.delete(0, "end")
        if self.busy:  # nunca descarta: guarda e pergunta o que fazer
            self.pending_text, self.pending_voz = text, via_voz
            self.pend_lbl.config(text=f"Ainda estou na tarefa anterior. Sua frase: “{text}”")
            self.pend.pack(side="bottom", fill="x", before=self.main, pady=(0, 2))
            self.write_log(f"[guardada] {text}")
            return
        self.via_voz = via_voz
        self.t_envio = time.time()
        self._tempos = {}  # pedido por voz: segmento/stop_listening põem os tempos da escuta logo depois
        self.say(text, "user")
        self.you.config(text="Você: " + text)
        self.him.config(text="")
        self.last_text = text
        self.start(lambda: self.agent.run(text))

    def pend_drop(self):
        self.pend.pack_forget(); self.queued = None

    def pend_now(self):
        self.pend.pack_forget(); self.queued = None
        self.interrupt()
        self.send(self.pending_text, self.pending_voz)

    def pend_later(self):
        self.pend.pack_forget()
        self.queued = (self.pending_text, self.pending_voz)
        self.say(f"Guardado para depois: “{self.pending_text}”", "prog")

    def start(self, fn):
        self.busy, self.actions, self.pending_choices = True, {}, None
        self.run_id += 1
        rid = self.run_id
        self.set_state("pensando")
        def longa():
            if self.busy and self.run_id == rid and self.via_voz and not self.falante.falando and not self.voz_ask:
                self.write_log("[tarefa longa] avisando por voz")
                self.falante.falar("Isso vai levar um pouco. Aviso quando terminar.")
        self.root.after(6000, longa)
        def work():
            try:
                msg = fn()
                self.q.put((rid, "done", msg, None))
            except core.Stopped:
                pass
            except core.ModelDown as e:
                self.q.put((rid, "done", str(e), "model"))
            except core.RemoteDown as e:
                self.q.put((rid, "done", f"Não consegui usar o FreeLLMAPI: {e}. O que já foi feito está guardado.", "remote"))
            except Exception as e:
                self.write_log(traceback.format_exc())
                self.q.put((rid, "done", f"Algo deu errado: {e}", "erro"))
        threading.Thread(target=work, daemon=True).start()

    def finish(self, msg, kind):
        self.write_log(f"[etapa] resposta do agente em {time.time() - getattr(self, 't_envio', time.time()):.1f}s"
                       + (f" (falha: {kind})" if kind else ""))
        self.busy = False
        self.acao_atual = ""
        self.voz_ask = None
        tp = getattr(self, "_tempos", None)
        if tp is not None:
            tp["decisão"] = time.time() - getattr(self, "t_envio", time.time())
            tp["_resposta"] = time.time()
        if not kind:
            msg = core.por_extenso(core.sem_fecho(msg))  # o modelo erra menos com algarismos; tela e voz recebem por extenso
        self.say(msg, "warn" if kind else "bot")
        self.him.config(text=msg, fg=AMBER if kind else FG)
        if kind == "remote":
            self.add_buttons([("Tentar de novo", lambda: self.start(lambda: self.agent.resume("remoto"))),
                              ("Fazer no modelo local", lambda: self.start(lambda: self.agent.resume("local")))])
        elif kind == "model":
            t = self.last_text
            self.add_buttons([("Tentar de novo", lambda: self.send(t)), ("Abrir Configurações", self.open_settings)])
        if self.pending_choices:
            self.add_buttons([(Path(p).parent.name + "\\" + Path(p).name,
                               lambda p=p: self.send(f"Quero este: {p}")) for p in self.pending_choices])
        elif self.actions:
            self.add_buttons([(l, lambda p=p: os.startfile(p)) for l, p in list(self.actions.items())[-3:]])
        if self.via_voz or self.cfg.get("falar_sempre"):  # erros também são ditos: você pode estar em outro programa
            self.speak_pending = True
            self.falante.falar(msg)  # o estado vira "Falando" quando a reprodução começa de fato
        else:
            self.set_state("pronto")
        self.after_idle_work()

    def after_idle_work(self):
        if self.queued and not self.busy:
            t, v = self.queued; self.queued = None
            self.root.after(300, lambda: self.send(t, v))
        if self.roteiro:
            self.root.after(400, self.next_script)

    def abrir_conversa(self, instante=None):
        """Renova a sessão a partir da fala aceita ou do botão de microfone."""
        if self.escuta:
            self.janela_ate = max(self.janela_ate, (instante if instante is not None else time.time()) + self.cfg.get("conversa_s", 180))

    def para_mim(self, t, nivel):
        """Thread. Fala sem 'Jarvis' com a conversa aberta: é com o JARVIS? Devolve (sim?, motivo)."""
        if self.nivel_voce and nivel < 0.4 * self.nivel_voce:  # vale também no WhatsApp: voz da sala não confirma envio
            return False, f"voz mais baixa/longe que a sua ({nivel:.3f} < {0.4 * self.nivel_voce:.3f})"
        if self.agent.aguardando_mensagem():
            return True, "resposta ao pedido de texto do WhatsApp"
        frase = core.norm(t).strip(" .,!?")
        if re.match(r"^(?:abre|abra|feche|diminua|abaixa|aumenta|pause|pesquise|calcule|repita|quanto e|que horas sao|e depois|mais um pouco|pode descansar|volta pra janela anterior"
                    r"|e o (?:primeiro|segundo|terceiro|outro|proximo|ultimo)|e a (?:primeira|segunda|terceira|outra|proxima|ultima)"
                    r"|mais (?:baixo|alto)|manda (?:pra|para) (?:ela|ele))\b", frase):
            return True, "comando ou pergunta direta"
        hist = "\n".join(l.replace("[user]", "Você:").replace("[bot]", "JARVIS:")
                         for l in self.transcript if l.startswith(("[user]", "[bot]")))
        msgs = [{"role": "system", "content":
                 "O microfone de um assistente de voz (JARVIS) captou uma fala sem o nome dele. Decida se ela foi dirigida "
                 "ao JARVIS — um pedido, comando, pergunta ou continuação/resposta do que vinham conversando — ou se é a "
                 "pessoa falando com outra gente na sala, comentando sozinha ou conversa de fundo. Responda só SIM ou NAO."},
                {"role": "user", "content": f"""Conversa recente com o JARVIS:
{hist[-1500:] or '(nenhuma)'}

Fala nova: “{t}”"""}]
        try:
            r = core.local_chat(self.cfg, msgs, timeout=8).get("content", "")
        except Exception as e:  # sem o modelo, decide só pelo nível da voz (já passou)
            return False, f"fala ambígua sem classificação ({e})"
        sim = bool(re.fullmatch(r"sim[.!]?", r.strip(), re.I))
        return sim, ("parece pedido para mim" if sim else "parece conversa com outra pessoa")

    def on_fala(self, tipo, det):
        if tipo in ("S", "E") and self.escuta:
            self.mic.descartar()  # o que o microfone pegou durante a fala é eco do próprio JARVIS
        if tipo in ("S", "E"):
            self.write_log(f"[voz do JARVIS] {'começou' if tipo == 'S' else 'terminou'}")
        if tipo == "S":
            tp = getattr(self, "_tempos", None)
            if tp and "_resposta" in tp:  # uma linha por pedido: onde está a demora
                tp["início do áudio"] = time.time() - tp.pop("_resposta")
                self.write_log("[tempos] " + " | ".join(f"{k} {v:.1f}s" for k, v in tp.items())
                               + f" | total {sum(tp.values()):.1f}s")
                self._tempos = None
            self.tts = [time.time(), 0.0]
            self.speak_pending = False
            self.set_state("falando")
            if self.roteiro and self.roteiro.get("foto_falando"):
                self.root.after(700, lambda: self.foto(self.roteiro.pop("foto_falando")))
        elif tipo == "E":
            self.tts[1] = time.time()
            if self.state == "falando":
                self.set_state("pensando" if self.busy else "pronto")
            if self.voz_ask:  # pergunta feita em voz: escuta a resposta
                wav = getattr(self, "_wav_resposta", None)
                self._wav_resposta = None
                if self.escuta:
                    if wav:
                        self.mic.injetar(wav)
                elif not self.recording:
                    self.toggle_mic(wav=wav)
                return
            if self.roteiro:
                self.root.after(300, self.next_script)
        elif tipo == "X":
            self.speak_pending = False
            if self.state in ("falando", "pensando") and not self.busy:
                self.set_state("pronto")
            self.say(f"A voz do Windows falhou: {det}. A resposta continua aqui no texto.", "warn")
            msg = self.him.cget("text")
            self.add_buttons([("Tentar falar de novo", lambda: self.falante.falar(msg))])

    def cancelar_gravacao(self):
        """Joga fora o que foi gravado (não envia nada)."""
        if self.recording:
            self.recording = False
            self.mic.parar()
            self.set_state("pensando" if self.busy else "pronto")
            self.say("Gravação descartada.", "prog")
            self.write_log("[cancelado] gravação descartada, nada enviado")
            self.retomar_escuta()

    def interrupt(self):
        self.falante.parar()
        self.speak_pending = False
        if self.recording:
            self.cancelar_gravacao()
        if self.busy:
            self.agent.cancel()
            self.run_id += 1  # o que a tarefa antiga ainda mandar será ignorado
            for ev, box in self.asks:
                box.setdefault("ok", False); ev.set()
            self.asks = []
            self.busy = False
            self.say("Interrompido. O que já estava pronto continua salvo.", "warn")
        if self.state != "ouvindo":
            self.set_state("pronto")

    # ---------- microfone ----------
    def toggle_mic(self, wav=None):
        if self.recording:
            return self.stop_listening()
        err = self.mic.disponivel()
        if err:
            return self.say(err, "warn")
        if not self.voz_ask:
            self.falante.parar()  # falar por cima interrompe a resposta
        if self.escuta:  # o microfone já está aberto: só abre a conversa (não precisa dizer "Jarvis")
            if wav:
                self.mic.injetar(wav)
            self.abrir_conversa()
            self.say("Pode falar.", "prog")
            return
        try:
            self.mic.iniciar(self.cfg.get("microfone") or None, wav=wav, auto=self.cfg.get("parar_sozinho", True))
        except Exception as e:
            self.say(f"Não consegui abrir o microfone “{self.cfg.get('microfone') or 'padrão do Windows'}”: {e}", "warn")
            return self.add_buttons([("Abrir Configurações", self.open_settings)])
        self.recording = True
        self.write_log(f"[microfone] {self.mic.nome}")
        self.set_state("ouvindo")

    def stop_listening(self):
        self.recording = False
        self.mic.parar()
        niveis = list(self.mic.niveis)
        if niveis:
            self.write_log(f"[onda] {len(niveis)} blocos, pico {max(niveis):.3f}, média {sum(niveis) / len(niveis):.3f}")
        self.cont_lbl.config(text="")
        self.set_state("transcrevendo", "Carregando reconhecimento de voz…" if self.mic.model is None else "")
        def work():
            t0 = time.time()
            try:
                t, motivo = self.mic.transcrever()
                if not t and self.agent.aguardando_mensagem():  # ditado curto ("A-B")
                    t, motivo = self.mic.transcrever(filtro=False)
            except Exception as e:
                self.write_log(traceback.format_exc())
                t, motivo = "", f"o reconhecimento de voz falhou ({e})"
            self.write_log(f"[etapa] transcrição em {time.time() - t0:.1f}s: “{t}” {motivo}")
            d = getattr(self.mic, "detector_final", None)
            self._tempos_manual = self.novos_tempos(d.motivo if d else "", time.time() - t0)
            self.q.put((None, "voz", t, motivo))
        threading.Thread(target=work, daemon=True).start()

    def from_voice(self, t, motivo):
        if self.state == "transcrevendo":
            self.set_state("pensando" if self.busy else "pronto")
        self.retomar_escuta()
        if t and self.resposta_voz(t):
            return
        if not t:
            self.write_log(f"[sem envio] {motivo}")
            nome = self.mic.nome or "padrão do Windows"
            self.say(f"Não ouvi nada: {motivo} (microfone: {nome}).", "warn")
            self.add_buttons([("Tentar de novo", self.toggle_mic), ("Abrir Configurações", self.open_settings)])
            if self.roteiro:
                self.root.after(400, self.next_script)
            return
        self.write_log(f"[envio] {t} ({motivo or 'manual'})")
        if self.cfg.get("teste_sem_executar"):  # teste de contagem de envios: não executa o pedido
            self.say(t, "user")
            return self.root.after(300, self.next_script) if self.roteiro else None
        self.send(t, via_voz=True)
        self._tempos = getattr(self, "_tempos_manual", None) or {}

    @staticmethod
    def novos_tempos(motivo, transcricao):
        """Tempos da escuta de um pedido: o fim da fala é a pausa medida pelo detector (≈ o silêncio configurado)."""
        m = re.search(r"([\d.]+)s sem fala", motivo or "")
        return ({"fim da fala": float(m[1])} if m else {}) | {"transcrição": transcricao}

    def retomar_escuta(self):
        """Depois de uma gravação manual, volta a esperar 'Jarvis' se o modo estiver ligado."""
        if self.cfg.get("atender_jarvis") and not self.escuta and not self.recording:
            self.ligar_escuta(True)

    # ---------- modo "Atender por Jarvis" ----------
    def ligar_escuta(self, on):
        if on == self.escuta:
            return
        if on:
            err = self.mic.disponivel()
            if err:
                return self.say(err, "warn")
            if self.recording:
                self.cancelar_gravacao()
            dev = "@teste" if self.roteiro and self.roteiro.get("mic_teste") else (self.cfg.get("microfone") or None)
            self.mic.tem_nome = lambda t: chamado(t)[0]
            self.mic.on_gatilho = lambda t, piso: self.q.put((None, "call", lambda: (
                self.write_log(f"[etapa] ouvi o nome no meio de outras vozes: “{t}” (passo a ignorar vozes abaixo de {piso or 0:.3f})"),
                self.aviso("Ouvi “Jarvis” — pode falar; envio 2 s depois da sua última palavra.", 4))))
            try:
                self.mic.iniciar(dev, continuo=True, on_fala=self.segmento)
            except Exception as e:
                return self.say(f"Não consegui abrir o microfone para ficar escutando: {e}", "warn")
            self.escuta = True
            self.write_log(f"[escuta] ligada ({self.mic.nome})")
            self.say("Escutando. Diga “Jarvis” e o pedido.", "prog")
        else:
            self.escuta = False
            self.janela_ate = 0
            self.nivel_voce = None
            self.mic.parar()
            self.write_log("[escuta] desligada")
            self.say("Escuta desligada.", "prog")
        self.atualiza_bandeja()
        self.draw(force=True)

    def segmento(self, audio, motivo, inicio):
        """Thread: uma fala completa (espera_s de silêncio depois da última palavra) no modo contínuo."""
        inicio = inicio or time.time()
        feito = [False]
        try:
            inicio_tts, fim_tts = self.tts
            eco = inicio_tts <= inicio <= (fim_tts or time.time()) if inicio_tts else False
            t0 = time.time()
            fim_fala = max(inicio, t0 - self.mic.espera_s)
            esperando = self.agent.aguardando_mensagem()  # o WhatsApp pediu texto/confirmação: resposta curta vale sem "Jarvis"
            janela = inicio < self.janela_ate or esperando
            self._transcrevendo = janela or self.mic.gatilho  # o HUD só mostra fala que pode ser com ele (TV não)
            try:
                t, why = self.mic.transcrever(audio)
            finally:
                self._transcrevendo = False
            if not t and esperando and not eco:  # ditado curto ("A-B") que o VAD do Whisper descartaria
                t, why = self.mic.transcrever(audio, filtro=False)
                why = why or "(segunda tentativa sem o filtro de voz)"
            self.write_log(f"[etapa] fala de {len(audio) / 16000:.1f}s ({motivo}), transcrita em {time.time() - t0:.1f}s: “{t}” {why}")
            tempos = self.novos_tempos(motivo, time.time() - t0)
            m, resto, antes = chamado(t)
            nivel = voz.nivel_fala(audio)
            pra_mim, porque = (False, "")
            if t and not m and janela and not eco and not self.voz_ask:
                t1 = time.time()
                pra_mim, porque = self.para_mim(t, nivel)
                tempos["filtro sem Jarvis"] = time.time() - t1
                self.write_log(f"[etapa] sem “Jarvis”, conversa aberta: {'aceito' if pra_mim else 'ignoro'} — {porque} ({time.time() - t1:.1f}s)")
            if m and not resto and SAUDACAO.match(antes):  # "Oi, Jarvis": é uma saudação, o agente responde
                resto = t.strip()
            def ui():
                if eco and not PARA.match(resto):
                    return self.write_log(f"[eco ignorado] {t}")
                if not t:
                    return self.write_log(f"[sem envio] {why}")
                if not self.escuta or (not m and not esperando and janela and inicio >= self.janela_ate):
                    return
                if self.voz_ask and (m or janela):
                    if SIM.match(resto) or NAO.match(resto):
                        self.abrir_conversa(fim_fala)
                    return self.resposta_voz(resto)
                if not m and not janela:
                    self.write_log(f"[ignorado, sem “Jarvis”] {t}")
                    return self.aviso(f"Ouvi “{t[:50]}”, mas sem “Jarvis” — ignorei. Comece com “Jarvis, …”.")
                if not m and not pra_mim:
                    self.write_log(f"[ignorado, conversa aberta] {t} — {porque}")
                    return self.aviso(f"Ouvi “{t[:40]}” — {porque}; ignorei. Se era comigo, diga “Jarvis, …”.")
                self.nivel_voce = nivel if not self.nivel_voce else 0.7 * self.nivel_voce + 0.3 * nivel
                self.abrir_conversa(fim_fala)
                if PARA.match(resto):
                    self.write_log(f"[envio] {t} (parar)")
                    return self.interrupt()
                if DESCANSA.search(resto):
                    self.write_log(f"[envio] {t} (descansar)")
                    self.janela_ate = 0
                    self.say(t, "user")
                    self.via_voz = True
                    self.falante.falar("Certo. É só chamar.")
                    return
                if not resto:  # só o nome: responde e abre a conversa
                    self.write_log(f"[chamado] {t}")
                    self.falante.falar("Pois não?")
                    return
                self.write_log(f"[envio] {resto} ({motivo})")
                if self.cfg.get("teste_sem_executar"):
                    return self.say(resto, "user")
                self.send(resto, via_voz=True)
                self._tempos = tempos  # depois do send: ele zera os tempos de pedidos digitados
            def ui_e_conta():
                try:
                    ui()
                finally:
                    self.segs += 1  # só depois de a interface reagir (o roteiro de teste espera por isso)
            feito[0] = True
            self.q.put((None, "call", ui_e_conta))
        except Exception as e:
            self.write_log("[erro na escuta] " + traceback.format_exc())
            self.q.put((None, "call", lambda: self.say(f"O reconhecimento de voz falhou: {e}. Tente de novo ou use o teclado.", "warn")))
        finally:
            if not feito[0]:
                self.segs += 1

    def status_escuta(self):
        """Modo 'Jarvis': diz na barra de cima o que está acontecendo (antes ficava em 'Pronto' sem sinal nenhum)."""
        d = self.mic.detector
        dur = (d.t - d.inicio) if d and d.falou and d.inicio is not None else 0
        if self.contagem():
            txt, cor = self.contagem(), CYAN
        elif self.mic.gatilho:
            txt, cor = "Ouvi “Jarvis” — ouvindo o pedido…", CYAN
        elif dur > 15:
            txt, cor = "Muita voz ao fundo: comece com “Jarvis” perto do microfone, ou use o botão Microfone", AMBER
        elif self.mic.falando_agora() or dur:
            txt, cor = ("Ouvindo…" if time.time() < self.janela_ate else "Ouvindo voz… (só respondo se começar com “Jarvis”)"), CYAN
        elif time.time() < self.janela_ate:
            r = int(self.janela_ate - time.time())
            txt, cor = f"Conversa aberta — fale sem “Jarvis” ({r // 60}:{r % 60:02d})", CYAN
        else:
            txt, cor = "Escutando — diga “Jarvis, …”", DIM
        if self.state_lbl.cget("text") != "● " + txt:
            self.state_lbl.config(text="● " + txt, fg=cor)

    def aviso(self, msg, s=6):
        """Mostra um motivo na barra de estado por alguns segundos (sem encher o chat)."""
        self.state_lbl.config(text="● " + msg, fg=AMBER)
        self._aviso_ate = time.time() + s
        self.root.after(int(s * 1000), lambda: self.set_state(self.state))

    def checar_para(self):
        """Enquanto o JARVIS fala: 'Jarvis, para' curto interrompe (checa o trecho assim que você pausa)."""
        d = self.mic.detector
        if not d or not d.falou or d.ativo or self._barge == "rodando":
            return
        chave = (id(d), round(d.ultima_voz or 0, 1))
        if self._barge == chave or (d.ultima_voz or 0) - (d.inicio or 0) > 2.5:
            return  # já checado, ou longo demais para ser só "para"
        self._barge = "rodando"
        audio = self.mic.audio_segmento(3)
        def work():
            try:
                t, _ = self.mic.transcrever(audio)
            except Exception:
                t = ""
            resto = WAKE.sub("", t).strip(" ,.!?")
            def ui():
                self._barge = chave
                if t and WAKE.match(t) and PARA.match(resto):
                    self.write_log(f"[parar por voz] {t}")
                    self.interrupt()
                    self.mic.descartar()
                elif t:
                    self.write_log(f"[durante a fala, ignorado] {t}")
            self.q.put((None, "call", ui))
        threading.Thread(target=work, daemon=True).start()

    # ---------- atalho global ----------
    def atalho_registrar(self):
        txt = (self.cfg.get("atalho") or "ctrl+alt+j").lower().replace(" ", "")
        partes = txt.split("+")
        try:
            mods = sum(MODS[p] for p in partes[:-1])
            k = partes[-1]
            vk = ord(k.upper()) if len(k) == 1 else {f"f{i}": 0x6F + i for i in range(1, 13)}.get(k) or {"espaco": 0x20, "space": 0x20}[k]
        except KeyError:
            return self.say(f"Atalho inválido: “{txt}”. Use algo como ctrl+alt+j.", "warn")
        u32 = ctypes.windll.user32
        if getattr(self, "_hk_tid", None):  # troca de atalho: encerra a thread anterior
            u32.PostThreadMessageW(self._hk_tid, 0x0012, 0, 0)
        def loop():
            self._hk_tid = ctypes.windll.kernel32.GetCurrentThreadId()
            if not u32.RegisterHotKey(None, 1, mods | 0x4000, vk):
                self.q.put((None, "call", lambda: self.say(f"O atalho {txt} já está em uso por outro programa. Escolha outro nas Configurações.", "warn")))
                return
            self.write_log(f"[atalho] {txt} registrado")
            msg = ctypes.wintypes.MSG()
            while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:
                    self.q.put((None, "call", self.atalho))
            u32.UnregisterHotKey(None, 1)
        threading.Thread(target=loop, daemon=True).start()

    def atalho(self):
        """Atalho global: interrompe se estiver falando/trabalhando; senão começa (ou envia) a escuta."""
        self.write_log("[atalho] pressionado")
        if self.falante.falando or self.speak_pending or (self.busy and not self.voz_ask):
            return self.interrupt()
        self.toggle_mic()

    # ---------- bandeja ----------
    def bandeja(self):
        try:
            import pystray
            from PIL import Image, ImageDraw
        except ImportError:
            return self.write_log("[bandeja] pystray não instalado")
        def img(on):
            im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            cor = (63, 215, 255, 255) if on else (111, 131, 150, 255)
            d.ellipse((6, 6, 58, 58), outline=cor, width=6)
            d.ellipse((22, 22, 42, 42), fill=cor)
            return im
        self._img = {True: img(True), False: img(False)}
        alterna = lambda *_: self.q.put((None, "call", lambda: self.ligar_escuta(not self.escuta)))
        mostrar = lambda *_: self.q.put((None, "call", lambda: (self.root.deiconify(), self.root.lift())))
        sair = lambda *_: self.q.put((None, "call", self.sair))
        menu = pystray.Menu(pystray.MenuItem("Atender por “Jarvis”", alterna, checked=lambda _: self.escuta, default=True),
                            pystray.MenuItem("Mostrar JARVIS", mostrar), pystray.MenuItem("Sair", sair))
        self.tray = pystray.Icon("jarvis", self._img[False], "JARVIS", menu)
        self.tray.run_detached()
        self.atualiza_bandeja()

    def atualiza_bandeja(self):
        t = getattr(self, "tray", None)
        if t:
            t.icon = self._img[self.escuta or self.recording]
            t.title = "JARVIS — " + ("escutando (clique para desligar)" if self.escuta else
                                     "gravando" if self.recording else "escuta desligada (clique para ligar)")

    def sair(self):
        if getattr(self, "tray", None):
            self.tray.stop()
        self.mic.parar(); self.falante.parar()
        self.root.destroy()

    # ---------- painel compacto (quando você está em outro programa) ----------
    def criar_painel(self):
        p = self.mini = tk.Toplevel(self.root)
        p.overrideredirect(True); p.attributes("-topmost", True); p.attributes("-alpha", 0.93)
        p.configure(bg=PANEL, highlightthickness=1, highlightbackground=CYAN_D)
        self.mini_cv = tk.Canvas(p, bg=PANEL, highlightthickness=0, width=self.px(300), height=self.px(34))
        self.mini_cv.pack(padx=8, pady=(6, 0))
        self.mini_lbl = tk.Label(p, text="", fg=FG, bg=PANEL, font=("Segoe UI", 9), anchor="w", width=40)
        self.mini_lbl.pack(fill="x", padx=8, pady=(0, 6))
        p.update_idletasks()
        h = ctypes.windll.user32.GetParent(p.winfo_id())
        GWL_EXSTYLE, NOACT, TOOL = -20, 0x08000000, 0x00000080  # nunca rouba o foco; fora da barra de tarefas
        ctypes.windll.user32.SetWindowLongW(h, GWL_EXSTYLE, ctypes.windll.user32.GetWindowLongW(h, GWL_EXSTYLE) | NOACT | TOOL)
        self.mini_hwnd, self.mini_visivel = h, None
        self._mostrar_painel(False)

    def _mostrar_painel(self, on):
        if on == self.mini_visivel:
            return
        self.mini_visivel = on
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        w, h = self.mini.winfo_reqwidth(), self.mini.winfo_reqheight()
        x, y = (sw - w - self.px(16), sh - h - self.px(64)) if on else (-3000, -3000)  # mover não ativa a janela
        self.mini.geometry(f"+{x}+{y}")
        self.write_log("[painel] " + ("mostrado" if on else "escondido"))

    def painel(self):
        if not getattr(self, "mini", None):
            return
        fora = ctypes.windll.user32.GetForegroundWindow() != int(self.root.wm_frame(), 16) or self.root.state() == "iconic"
        c = self.agent.wa.c if self.agent.aguardando_mensagem() else None  # cópia local: outra thread pode zerar
        etapa = c.get("etapa") if c else None
        espera = ("Aguardando sua confirmação" if self.voz_ask or etapa == "confirmar" else
                  "Aguardando o texto da mensagem" if etapa == "texto" else
                  "Aguardando: qual conversa?" if etapa == "escolher" else
                  "Aguardando: pra quem?" if etapa == "contato" else "")
        transcrevendo = self.state == "transcrevendo" or getattr(self, "_transcrevendo", False)
        ativo = self.state != "pronto" or self.recording or espera or transcrevendo or \
            (self.escuta and (time.time() < self.janela_ate or self.mic.falando_agora() or self.contagem()))
        if ativo:  # segura 1,5 s depois de ficar inativo: sem piscar entre uma etapa e outra
            self._painel_ate = time.time() + 1.5
        self._mostrar_painel(bool(fora and time.time() < getattr(self, "_painel_ate", 0)))
        if not self.mini_visivel:
            return
        cv = self.mini_cv
        W, H = cv.winfo_width(), cv.winfo_height()
        desenhar_onda(cv, self.mic.niveis if (self.recording or self.escuta) else [], 2, W - 2, H / 2, H / 2 - 2, CYAN)
        if self.state == "falando":
            txt, cor = "Falando", GREEN
        elif transcrevendo:
            txt, cor = "Transcrevendo…", CYAN
        elif self.state == "pensando":
            txt, cor = ("Executando: " + self.acao_atual) if self.acao_atual else "Pensando…", CYAN
        elif espera:
            txt, cor = espera, AMBER
        else:
            txt, cor = (self.contagem() or ("Ouvindo — pode falar" if time.time() < self.janela_ate else "Ouvindo…")), CYAN
        self.mini_lbl.config(text="● " + txt[:60], fg=cor)

    # ---------- tela de carregamento (splash) ----------
    def _build_splash(self):
        self._splash_t0 = time.time()
        self._splash_prog = 0.0
        self.splash = tk.Frame(self.root, bg=BG)
        self.splash.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.splash_cv = tk.Canvas(self.splash, bg=BG, highlightthickness=0)
        self.splash_cv.pack(fill="both", expand=True)
        self.splash_cv.bind("<Button-1>", lambda e: self._close_splash())
        self.root.bind("<Escape>", self._splash_esc, add="+")
        self._tick_splash()

    def _splash_esc(self, _=None):
        if not self._boot_done:
            self._close_splash()

    def _tick_splash(self):
        if self._boot_done or not getattr(self, "splash", None):
            return
        cv = self.splash_cv
        w, h = cv.winfo_width(), cv.winfo_height()
        t = time.time() - self._splash_t0
        prontos = sum(1 for v in self._boot_steps.values() if v)
        alvo = min(1.0, 0.18 + (prontos / 3) * 0.72 + min(0.10, t * 0.04))
        if prontos == 3 and t >= 1.1:
            alvo = 1.0
        elif t >= 3.2:
            alvo = 1.0
        self._splash_prog += (alvo - self._splash_prog) * 0.18
        if self._splash_prog > 0.985 and (prontos == 3 or t >= 3.2):
            return self._close_splash()
        if w >= 40 and h >= 40:
            cv.delete("all")
            cx, cy = w / 2, h * 0.40
            R = max(46, min(w, h) * 0.13)
            # retícula angular
            for deg in range(0, 360, 15):
                a = math.radians(deg + t * 22)
                r0, r1 = R * 1.18, R * (1.28 if deg % 45 == 0 else 1.22)
                cv.create_line(cx + r0 * math.cos(a), cy + r0 * math.sin(a),
                               cx + r1 * math.cos(a), cy + r1 * math.sin(a),
                               fill=CYAN_D if deg % 45 else CYAN, width=1.5 if deg % 45 == 0 else 1)
            # anéis girando
            for i, f in enumerate((1.05, 0.84, 0.62)):
                r = R * f
                cv.create_oval(cx - r, cy - r, cx + r, cy + r, outline=LINE, width=1)
                ang = (t * (45 + 18 * i) * (-1 if i % 2 else 1)) % 360
                for k in range(3):
                    cv.create_arc(cx - r, cy - r, cx + r, cy + r, start=ang + k * 120, extent=48,
                                  style="arc", outline=CYAN if i != 1 else CYAN_D, width=2)
            pulso = 0.5 + 0.5 * math.sin(t * 4)
            rc = R * (0.34 + 0.03 * pulso)
            cv.create_oval(cx - rc, cy - rc, cx + rc, cy + rc, fill=PANEL_ALT, outline=CYAN, width=2)
            cv.create_text(cx, cy, text="J", fill=CYAN, font=("Segoe UI Semibold", max(14, int(R * 0.34))))

            # título e subtítulo
            cv.create_text(cx, cy + R * 1.65, text="J.A.R.V.I.S.", fill=FG, font=("Segoe UI Semibold", self.px(20)))
            status_txt = (
                "Inicializando sistemas neurais..." if not self._boot_steps["voz"] else
                "Carregando reconhecimento de voz..." if not self._boot_steps["whisper"] else
                "Conectando motor de inteligência..." if not self._boot_steps["modelo"] else
                "Sistemas operacionais. Às ordens."
            )
            if t >= 2.6 and prontos < 3:
                status_txt = "Finalizando carregamento em segundo plano..."
            cv.create_text(cx, cy + R * 2.02, text=status_txt, fill=CYAN, font=("Segoe UI", self.px(10)))

            # barra de progresso
            bw = min(self.px(320), w * 0.62)
            bx0, bx1 = cx - bw / 2, cx + bw / 2
            by = cy + R * 2.35
            bh = self.px(6)
            cv.create_rectangle(bx0, by, bx1, by + bh, fill=PANEL, outline=LINE)
            cv.create_rectangle(bx0 + 1, by + 1, bx0 + max(4, (bw - 2) * self._splash_prog), by + bh - 1,
                                fill=CYAN, outline="")

            # checklist discreta de subsistemas
            items = [
                ("Voz Neural (Piper)", self._boot_steps["voz"]),
                ("Microfone (Whisper)", self._boot_steps["whisper"]),
                ("Modelo de IA", self._boot_steps["modelo"]),
            ]
            iy = by + self.px(24)
            for label, ok in items:
                dot = "●" if ok else "○"
                col = GREEN if ok else DIM
                cv.create_text(cx, iy, text=f"{dot}  {label}", fill=col, font=("Segoe UI", self.px(9)))
                iy += self.px(18)
            cv.create_text(cx, h - self.px(22), text="Clique ou pressione Esc para pular", fill=DIM, font=("Segoe UI", self.px(8)))
        self.root.after(30, self._tick_splash)

    def _close_splash(self):
        if self._boot_done:
            return
        self._boot_done = True
        if getattr(self, "splash", None):
            self.splash.destroy()
            self.splash = None
        self.entry.focus()

    # ---------- inicialização ----------
    def startup(self):
        remote = "FreeLLMAPI configurado" if core.get_key() and self.cfg.get("usar_remoto") else "sem FreeLLMAPI (tudo local)"
        motor = self.cfg["modelo_local"]
        self.say(f"Às ordens. Assistente: {motor}.", "prog")
        self.write_log(f"[config em uso] envio após {self.mic.espera_s:g} s de silêncio; conversa aberta por "
                       f"{self.cfg.get('conversa_s', 180)} s; voz {self.falante.voz_nome}; Whisper {self.cfg.get('whisper_modelo')}")
        def aquecer_voz():
            try:
                self.falante.aquecer()
            finally:
                self._boot_steps["voz"] = True
        threading.Thread(target=aquecer_voz, daemon=True).start()
        def aquecer():  # deixa Ollama, modelo e Whisper prontos em segundo plano, sem travar nada
            try:
                err = self.need_model()
                if err:
                    self.q.put((None, "call", lambda: self.say(err, "warn")))
                else:
                    try:
                        core.http_json(self.cfg["ollama_url"] + "/api/generate", {"model": self.cfg["modelo_local"], "keep_alive": core.MANTER,
                                                                                      "options": {"num_ctx": core.NUM_CTX}}, timeout=120)
                    except Exception:
                        pass
            finally:
                self._boot_steps["modelo"] = True
        def whisper():
            try:
                if not self.mic.disponivel():
                    try:
                        self.mic.carregar()
                    except Exception as e:
                        self.write_log(f"[whisper] {e}")
            finally:
                self._boot_steps["whisper"] = True
        threading.Thread(target=aquecer, daemon=True).start()
        threading.Thread(target=whisper, daemon=True).start()
        self.criar_painel()
        self.atalho_registrar()
        self.bandeja()
        self.root.protocol("WM_DELETE_WINDOW", self.sair)
        if self.cfg.get("atender_jarvis"):
            self.ligar_escuta(True)
        if self.roteiro:
            self.script = list(self.roteiro["mensagens"])
            self.root.after(800, self.next_script)

    # ---------- roteiro de teste (dirige a própria interface) ----------
    def foto(self, path):
        self.root.update()
        from PIL import ImageGrab
        top = [c for c in self.root.winfo_children() if isinstance(c, tk.Toplevel) and c is not getattr(self, "mini", None)]
        w = top[-1] if top else self.root
        ImageGrab.grab(window=int(w.wm_frame(), 16)).save(path)  # a janela, mesmo se coberta

    def _botoes(self, r):
        for w in r.winfo_children():
            if isinstance(w, tk.Button):
                yield w
            yield from self._botoes(w)

    def find_button(self, label, root=None):
        for w in (root or self.root).winfo_children():
            if isinstance(w, tk.Button) and w.cget("text") == label and w.winfo_ismapped():
                return w
            found = self.find_button(label, w)
            if found:
                return found

    def next_script(self):
        if not self.script or getattr(self, "_script_wait", False):
            return
        item = self.script[0]
        livre = item.startswith(("@clicar", "@pausa", "@foto", "@ajuste", "@config", "@falar_ja", "@injetar_ja", "@minimizar", "@restaurar", "@atalho", "@escuta", "@quando_falar", "@tecla_atalho", "@foco"))
        if not livre and (self.busy or self.recording or self.state not in ("pronto",) or self.speak_pending):
            return  # o fim da tarefa/fala chama de novo
        self.script.pop(0)
        nxt = lambda ms=300: self.root.after(ms, self.next_script)
        cmd, _, arg = item.partition(" ")
        if cmd == "@clicar":
            b = self.find_button(arg)
            self.transcript.append(f"[clique] {arg}" + ("" if b else " — NÃO ENCONTRADO"))
            self.write_log(f"[roteiro] clique {arg}" + ("" if b else " — não encontrado; estado da janela: " + self.root.state() +
                           "; botões: " + ", ".join(f"{w.cget('text')}={w.winfo_ismapped()}" for w in self._botoes(self.root))))
            if b:
                b.invoke()
            return nxt()
        if cmd == "@pausa":
            self._script_wait = True
            def fim():
                self._script_wait = False; self.next_script()
            return self.root.after(int(float(arg) * 1000), fim)
        if cmd == "@foto":
            self.foto(arg)
            return nxt()
        if cmd == "@falar_ja":  # fala mesmo com tarefa em andamento
            self.toggle_mic(wav=arg)
            limite = time.time() + len(voz.ler_wav(arg)) / 16000 + 15
            def fim():
                if not self.recording:
                    self.root.after(300, self.next_script)
                elif time.time() > limite:
                    self.write_log("[roteiro] fim da fala NÃO detectado"); self.stop_listening(); self.root.after(300, self.next_script)
                else:
                    self.root.after(50, fim)
            return self.root.after(200, fim)
        if cmd == "@ouvir":  # microfone real por N segundos
            self.toggle_mic()
            return self.root.after(int(float(arg) * 1000), lambda: self.recording and self.stop_listening())
        if cmd == "@ajuste":
            k, v = arg.split("=", 1)
            wdg = self.sw[k]
            if isinstance(wdg, tk.BooleanVar):
                wdg.set(v == "1")
            elif isinstance(wdg, ttk.Combobox):
                wdg.set(v)
            else:
                wdg.delete(0, "end"); wdg.insert(0, v)
            return nxt()
        if cmd == "@config":
            k, v = arg.split("=", 1)
            self.cfg[k] = json.loads(v)
            return nxt()
        if cmd == "@quando_falar":  # espera a voz do JARVIS começar (para testar interrupção)
            limite = time.time() + 120
            def esperar_fala():
                if self.falante.falando or time.time() > limite:
                    self.root.after(int(float(arg or 0) * 1000), self.next_script)
                else:
                    self.root.after(50, esperar_fala)
            self._script_wait = True
            def soltar():
                self._script_wait = False
                esperar_fala()
            return self.root.after(10, soltar)
        if cmd == "@tecla_atalho":  # aperta o atalho global de verdade (vai pelo Windows até o RegisterHotKey)
            import pc
            pc.teclas(pc.CTRL, 0x12, ord("J"))
            return nxt()
        if cmd == "@foco":
            import pc
            h = pc.ativa()
            self.write_log(f"[foco] {pc.titulo(h)} ({pc.exe_de(h)})")
            return nxt()
        if cmd == "@escuta":
            self.ligar_escuta(arg == "1")
            return nxt(500)
        if cmd == "@restaurar":
            self.root.deiconify()
            return nxt(800)
        if cmd == "@minimizar":
            self.root.iconify()
            return nxt(800)
        if cmd == "@atalho":  # simula o atalho global (o registro real é testado à parte)
            self.atalho()
            return nxt()
        if cmd in ("@injetar", "@injetar_ja"):  # _ja: fala por cima do JARVIS; modo contínuo: o "microfone" recebe este WAV; espera a fala ser processada
            antes, dur = self.segs, len(voz.ler_wav(arg)) / 16000
            self.mic.injetar(arg)
            self.write_log(f"[roteiro] injetado {Path(arg).name}")
            self._script_wait = True
            limite = time.time() + dur + 8
            def fim():
                if self.segs > antes or time.time() > limite:
                    if self.segs == antes:
                        self.write_log(f"[roteiro] nenhuma fala completa em {Path(arg).name}")
                    self._script_wait = False
                    self.root.after(600, self.next_script)
                else:
                    self.root.after(100, fim)
            return self.root.after(200, fim)
        if cmd == "@falar":
            self.toggle_mic(wav=arg)
            if self.roteiro.get("foto_ouvindo"):
                self.root.after(1500, lambda: self.foto(self.roteiro.pop("foto_ouvindo")))
            limite = time.time() + len(voz.ler_wav(arg)) / 16000 + 15
            def esperar():
                if self.recording and time.time() > limite:
                    self.write_log("[roteiro] fim da fala NÃO detectado"); self.stop_listening()
                elif self.recording:
                    self.root.after(50, esperar)
            return self.root.after(200, esperar)
        if cmd == "@solto":  # envia e já segue o roteiro, sem esperar a resposta
            self._entry_focus_in(); self.entry.insert(0, arg); self.send()
            return nxt(100)
        if cmd == "@fim":
            Path(self.roteiro["saida"]).write_text("\n".join(self.transcript), "utf-8")
            return self.root.after(800, self.sair)
        self._entry_focus_in()  # tira o texto de exemplo da caixa antes de digitar
        self.entry.insert(0, item)
        self.send()

    # ---------- configurações ----------
    def open_settings(self):
        if getattr(self, "settings_win", None) and self.settings_win.winfo_exists():
            return self.settings_win.lift()
        w = self.settings_win = tk.Toplevel(self.root)
        w.title("Configurações"); w.configure(bg=BG)
        sh = self.root.winfo_screenheight()
        w.geometry(f"{self.px(620)}x{min(self.px(640), int(sh * 0.85))}")
        w.minsize(self.px(420), self.px(320))
        w.transient(self.root)

        # rodapé fixo
        foot = tk.Frame(w, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        foot.pack(side="bottom", fill="x")
        info = tk.Label(foot, text="", fg=DIM, bg=PANEL, anchor="w", justify="left", font=("Segoe UI", 9))
        info.pack(side="top", fill="x", padx=12, pady=(6, 0))
        btns = tk.Frame(foot, bg=PANEL); btns.pack(fill="x", padx=8, pady=8)

        # corpo rolável
        holder = tk.Frame(w, bg=BG); holder.pack(fill="both", expand=True)
        canvas = tk.Canvas(holder, bg=BG, highlightthickness=0)
        sb = ttk.Scrollbar(holder, command=canvas.yview); canvas.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); canvas.pack(side="left", fill="both", expand=True)
        body = tk.Frame(canvas, bg=BG)
        win_id = canvas.create_window(0, 0, window=body, anchor="nw")
        body.bind("<Configure>", lambda e: canvas.config(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(win_id, width=e.width))
        w.bind("<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 120), "units"))
        info.config(wraplength=self.px(580))
        w.bind("<Configure>", lambda e: info.config(wraplength=max(200, w.winfo_width() - 30)), add="+")

        def lab(t):
            tk.Label(body, text=t, fg=DIM, bg=BG, anchor="w", font=("Segoe UI", 9)).pack(fill="x", padx=14, pady=(12, 2))
        self.sw = sw = {}

        lab("Pastas que o JARVIS pode acessar — duplo clique alterna o envio ao FreeLLMAPI")
        tree = ttk.Treeview(body, columns=("remoto",), height=4)
        tree.heading("#0", text="Pasta"); tree.heading("remoto", text="Envio remoto")
        tree.column("remoto", width=self.px(110), anchor="center", stretch=False)
        tree.pack(fill="x", padx=14)
        pastas = [dict(p) for p in self.cfg["pastas"]]
        def refresh():
            tree.delete(*tree.get_children())
            for i, p in enumerate(pastas):
                tree.insert("", "end", iid=str(i), text=p["caminho"], values=("autorizado" if p["remoto"] else "não",))
        def toggle(_=None):
            for i in tree.selection():
                pastas[int(i)]["remoto"] = not pastas[int(i)]["remoto"]
            refresh()
        def add():
            d = filedialog.askdirectory(parent=w)
            if d:
                pastas.append({"caminho": str(Path(d)), "remoto": False}); refresh()
        def remove():
            for i in sorted(tree.selection(), key=int, reverse=True):
                pastas.pop(int(i))
            refresh()
        tree.bind("<Double-1>", toggle); refresh()
        row = tk.Frame(body, bg=BG); row.pack(fill="x", padx=14, pady=4)
        for t, c in (("Adicionar pasta", add), ("Remover", remove), ("Alternar envio remoto", toggle)):
            self._btn(row, t, c).pack(side="left", padx=(0, 6))
        lab("Pastas pessoais (só acesso local; envio ao FreeLLMAPI continua desligado até você alternar acima)")
        pess = tk.Frame(body, bg=BG); pess.pack(fill="x", padx=14)
        pess_vars = []
        for i, nome in enumerate(("Documentos", "Downloads", "Área de Trabalho", "Imagens", "Músicas", "Vídeos")):
            caminho = core.pc.pasta_conhecida(nome)
            if not caminho:
                continue
            var = tk.BooleanVar(value=any(Path(p["caminho"]).resolve() == caminho.resolve() for p in pastas))
            def alterna(v=var, c=caminho):
                if v.get():
                    pastas.append({"caminho": str(c), "remoto": False})
                else:
                    pastas[:] = [p for p in pastas if Path(p["caminho"]).resolve() != c.resolve()]
                refresh()
            tk.Checkbutton(pess, text=nome, variable=var, command=alterna, bg=BG, fg=FG, selectcolor=PANEL,
                           activebackground=BG, activeforeground=FG).grid(row=i // 3, column=i % 3, sticky="w", padx=(0, 18))
            sw["pasta_" + nome] = var; pess_vars.append((var, caminho))

        def field(label, key, show=None, value=None):
            lab(label)
            e = tk.Entry(body, bg=PANEL, fg=FG, bd=0, insertbackground=CYAN, show=show, font=("Segoe UI", 10),
                         highlightthickness=1, highlightbackground=LINE, highlightcolor=CYAN)
            e.insert(0, self.cfg.get(key, "") if value is None else value)
            e.pack(fill="x", padx=14, ipady=4); sw[key] = e
        field("FreeLLMAPI — endereço (OpenAI-compatível)", "remoto_url")
        field("FreeLLMAPI — modelo (ex.: auto, auto:smart, gemini-2.5-flash)", "remoto_modelo")
        tem_chave = bool(core.get_key())
        field("FreeLLMAPI — chave (" + ("já salva no Gerenciador de Credenciais; deixe vazio para manter" if tem_chave
                                       else "nenhuma salva") + ")", "chave", show="•", value="")
        apagar = tk.BooleanVar(value=False); sw["apagar_chave"] = apagar
        if tem_chave:
            tk.Checkbutton(body, text="Apagar a chave salva ao salvar", variable=apagar, bg=BG, fg=FG, selectcolor=PANEL,
                           activebackground=BG, activeforeground=FG).pack(anchor="w", padx=14)
        field("Modelo local (Ollama)", "modelo_local")

        lab("Microfone")
        try:
            mics = ["Padrão do Windows"] + voz.Microfone.dispositivos()
        except Exception:
            mics = ["Padrão do Windows"]
        mic = ttk.Combobox(body, values=mics, state="readonly"); sw["microfone"] = mic
        mic.set(self.cfg.get("microfone") or mics[0]); mic.pack(fill="x", padx=14)
        meter = tk.Canvas(body, bg=PANEL, height=self.px(56), highlightthickness=1, highlightbackground=LINE)
        meter.pack(fill="x", padx=14, pady=(6, 0))
        meter_lbl = tk.Label(body, text="Fale algo depois de clicar em Testar microfone.", fg=DIM, bg=BG,
                             anchor="w", font=("Segoe UI", 9))
        meter_lbl.pack(fill="x", padx=14)
        teste = {"mic": None, "fim": 0}
        def mic_test():
            if teste["mic"]:
                return parar_mic()
            m = voz.Microfone()
            try:
                m.iniciar(None if mic.get() == mics[0] else mic.get())
            except Exception as e:
                return meter_lbl.config(text=f"Não consegui abrir este microfone: {e}", fg=AMBER)
            teste.update(mic=m, fim=time.time() + 8)
            mic_btn.config(text="Parar teste")
            animar()
        def animar():
            m = teste["mic"]
            if not m or not meter.winfo_exists():
                return
            W, H = meter.winfo_width(), meter.winfo_height()
            desenhar_onda(meter, m.niveis, 8, W - 8, H / 2, H / 2 - 4, CYAN)
            pico = max(list(m.niveis)[-25:] or [0])
            ok = pico >= 0.02
            meter_lbl.config(text=f"{m.nome}: " + ("captando som" if ok else "sem sinal — fale ou escolha outro microfone"),
                             fg=CYAN if ok else AMBER)
            if time.time() > teste["fim"]:
                return parar_mic()
            meter.after(33, animar)
        def parar_mic():
            if teste["mic"]:
                m = teste["mic"]; m.parar(); teste["mic"] = None
                self.write_log(f"[teste microfone] {m.nome}: {len(m.niveis)} blocos, pico {max(m.niveis, default=0):.3f}")
            if mic_btn.winfo_exists():
                mic_btn.config(text="Testar microfone")
        mic_btn = self._btn(body, "Testar microfone", lambda: (mic_test(), canvas.yview_moveto(1)))
        mic_btn.pack(anchor="w", padx=14, pady=6)

        uso = tk.BooleanVar(value=self.cfg.get("usar_remoto", True)); sw["usar_remoto"] = uso
        fala = tk.BooleanVar(value=self.cfg.get("falar_sempre", False)); sw["falar_sempre"] = fala
        auto = tk.BooleanVar(value=self.cfg.get("parar_sozinho", True)); sw["parar_sozinho"] = auto
        escuta = tk.BooleanVar(value=self.cfg.get("atender_jarvis", False)); sw["atender_jarvis"] = escuta
        field("Atalho global (começa a ouvir; enquanto falo ou trabalho, interrompe)", "atalho", value=self.cfg.get("atalho") or "ctrl+alt+j")
        lab("Voz do JARVIS")
        nomes = voz.vozes()
        vz = ttk.Combobox(body, values=nomes, state="readonly"); sw["voz"] = vz
        vz.set(self.cfg.get("voz") or nomes[0]); vz.pack(fill="x", padx=14)
        def ouvir_voz():
            f = voz.Falante(lambda k, d: None, vz.get())
            threading.Thread(target=lambda: f.falar("Às ordens. Esta é a minha voz."), daemon=True).start()
        def comparar_vozes():  # toca cada voz instalada, uma depois da outra, com a mesma frase
            def tocar():
                for n in nomes:
                    ev = threading.Event()
                    f = voz.Falante(lambda k, d, ev=ev: k in ("E", "X") and ev.set(), n)
                    apelido = n.split("-")[1].title() if n.startswith("pt_BR-") else n.split(" (")[0]
                    f.falar(f"Voz {apelido}. Encontrei dois arquivos. Quer o de hoje ou o de ontem?")
                    ev.wait(30)
            threading.Thread(target=tocar, daemon=True).start()
        linha = tk.Frame(body, bg=BG); linha.pack(anchor="w", padx=14, pady=6)
        self._btn(linha, "Ouvir esta voz", ouvir_voz).pack(side="left")
        self._btn(linha, f"Comparar as {len(nomes)} vozes instaladas", comparar_vozes).pack(side="left", padx=(8, 0))
        field("Segundos de silêncio depois da minha última palavra antes de enviar (1 a 8)", "espera_s",
              value=f"{self.mic.espera_s:g}")
        for t, v in (("Enviar sozinho depois desse silêncio", auto),
                     ("Atender por “Jarvis” (microfone sempre aberto, só reage depois do nome)", escuta),
                     ("Usar o FreeLLMAPI para trabalho pesado", uso), ("Falar todas as respostas (não só quando eu falo)", fala)):
            tk.Checkbutton(body, text=t, variable=v, bg=BG, fg=FG, selectcolor=PANEL, activebackground=BG,
                           activeforeground=FG).pack(anchor="w", padx=14, pady=(6, 0))
        tk.Frame(body, bg=BG, height=self.px(12)).pack()

        def valores():
            for v, c in pess_vars:  # caixas de pastas pessoais valem na hora de salvar
                tem = any(Path(p["caminho"]).resolve() == c.resolve() for p in pastas)
                if v.get() and not tem:
                    pastas.append({"caminho": str(c), "remoto": False})
                elif not v.get() and tem:
                    pastas[:] = [p for p in pastas if Path(p["caminho"]).resolve() != c.resolve()]
            novo = dict(self.cfg)
            novo.pop("assistente", None)  # o Codex saiu: o cérebro é sempre o modelo local do Ollama
            for k in ("remoto_url", "remoto_modelo", "modelo_local"):
                novo[k] = sw[k].get().strip()
            novo["atalho"] = sw["atalho"].get().strip().lower() or "ctrl+alt+j"
            try:
                novo["espera_s"] = min(8.0, max(1.0, float(sw["espera_s"].get().replace(",", "."))))
            except ValueError:
                novo["espera_s"] = self.mic.espera_s
            novo.update(pastas=pastas, usar_remoto=uso.get(), falar_sempre=fala.get(), parar_sozinho=auto.get(), voz=vz.get(),
                        atender_jarvis=escuta.get(),
                        microfone="" if mic.get() == mics[0] else mic.get())
            return novo
        def msg(t, cor=DIM):
            if info.winfo_exists():
                info.config(text=t, fg=cor)
        def testar():  # usa o que está digitado, sem salvar nada
            novo, chave = valores(), sw["chave"].get().strip() or core.get_key()
            if not novo["remoto_url"].startswith(("http://", "https://")):
                return msg("Endereço inválido: precisa começar com http:// ou https://", AMBER)
            msg("Testando conexão…")
            test_btn.config(state="disabled")
            def work():
                try:
                    r = core.http_json(novo["remoto_url"].rstrip("/") + "/models",
                                       headers={"Authorization": "Bearer " + chave} if chave else {}, timeout=8)
                    ids = [m["id"] for m in r.get("data", [])]
                    res = (f"Conectado. {len(ids)} modelos, por exemplo: " + ", ".join(ids[:8]), CYAN)
                except core.urllib.error.HTTPError as e:
                    if e.code == 401 and not chave:
                        res = ("O FreeLLMAPI está no ar, mas nenhuma chave foi informada. Abra http://localhost:3001 → Keys, "
                               "copie a chave, cole no campo “FreeLLMAPI — chave” e clique em Testar conexão de novo.", AMBER)
                    elif e.code == 401:
                        res = ("Conectou, mas a chave foi recusada (HTTP 401). Confira em http://localhost:3001 → Keys se ela está ativa "
                               "e cole de novo, sem espaços.", AMBER)
                    else:
                        res = (f"O servidor respondeu HTTP {e.code}.", AMBER)
                except Exception as e:
                    res = (f"Sem conexão com {novo['remoto_url']}: {getattr(e, 'reason', e)}", AMBER)
                def show():
                    msg(*res)
                    if test_btn.winfo_exists():
                        test_btn.config(state="normal")
                    self.write_log(f"[config] teste de conexão: {res[0]}")
                self.q.put((None, "call", show))
            threading.Thread(target=work, daemon=True).start()
        def salvar():
            novo = valores()
            if not novo["modelo_local"]:
                return msg("Informe o modelo local (ex.: qwen3:14b).", AMBER)
            if novo["remoto_url"] and not novo["remoto_url"].startswith(("http://", "https://")):
                return msg("Endereço do FreeLLMAPI inválido: precisa começar com http:// ou https://", AMBER)
            try:
                core.save_config(novo)
                chave = sw["chave"].get().strip()
                if chave:
                    core.set_key(chave)
                elif apagar.get():
                    core.set_key("")
                if core.load_config() != novo:
                    raise OSError("o arquivo salvo não confere com o que foi digitado")
            except Exception as e:
                self.write_log(f"[config] falha ao salvar: {e}")
                return msg(f"Não consegui salvar: {e}", AMBER)  # janela continua aberta, campos preservados
            self.cfg.clear(); self.cfg.update(novo)  # o agente usa o mesmo dicionário
            self.falante.voz_nome = novo["voz"]
            self.mic.espera_s = novo["espera_s"]
            if novo["atalho"] != getattr(self, "_atalho_ativo", None):
                self.atalho_registrar()
            self._atalho_ativo = novo["atalho"]
            self.ligar_escuta(novo["atender_jarvis"])
            threading.Thread(target=self.falante.aquecer, daemon=True).start()
            parar_mic()
            self.write_log("[config] salvas")
            w.destroy()
            self.say("Configurações salvas.", "prog")
            self.state_lbl.config(text="● Configurações salvas", fg=CYAN)
            self.root.after(2500, lambda: self.set_state(self.state))
        def cancelar():
            parar_mic(); w.destroy()
        w.protocol("WM_DELETE_WINDOW", cancelar)
        test_btn = self._btn(btns, "Testar conexão", testar); test_btn.pack(side="left", padx=4)
        self._btn(btns, "Salvar", salvar, fg=BG, bg=CYAN).pack(side="right", padx=4)
        self._btn(btns, "Cancelar", cancelar).pack(side="right", padx=4)


if __name__ == "__main__":
    try:
        core.APP_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%H:%M:%S ") + f"[início] pid {os.getpid()}, pasta {Path.cwd()}\n")
        App(sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "--roteiro" else None).root.mainloop()
    except Exception:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%H:%M:%S ") + "[erro fatal] " + traceback.format_exc())
        raise
