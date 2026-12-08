"""Aviso opcional de arquivo novo numa pasta escolhida. Só olha nomes e tamanhos no PC; nada sai daqui.
Um aviso por arquivo, e só quando ele parou de crescer (download/cópia terminou)."""
import time
from pathlib import Path

TEMPORARIOS = {".crdownload", ".part", ".tmp", ".download", ".partial", ".opdownload"}
TIPOS = {".pdf": "um PDF", ".docx": "um documento do Word", ".doc": "um documento do Word", ".xlsx": "uma planilha",
         ".csv": "uma planilha", ".txt": "um texto", ".md": "um texto", ".zip": "um arquivo compactado", ".rar": "um arquivo compactado",
         ".png": "uma imagem", ".jpg": "uma imagem", ".jpeg": "uma imagem", ".mp4": "um vídeo", ".mp3": "um áudio"}


class Vigia:
    def __init__(self, pasta, estavel_s=2.0):
        self.pasta, self.estavel_s = Path(pasta), estavel_s
        self.vistos = set(self._arquivos())  # o que já estava lá não é novidade
        self.crescendo = {}                  # caminho -> ((tamanho, mtime), desde quando está assim)

    def _arquivos(self):
        try:
            return [p for p in self.pasta.iterdir() if p.is_file()]
        except OSError:
            return []

    def checar(self, agora=None):
        """Arquivos novos e já completos desde a última checagem (cada um aparece uma vez só)."""
        agora = time.monotonic() if agora is None else agora
        novos = []
        for p in self._arquivos():
            if p in self.vistos or p.suffix.lower() in TEMPORARIOS or p.name.startswith(("~$", ".")):
                continue
            try:
                st = p.stat()
                marca = (st.st_size, st.st_mtime)
            except OSError:
                continue
            antes = self.crescendo.get(p)
            if not antes or antes[0] != marca:
                self.crescendo[p] = (marca, agora)  # ainda mudando: espera ficar parado
                continue
            if agora - antes[1] >= self.estavel_s and marca[0] > 0 and self._livre(p):
                self.vistos.add(p)
                self.crescendo.pop(p, None)
                novos.append(p)
        return novos

    @staticmethod
    def _livre(p):
        try:
            with open(p, "rb"):  # quem ainda está gravando costuma travar o arquivo
                return True
        except OSError:
            return False


def frase(p, pasta):
    return f"Chegou {TIPOS.get(p.suffix.lower(), 'um arquivo')} na pasta {Path(pasta).name}: {p.name}. Quer abrir?"


if __name__ == "__main__":  # autoteste: python vigia.py <pasta vazia de teste>
    import os, shutil, sys
    d = Path(sys.argv[1]); shutil.rmtree(d, ignore_errors=True); d.mkdir(parents=True)
    (d / "antigo.pdf").write_bytes(b"x")
    v = Vigia(d)
    assert v.checar(0) == []                              # arquivo que já existia não avisa
    (d / "relatorio.pdf.crdownload").write_bytes(b"12")
    assert v.checar(1) == [] and v.checar(5) == []        # download em andamento: nunca avisa
    os.rename(d / "relatorio.pdf.crdownload", d / "relatorio.pdf")
    assert v.checar(6) == []                              # acabou de aparecer: espera ficar parado
    with open(d / "relatorio.pdf", "ab") as f:
        f.write(b"345")
    assert v.checar(7) == []                              # cresceu: reinicia a espera
    assert v.checar(8) == [] and v.checar(9.5) == [d / "relatorio.pdf"]
    assert v.checar(20) == []                             # um aviso por arquivo
    assert frase(d / "relatorio.pdf", d) == f"Chegou um PDF na pasta {d.name}: relatorio.pdf. Quer abrir?"
    print("vigia ok")
