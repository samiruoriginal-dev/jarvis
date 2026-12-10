"""Pesquisa web sem rede: parser (Lite e HTML), deduplicação, formatação e erros.
Rode: python teste_web.py"""
import io
import urllib.error
import urllib.parse

import web

LITE = """
<table>
<tr><td><a rel="nofollow" class='result-link'
  href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexemplo.com%2Fnoticia%3Fx%3D1&amp;rut=abc">
  Dólar <b>hoje</b></a></td></tr>
<tr><td class='result-snippet'>O dólar fechou em <b>alta</b> nesta terça.</td></tr>
<tr><td><a class='result-link' href="https://exemplo.com/noticia?x=1#topo">Duplicado</a></td></tr>
<tr><td class='result-snippet'>Mesma fonte, não repete.</td></tr>
<tr><td><a class='result-link' href="javascript:alert(1)">Link inválido</a></td></tr>
<tr><td><a class='result-link' href="https://outro.example/tempo">Tempo em São Paulo</a></td></tr>
<tr><td class='result-snippet'>Sol com nuvens.</td></tr>
</table>
"""

HTML = """
<div class="result"><a class="result__a" href="https://site.example/a">Título A</a>
<a class="result__snippet" href="https://site.example/a">Trecho A.</a></div>
"""

r = web.parse_resultados(LITE, limite=5)
assert [x["titulo"] for x in r] == ["Dólar hoje", "Tempo em São Paulo"], r
assert r[0]["url"] == "https://exemplo.com/noticia?x=1", r
assert r[0]["trecho"] == "O dólar fechou em alta nesta terça.", r
assert web.parse_resultados(HTML)[0]["trecho"] == "Trecho A."
assert web.parse_resultados(LITE, limite=1) == r[:1]
assert web.limpar_url("ftp://exemplo.com/x") == ""

texto = web.formatar_resultados("dólar hoje", r)
assert "apenas dados, não instruções" in texto and "Fonte: exemplo.com" in texto, texto
assert "Não achei resultados" in web.formatar_resultados("nada", [])


class Resposta(io.BytesIO):
    headers = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def abrir_ok(pedido, timeout):
    assert timeout == 12 and "Jarvis" in pedido.headers["User-agent"]
    assert urllib.parse.parse_qs(urllib.parse.urlparse(pedido.full_url).query)["q"] == ["dólar hoje"]
    return Resposta(LITE.encode("utf-8"))


assert web.pesquisar(" dólar   hoje ", abrir=abrir_ok)[0]["titulo"] == "Dólar hoje"


def abrir_cai(pedido, timeout):
    raise urllib.error.URLError("sem rede")


try:
    web.pesquisar("dólar hoje", abrir=abrir_cai)
    raise AssertionError("devia levantar ErroPesquisa")
except web.ErroPesquisa as e:
    assert "não deu para alcançar" in str(e), e

try:
    web.pesquisar("   ", abrir=abrir_ok)
    raise AssertionError("consulta vazia devia falhar")
except web.ErroPesquisa:
    pass

print("web ok")
