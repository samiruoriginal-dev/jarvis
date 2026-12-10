"""Complemento do Blender para o JARVIS: recebe comandos fixos (criar, cor, mover, girar, escala, renomear, apagar,
desfazer, renderizar, salvar, cena) só de 127.0.0.1, com uma senha local, e responde o que ficou na cena.
Não executa código arbitrário. Instale copiando para scripts/addons e ative em Preferências → Complementos."""
bl_info = {"name": "JARVIS (controle por voz)", "author": "JARVIS", "version": (1, 0), "blender": (4, 0, 0),
           "location": "Servidor local 127.0.0.1:9877", "category": "System"}

import json, math, os, queue, secrets, socket, threading
from pathlib import Path
import bpy

PORTA = 9877
TOKEN_FILE = (Path.home() / "AppData" / "Roaming" / "Jarvis" if os.name == "nt" else  # Linux: ~/.config/jarvis
              Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "jarvis") / "blender.token"
CORES = {"vermelho": (0.8, 0.05, 0.05), "verde": (0.05, 0.6, 0.1), "azul": (0.05, 0.2, 0.8), "amarelo": (0.9, 0.8, 0.05),
         "laranja": (0.9, 0.35, 0.02), "roxo": (0.4, 0.1, 0.7), "rosa": (0.9, 0.3, 0.6), "branco": (0.9, 0.9, 0.9),
         "preto": (0.02, 0.02, 0.02), "cinza": (0.3, 0.3, 0.3), "marrom": (0.3, 0.15, 0.05), "dourado": (0.8, 0.6, 0.1)}
FORMAS = {"cubo": "primitive_cube_add", "esfera": "primitive_uv_sphere_add", "cilindro": "primitive_cylinder_add",
          "cone": "primitive_cone_add", "plano": "primitive_plane_add", "rosca": "primitive_torus_add",
          "toro": "primitive_torus_add", "macaco": "primitive_monkey_add"}
_fila = queue.Queue()
_srv = None


def _senha():
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not TOKEN_FILE.exists():
        TOKEN_FILE.write_text(secrets.token_hex(16), "utf-8")
    return TOKEN_FILE.read_text("utf-8").strip()


def _ctx():
    """Contexto de uma janela com a vista 3D (operadores chamados de fora da interface precisam dele)."""
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                return {"window": win, "screen": win.screen, "area": area,
                        "region": next(r for r in area.regions if r.type == "WINDOW")}
    win = bpy.context.window_manager.windows[0]
    return {"window": win, "screen": win.screen}


def _obj(nome):
    if not nome:
        o = bpy.context.view_layer.objects.active
        if not o:
            raise ValueError("nenhum objeto selecionado; diga o nome")
        return o
    o = bpy.data.objects.get(nome) or next((x for x in bpy.data.objects if x.name.lower() == nome.lower()), None) or \
        next((x for x in bpy.data.objects if nome.lower() in x.name.lower()), None)
    if not o:
        raise ValueError(f"não achei o objeto “{nome}”; objetos: {', '.join(x.name for x in bpy.data.objects)}")
    return o


def _rgb(cor):
    c = (cor or "").strip().lower().lstrip("#")
    if c in CORES:
        return CORES[c]
    if len(c) == 6:
        try:
            return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))
        except ValueError:
            pass
    raise ValueError(f"não conheço a cor “{cor}”; use {', '.join(CORES)} ou #RRGGBB")


def _pintar(o, cor):
    rgb = _rgb(cor)
    mat = bpy.data.materials.new(f"{o.name} {cor}")
    try:
        mat.use_nodes = True
    except Exception:
        pass
    if mat.node_tree:
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf:
            bsdf.inputs[0].default_value = (*rgb, 1.0)  # Base Color
    mat.diffuse_color = (*rgb, 1.0)  # cor na vista sólida
    if o.data and hasattr(o.data, "materials"):
        o.data.materials.clear()
        o.data.materials.append(mat)
    return mat


def _desc(o):
    l = tuple(round(v, 2) for v in o.location)
    return f"{o.name} ({o.type.lower()}) em {l}"


def _marcar(msg):
    try:
        with bpy.context.temp_override(**_ctx()):
            bpy.ops.ed.undo_push(message=f"JARVIS: {msg}")  # Ctrl+Z desfaz o que o JARVIS fez
    except Exception:
        pass


def executar(acao, p):
    if acao == "cena":
        objs = [_desc(o) for o in bpy.context.scene.objects]
        ativo = bpy.context.view_layer.objects.active
        return {"arquivo": bpy.data.filepath or "(sem salvar)", "objetos": objs, "ativo": ativo.name if ativo else None}
    if acao == "criar":
        forma = (p.get("forma") or "cubo").lower()
        if forma not in FORMAS:
            raise ValueError(f"não sei criar “{forma}”; formas: {', '.join(FORMAS)}")
        antes = set(bpy.data.objects)
        with bpy.context.temp_override(**_ctx()):
            getattr(bpy.ops.mesh, FORMAS[forma])(location=tuple(p.get("posicao") or (0, 0, 0)))
        novo = next(iter(set(bpy.data.objects) - antes), None)
        if not novo:
            raise RuntimeError("o Blender não criou o objeto")
        if p.get("nome"):
            novo.name = p["nome"]
        if p.get("tamanho"):
            novo.scale = (float(p["tamanho"]),) * 3
        if p.get("cor"):
            _pintar(novo, p["cor"])
        _marcar(f"criar {forma}")
        return {"criado": _desc(novo), "cor": p.get("cor")}
    if acao == "cor":
        o = _obj(p.get("objeto"))
        mat = _pintar(o, p.get("cor"))
        _marcar("cor")
        return {"objeto": o.name, "material": mat.name, "cor": [round(v, 2) for v in mat.diffuse_color[:3]]}
    if acao == "mover":
        o = _obj(p.get("objeto"))
        if p.get("posicao") is not None:
            o.location = tuple(float(v) for v in p["posicao"])
        else:
            o.location = tuple(a + float(d) for a, d in zip(o.location, p.get("deslocar") or (0, 0, 0)))
        _marcar("mover")
        return {"objeto": _desc(o)}
    if acao == "girar":
        o = _obj(p.get("objeto"))
        eixo = "xyz".index((p.get("eixo") or "z").lower())
        o.rotation_euler[eixo] += math.radians(float(p.get("graus") or 90))
        _marcar("girar")
        return {"objeto": o.name, "rotacao_graus": [round(math.degrees(v)) for v in o.rotation_euler]}
    if acao == "escala":
        o = _obj(p.get("objeto"))
        o.scale = tuple(v * float(p.get("fator") or 1) for v in o.scale)
        _marcar("escala")
        return {"objeto": o.name, "escala": [round(v, 2) for v in o.scale]}
    if acao == "renomear":
        o = _obj(p.get("objeto"))
        o.name = p["novo_nome"]
        _marcar("renomear")
        return {"objeto": o.name}
    if acao == "apagar":  # o JARVIS só manda depois da sua confirmação
        o = _obj(p.get("objeto"))
        nome = o.name
        bpy.data.objects.remove(o, do_unlink=True)
        _marcar("apagar")
        return {"apagado": nome, "existe": nome in bpy.data.objects}
    if acao == "desfazer":
        with bpy.context.temp_override(**_ctx()):
            r = bpy.ops.ed.undo()
        return {"desfeito": "FINISHED" in r}
    if acao == "renderizar":
        caminho = p.get("caminho") or str(Path.home() / "Pictures" / "render_jarvis.png")
        cena = bpy.context.scene
        if not cena.camera:
            raise ValueError("a cena não tem câmera; crie uma câmera antes de renderizar")
        antigo = cena.render.filepath
        cena.render.filepath = caminho
        try:
            with bpy.context.temp_override(**_ctx()):
                bpy.ops.render.render(write_still=True)
        finally:
            cena.render.filepath = antigo
        return {"imagem": caminho, "existe": os.path.isfile(caminho)}
    if acao == "salvar":
        caminho = p.get("caminho") or bpy.data.filepath
        if not caminho:
            raise ValueError("o arquivo ainda não tem nome; diga um nome para salvar")
        with bpy.context.temp_override(**_ctx()):
            bpy.ops.wm.save_as_mainfile(filepath=caminho)
        return {"salvo": caminho, "existe": os.path.isfile(caminho)}
    raise ValueError(f"ação desconhecida: {acao}")


def _processar():
    while not _fila.empty():
        pedido, resposta, pronto = _fila.get()
        try:
            resposta["ok"] = executar(pedido.get("acao"), pedido.get("params") or {})
        except Exception as e:
            resposta["erro"] = str(e)
        pronto.set()
    return 0.1


def _atender(conn, senha):
    with conn:
        conn.settimeout(10)
        dados = b""
        while not dados.endswith(b"\n"):
            parte = conn.recv(65536)
            if not parte:
                return
            dados += parte
        try:
            pedido = json.loads(dados)
        except ValueError:
            return
        if not secrets.compare_digest(str(pedido.get("senha", "")), senha):
            conn.sendall(b'{"erro": "senha errada"}\n')
            return
        resposta, pronto = {}, threading.Event()
        _fila.put((pedido, resposta, pronto))  # o Blender só aceita mudanças na thread principal
        pronto.wait(600)
        conn.sendall((json.dumps(resposta or {"erro": "o Blender não respondeu"}, ensure_ascii=False) + "\n").encode())


def _servir(s, senha):
    while True:
        try:
            conn, _ = s.accept()
        except OSError:
            return
        threading.Thread(target=_atender, args=(conn, senha), daemon=True).start()


def register():
    global _srv
    senha = _senha()
    _srv = socket.socket()
    _srv.bind(("127.0.0.1", PORTA))  # só o próprio PC
    _srv.listen(4)
    threading.Thread(target=_servir, args=(_srv, senha), daemon=True).start()
    bpy.app.timers.register(_processar, persistent=True)


def unregister():
    global _srv
    if bpy.app.timers.is_registered(_processar):
        bpy.app.timers.unregister(_processar)
    if _srv:
        _srv.close()
        _srv = None


if __name__ == "__main__":  # blender --python jarvis_blender.py: liga só nesta sessão
    register()
