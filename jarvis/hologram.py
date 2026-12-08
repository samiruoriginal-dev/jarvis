"""Holograma 3D estilo laboratório do Tony Stark (Tkinter Canvas, reutilizando itens entre quadros)."""
import math
import random

BG = "#03060d"
ICE = "#c9f5ff"
CYAN = "#45d9ff"
CYAN_MID = "#1a7596"
CYAN_DIM = "#0f3c54"
BACK_HI = "#0c2b40"
BACK_DIM = "#061522"
WHITE = "#f7fdff"


def _sph_to_xyz(lat, lon):
    cl = math.cos(lat)
    return cl * math.cos(lon), math.sin(lat), cl * math.sin(lon)


def _lerp_hex(c1, c2, t):
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
    r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
    return f"#{int(r1 + (r2 - r1) * t):02x}{int(g1 + (g2 - g1) * t):02x}{int(b1 + (b2 - b1) * t):02x}"


class HologramSphere:
    """Esfera holográfica com trilhas de circuito, nós, órbitas internas e núcleo suspenso.
    Todos os itens do Canvas são criados uma vez e atualizados via coords/itemconfig."""

    def __init__(self, cv):
        self.cv = cv
        self.rng = random.Random(42)
        self.tracks = []      # lista de trilhas: cada trilha é lista de pontos (x,y,z) + sector_id
        self.nodes = []       # lista de nós: (x, y, z, sector_id, size)
        self.orbit_pts = []   # 3 órbitas internas: cada uma com 36 pontos base
        self.item_segs = []   # (canvas_id, track_idx, pt_idx_a, pt_idx_b, sector_id)
        self.item_nodes = []  # (canvas_id, node_idx)
        self.item_orbits = [] # (canvas_id, orbit_idx, seg_idx)
        self.item_pulses = [] # linhas de pulso radial (entrada/saída)
        self.pulses = []      # pulsos ativos: {"dir": 1|-1, "r": 0..1, "x":.., "y":.., "z":.., "amp":..}
        self.core_items = []
        self.intro_arc = None
        self.intro_ring = None
        self.shell_halo = None

        self.env_mic = 0.0
        self.env_spk = 0.0
        self.prev_spk = 0.0
        self.prev_mic = 0.0
        self.align_blend = 0.0
        self.idle_sig_track = 0
        self.idle_sig_pos = 0.0
        self.last_t = None

        self._build_geometry()
        self._create_canvas_items()

    def _build_geometry(self):
        # Gera trilhas finas estilo placa de circuito curvadas sobre a esfera,
        # com regiões densas e grandes áreas vazias para transparência máxima.
        clusters = [
            (0.32, 0.35), (-0.42, 1.75), (0.50, 3.05), (-0.20, 4.45),
            (0.72, 5.35), (-0.68, 0.85), (0.05, 2.35), (-0.52, 3.80),
        ]
        for tidx in range(62):
            if tidx < 50:
                clat, clon = clusters[tidx % len(clusters)]
                lat = max(-1.32, min(1.32, clat + self.rng.uniform(-0.34, 0.34)))
                lon = clon + self.rng.uniform(-0.48, 0.48)
            else:
                lat = self.rng.uniform(-1.20, 1.20)
                lon = self.rng.uniform(0, math.tau)
            pts = [_sph_to_xyz(lat, lon)]
            steps = self.rng.randint(3, 6)
            for s in range(steps):
                # Traços ortogonais sobre a casca esférica (como na referência)
                if s % 2 == 0:
                    dlat = self.rng.choice([-1, 1]) * self.rng.uniform(0.08, 0.22)
                    dlon = 0.0
                else:
                    dlat = 0.0
                    dlon = self.rng.choice([-1, 1]) * self.rng.uniform(0.12, 0.30)
                lat = max(-1.38, min(1.38, lat + dlat))
                lon = (lon + dlon) % math.tau
                pts.append(_sph_to_xyz(lat, lon))
            sector = tidx % 12
            self.tracks.append((pts, sector))
            self.nodes.append((*pts[0], sector, 1.3))
            if len(pts) > 2 and tidx % 2 == 0:
                self.nodes.append((*pts[len(pts) // 2], sector, 1.0))
            self.nodes.append((*pts[-1], sector, 1.5))

        # 3 órbitas internas próximas ao núcleo (como na referência)
        for oidx, rad in enumerate((0.20, 0.28, 0.37)):
            ring = []
            for k in range(37):
                a = k * math.tau / 36
                ring.append((rad * math.cos(a), 0.0, rad * math.sin(a)))
            self.orbit_pts.append(ring)

    def _create_canvas_items(self):
        cv = self.cv
        # Halo externo sutil da casca
        self.shell_halo = cv.create_oval(0, 0, 0, 0, outline=BACK_DIM, width=1)

        # Segmentos das trilhas
        for tidx, (pts, sector) in enumerate(self.tracks):
            for i in range(len(pts) - 1):
                cid = cv.create_line(0, 0, 0, 0, fill=BACK_DIM, width=1, capstyle="round")
                self.item_segs.append((cid, tidx, i, i + 1, sector))

        # Nós luminosos
        for nidx in range(len(self.nodes)):
            cid = cv.create_oval(0, 0, 0, 0, fill=BACK_DIM, outline="")
            self.item_nodes.append((cid, nidx))

        # Pulsos radiais (voz entrando -> núcleo; resposta saindo -> casca)
        for _ in range(18):
            cid = cv.create_line(0, 0, 0, 0, fill=CYAN, width=1.5, capstyle="round", state="hidden")
            self.item_pulses.append(cid)

        # 3 órbitas internas
        for oidx, ring in enumerate(self.orbit_pts):
            for i in range(len(ring) - 1):
                cid = cv.create_line(0, 0, 0, 0, fill=CYAN_DIM, width=1, state="hidden")
                self.item_orbits.append((cid, oidx, i))

        # Núcleo suspenso (3 camadas)
        c_out = cv.create_oval(0, 0, 0, 0, fill="#082738", outline="")
        c_mid = cv.create_oval(0, 0, 0, 0, fill="#19789c", outline="")
        c_in = cv.create_oval(0, 0, 0, 0, fill=WHITE, outline=ICE, width=1)
        self.core_items = [c_out, c_mid, c_in]

        # Elementos da entrada (~2s)
        self.intro_arc = cv.create_arc(0, 0, 0, 0, start=0, extent=1, style="arc", outline=ICE, width=2, state="hidden")
        self.intro_ring = cv.create_oval(0, 0, 0, 0, outline=CYAN, width=1.5, state="hidden")

    def hide_all(self):
        cv = self.cv
        for cid, *_ in self.item_segs:
            cv.itemconfig(cid, state="hidden")
        for cid, _ in self.item_nodes:
            cv.itemconfig(cid, state="hidden")
        for cid, *_ in self.item_orbits:
            cv.itemconfig(cid, state="hidden")
        for cid in self.item_pulses:
            cv.itemconfig(cid, state="hidden")
        for cid in self.core_items:
            cv.itemconfig(cid, state="hidden")
        cv.itemconfig(self.shell_halo, state="hidden")
        cv.itemconfig(self.intro_arc, state="hidden")
        cv.itemconfig(self.intro_ring, state="hidden")

    def update(self, cx, cy, R, t, state, mic_level=0.0, speak_level=0.0, intro_p=1.0, muted=False):
        cv = self.cv
        dt = 0.033 if self.last_t is None else max(0.005, min(0.1, t - self.last_t))
        self.last_t = t

        # Envelopes suaves de áudio
        if muted or state not in ("ouvindo",):
            mic_target = 0.0
        else:
            mic_target = max(0.0, min(1.0, mic_level))
        self.env_mic = max(mic_target, self.env_mic * (0.82 if mic_target < self.env_mic else 0.5))

        spk_target = max(0.0, min(1.0, speak_level)) if state == "falando" else 0.0
        self.env_spk = max(spk_target, self.env_spk * 0.78)

        # Corta ondas de saída imediatamente se a fala foi interrompida
        if state != "falando":
            self.pulses = [p for p in self.pulses if p["dir"] < 0]

        # Dispara pulsos de entrada quando usuário fala
        if state == "ouvindo" and not muted and self.env_mic > 0.12:
            if (self.env_mic - self.prev_mic > 0.06 or self.rng.random() < self.env_mic * 0.45) and len(self.pulses) < 16:
                n = self.nodes[self.rng.randrange(len(self.nodes))]
                self.pulses.append({"dir": -1, "r": 1.0, "x": n[0], "y": n[1], "z": n[2], "amp": self.env_mic})
        self.prev_mic = self.env_mic

        # Dispara ondas de saída quando Jarvis fala (sílabas mais fortes)
        if state == "falando" and self.env_spk > 0.10:
            if (self.env_spk - self.prev_spk > 0.05 or self.rng.random() < self.env_spk * 0.55) and len(self.pulses) < 18:
                lat = self.rng.uniform(-1.1, 1.1)
                lon = self.rng.uniform(0, math.tau)
                px, py, pz = _sph_to_xyz(lat, lon)
                self.pulses.append({"dir": 1, "r": 0.08, "x": px, "y": py, "z": pz, "amp": self.env_spk})
        self.prev_spk = self.env_spk

        # Atualiza pulsos radiais
        novos = []
        for p in self.pulses:
            vel = (1.6 + 1.4 * p["amp"]) * dt
            p["r"] += p["dir"] * vel
            if 0.06 <= p["r"] <= 1.02:
                novos.append(p)
        self.pulses = novos

        # Sinal ocasional em repouso
        self.idle_sig_pos += dt * 1.4
        if self.idle_sig_pos > 1.3:
            self.idle_sig_pos = 0.0
            self.idle_sig_track = (self.idle_sig_track + 7) % len(self.tracks)

        # Alinhamento das órbitas ao pensar
        align_tgt = 1.0 if state == "pensando" else 0.0
        self.align_blend += (align_tgt - self.align_blend) * min(1.0, dt * 6.5)

        # Rotação da esfera (inverte sentido quando Jarvis fala!)
        rot_dir = -1.0 if state == "falando" else 1.0
        rot_spd = 0.18 if state == "pronto" else (0.35 if state == "ouvindo" else (0.55 if state == "pensando" else 0.42))
        ay = t * rot_spd * rot_dir
        ax = 0.28 + 0.10 * math.sin(t * 0.45)
        cay, say = math.cos(ay), math.sin(ay)
        cax, sax = math.cos(ax), math.sin(ax)

        def proj(x, y, z, scale=1.0):
            x1 = x * cay + z * say
            z1 = -x * say + z * cay
            y2 = y * cax - z1 * sax
            z2 = y * sax + z1 * cax
            f = 2.65 / (2.65 - z2 * 0.58)
            return cx + x1 * R * scale * f, cy + y2 * R * scale * f, z2

        # Sequência de entrada (~2.0s)
        in_intro = intro_p < 1.0
        reveal_z = -1.2 + intro_p * 2.4 if in_intro else 2.0
        circuit_alpha = max(0.0, min(1.0, (intro_p - 0.55) / 0.45)) if in_intro else 1.0

        # Sem contorno sólido externo: a própria densidade das trilhas revela a esfera
        if in_intro and 0.25 <= intro_p < 0.72:
            cv.itemconfig(self.shell_halo, state="hidden")
        else:
            cv.itemconfig(self.shell_halo, state="hidden")

        # Arco da entrada (primeira volta ao redor do núcleo + pulso na superfície)
        if in_intro:
            if 0.25 <= intro_p < 0.72:
                k = (intro_p - 0.25) / 0.47
                rr = R * (0.28 + 0.72 * k)
                cv.itemconfig(self.intro_arc, state="normal", start=(k * 360) % 360, extent=min(320, 40 + k * 280))
                cv.coords(self.intro_arc, cx - rr, cy - rr, cx + rr, cy + rr)
            else:
                cv.itemconfig(self.intro_arc, state="hidden")
            if 0.55 <= intro_p < 1.0:
                k = (intro_p - 0.55) / 0.45
                rr = R * k
                cv.itemconfig(self.intro_ring, state="normal", outline=_lerp_hex(ICE, BACK_DIM, k))
                cv.coords(self.intro_ring, cx - rr, cy - rr, cx + rr, cy + rr)
            else:
                cv.itemconfig(self.intro_ring, state="hidden")
        else:
            cv.itemconfig(self.intro_arc, state="hidden")
            cv.itemconfig(self.intro_ring, state="hidden")

        # Onda ativa de saída (Jarvis falando) ou setores iluminados (usuário falando)
        out_waves = [p["r"] for p in self.pulses if p["dir"] > 0]
        max_out_amp = max((p["amp"] for p in self.pulses if p["dir"] > 0), default=0.0)
        active_sectors = max(1, int(self.env_mic * 12)) if (state == "ouvindo" and not muted and self.env_mic > 0.05) else 0

        # Projeta pontos das trilhas uma vez por quadro
        proj_tracks = []
        for pts, _ in self.tracks:
            proj_tracks.append([proj(x, y, z) for (x, y, z) in pts])

        for cid, tidx, ia, ib, sector in self.item_segs:
            if circuit_alpha <= 0.02:
                cv.itemconfig(cid, state="hidden")
                continue
            pa = proj_tracks[tidx][ia]
            pb = proj_tracks[tidx][ib]
            zm = 0.5 * (pa[2] + pb[2])
            if in_intro and zm > reveal_z:
                cv.itemconfig(cid, state="hidden")
                continue

            # Cor e espessura base por profundidade
            front = max(0.0, min(1.0, (zm + 0.85) / 1.7))
            col = _lerp_hex(BACK_DIM, CYAN_MID, front)
            w_line = 1.0 if zm < 0 else 1.25

            # Sinal em repouso percorrendo uma trilha
            if state == "pronto" and tidx == self.idle_sig_track:
                seg_pos = ia / max(1, len(proj_tracks[tidx]) - 1)
                if abs(seg_pos - self.idle_sig_pos) < 0.25 and zm > -0.2:
                    col = CYAN
                    w_line = 1.8

            # Usuário falando: acende setores proporcionais ao volume
            elif state == "ouvindo" and active_sectors > 0:
                if (sector + int(t * 3)) % 12 < active_sectors and zm > -0.35:
                    col = _lerp_hex(CYAN_MID, ICE, min(1.0, 0.35 + self.env_mic))
                    w_line = 1.4 + 1.0 * self.env_mic

            # Jarvis falando: onda saindo ilumina as trilhas da frente
            elif state == "falando" and self.env_spk > 0.08:
                if out_waves and zm > -0.25:
                    col = _lerp_hex(CYAN_MID, ICE, min(1.0, 0.3 + max_out_amp))
                    w_line = 1.5 + 1.1 * self.env_spk

            # Pensando: casca levemente atenuada para destacar o núcleo e as órbitas alinhadas
            elif state == "pensando":
                col = _lerp_hex(BACK_DIM, CYAN_DIM, front)

            cv.itemconfig(cid, state="normal", fill=col, width=w_line)
            cv.coords(cid, pa[0], pa[1], pb[0], pb[1])

        # Nós luminosos
        for cid, nidx in self.item_nodes:
            if circuit_alpha <= 0.15:
                cv.itemconfig(cid, state="hidden")
                continue
            nx, ny, nz, sector, sz = self.nodes[nidx]
            px, py, pz = proj(nx, ny, nz)
            if in_intro and pz > reveal_z:
                cv.itemconfig(cid, state="hidden")
                continue
            lit = False
            if state == "ouvindo" and active_sectors > 0 and (sector + int(t * 3)) % 12 < active_sectors and pz > -0.2:
                lit = True
            elif state == "falando" and self.env_spk > 0.12 and pz > -0.2:
                lit = True
            col = ICE if lit else (_lerp_hex(BACK_DIM, CYAN, max(0.0, (pz + 0.6) / 1.5)))
            r_nd = sz * (1.25 if lit else (0.95 if pz > 0 else 0.65))
            cv.itemconfig(cid, state="normal", fill=col)
            cv.coords(cid, px - r_nd, py - r_nd, px + r_nd, py + r_nd)

        # Pulsos radiais (voz entrando vs resposta saindo)
        for idx, cid in enumerate(self.item_pulses):
            if idx < len(self.pulses) and not in_intro:
                p = self.pulses[idx]
                r0 = p["r"]
                r1 = max(0.05, min(1.0, r0 - p["dir"] * 0.22))
                x0, y0, z0 = proj(p["x"] * r0, p["y"] * r0, p["z"] * r0)
                x1, y1, z1 = proj(p["x"] * r1, p["y"] * r1, p["z"] * r1)
                col = ICE if p["amp"] > 0.45 else CYAN
                cv.itemconfig(cid, state="normal", fill=col, width=1.4 + 1.4 * p["amp"])
                cv.coords(cid, x0, y0, x1, y1)
            else:
                cv.itemconfig(cid, state="hidden")

        # 3 Órbitas internas inclinadas (alinham-se ao pensar!)
        tilts = [
            (0.55, 0.20, 1.3),
            (-0.62, 0.45, -1.8),
            (0.18, -0.78, 2.4),
        ]
        show_orbits = (not in_intro) or (intro_p > 0.40)
        for cid, oidx, i in self.item_orbits:
            if not show_orbits:
                cv.itemconfig(cid, state="hidden")
                continue
            tx, tz, spd = tilts[oidx]
            # Ao pensar, as 3 órbitas convergem para um plano alinhado
            tx_cur = tx * (1.0 - self.align_blend * 0.88)
            tz_cur = tz * (1.0 - self.align_blend * 0.88)
            spin = t * spd * (-1.0 if state == "falando" else 1.0)
            cs, ss = math.cos(spin), math.sin(spin)
            ctx, stx = math.cos(tx_cur), math.sin(tx_cur)
            ctz, stz = math.cos(tz_cur), math.sin(tz_cur)

            def _orb_pt(pt):
                ox, oy, oz = pt
                # gira no plano da órbita
                rx, rz = ox * cs + oz * ss, -ox * ss + oz * cs
                ry = oy
                # inclina em X e Z
                ry1, rz1 = ry * ctx - rz * stx, ry * stx + rz * ctx
                rx2, ry2 = rx * ctz - ry1 * stz, rx * stz + ry1 * ctz
                return proj(rx2, ry2, rz1)

            pa = _orb_pt(self.orbit_pts[oidx][i])
            pb = _orb_pt(self.orbit_pts[oidx][i + 1])
            zm = 0.5 * (pa[2] + pb[2])
            if state == "pensando":
                col = ICE if zm > 0 else CYAN
                w_o = 1.8 if zm > 0 else 1.1
            elif state == "falando":
                col = CYAN if zm > 0 else CYAN_DIM
                w_o = 1.5 if zm > 0 else 1.0
            else:
                col = CYAN_MID if zm > 0 else BACK_HI
                w_o = 1.2 if zm > 0 else 0.9
            cv.itemconfig(cid, state="normal", fill=col, width=w_o)
            cv.coords(cid, pa[0], pa[1], pb[0], pb[1])

        # Núcleo suspenso no centro
        if in_intro and intro_p < 0.15:
            # Ponto de luz inicial
            rp = max(1.5, R * 0.03 * (intro_p / 0.15))
            cv.itemconfig(self.core_items[0], state="hidden")
            cv.itemconfig(self.core_items[1], state="hidden")
            cv.itemconfig(self.core_items[2], state="normal", fill=WHITE, outline=ICE)
            cv.coords(self.core_items[2], cx - rp, cy - rp, cx + rp, cy + rp)
        else:
            resp = 1.0 + 0.08 * math.sin(t * 2.2)
            if state == "pensando":
                boost = 1.35 + 0.25 * math.sin(t * 7.0)
            elif state == "falando":
                boost = 1.15 + 0.55 * self.env_spk
            elif state == "ouvindo":
                boost = 1.0 + 0.45 * self.env_mic
            else:
                boost = resp

            r_out = max(5, R * 0.10 * boost)
            r_mid = max(3, R * 0.055 * boost)
            r_in = max(2, R * 0.028 * boost)
            cv.itemconfig(self.core_items[0], state="normal", fill="#0b364d" if state != "pensando" else "#165d82")
            cv.itemconfig(self.core_items[1], state="normal", fill=CYAN_MID if state == "pronto" else CYAN)
            cv.itemconfig(self.core_items[2], state="normal", fill=WHITE, outline=ICE)
            cv.coords(self.core_items[0], cx - r_out, cy - r_out, cx + r_out, cy + r_out)
            cv.coords(self.core_items[1], cx - r_mid, cy - r_mid, cx + r_mid, cy + r_mid)
            cv.coords(self.core_items[2], cx - r_in, cy - r_in, cx + r_in, cy + r_in)
