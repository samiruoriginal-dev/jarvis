"""Consultas na internet sem rede: parser (Lite e HTML), deduplicação, formatação, bloqueio, tempo, cotação e erros.
Rode: python teste_web.py"""
import io
import json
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


# --- verificação de robô do DuckDuckGo: erro claro, não "sem resultados" ---
BLOQ = "<html><form id='challenge-form'>Unfortunately, bots use DuckDuckGo too.</form><script src='/anomaly.js'></script></html>"
try:
    web.pesquisar("dólar hoje", abrir=lambda p, timeout: Resposta(BLOQ.encode()))
    raise AssertionError("bloqueio devia levantar ErroPesquisa")
except web.ErroPesquisa as e:
    assert "verificação de robô" in str(e), e


class Resposta202(Resposta):
    status = 202


try:
    web.pesquisar("dólar hoje", abrir=lambda p, timeout: Resposta202(b""))
    raise AssertionError("HTTP 202 devia levantar ErroPesquisa")
except web.ErroPesquisa as e:
    assert "verificação de robô" in str(e), e

try:  # página sem resultado e sem bloqueio: avisa que o formato pode ter mudado
    web.pesquisar("dólar hoje", abrir=lambda p, timeout: Resposta(b"<html><p>nada</p></html>"))
    raise AssertionError("devia levantar ErroPesquisa")
except web.ErroPesquisa as e:
    assert "formato" in str(e), e


# --- tempo (Open-Meteo) ---
GEO = {"results": [
    {"name": "Campinas", "latitude": 1, "longitude": 2, "admin1": "Goiás", "country": "Brasil", "country_code": "BR"},
    {"name": "Campinas", "latitude": -22.9, "longitude": -47.06, "admin1": "São Paulo", "country": "Brasil", "country_code": "BR"}]}
PREV = {"current": {"time": "2026-12-10T16:45", "temperature_2m": 27.6, "apparent_temperature": 29.2,
                    "relative_humidity_2m": 61, "weather_code": 80, "wind_speed_10m": 11.3},
        "daily": {"weather_code": [80, 3], "temperature_2m_max": [30.1, 28], "temperature_2m_min": [19.4, 18.2],
                  "precipitation_probability_max": [70, 20]}}
pedidos = []


def abrir_tempo(pedido, timeout):
    pedidos.append(pedido.full_url)
    if "geocoding" in pedido.full_url:
        return Resposta(json.dumps(GEO).encode())
    return Resposta(json.dumps(PREV).encode())


t = web.tempo("Campinas, SP", abrir=abrir_tempo)
assert "latitude=-22.9" in pedidos[1], pedidos  # "SP" escolheu a Campinas de São Paulo, não a de Goiás
assert "Campinas, São Paulo, Brasil" in t and "28°C" in t and "pancadas de chuva" in t, t
assert "Hoje: mínima 19°C, máxima 30°C" in t and "chance de chuva 70%" in t and "Amanhã" in t, t
pedidos.clear()
web.tempo("Campinas", abrir=abrir_tempo)
assert "latitude=1" in pedidos[1], pedidos  # sem estado: fica a primeira (a mais populosa, na ordem do serviço)
try:
    web.tempo("Xyzlândia", abrir=lambda p, timeout: Resposta(b"{}"))
    raise AssertionError("cidade inexistente devia falhar")
except web.ErroPesquisa as e:
    assert "não achei a cidade" in str(e), e

# --- cotação (AwesomeAPI) ---
COT = {"USDBRL": {"name": "Dólar Americano/Real Brasileiro", "bid": "5.4321", "pctChange": "0.35", "create_date": "2026-12-10 16:40:00"},
       "BTCBRL": {"name": "Bitcoin/Real Brasileiro", "bid": "612345.5", "pctChange": "-1.2", "create_date": "2026-12-10 16:41:00"}}


def abrir_cot(pedido, timeout):
    assert pedido.full_url.endswith("/json/last/USD-BRL,BTC-BRL"), pedido.full_url
    return Resposta(json.dumps(COT).encode())


c = web.cotacao("Dólar e bitcoin, xpto", abrir=abrir_cot)
assert "R$ 5,43 (compra)" in c and "+0,35%" in c, c
assert "R$ 612.346" in c and "-1,20%" in c, c
assert "Não reconheci: xpto" in c, c
assert web._codigo_moeda("dólares") == "USD" and web._codigo_moeda("gbp") == "GBP" and web._codigo_moeda("abacate") is None
try:
    web.cotacao("abacate", abrir=abrir_cot)
    raise AssertionError("moeda desconhecida devia falhar")
except web.ErroPesquisa as e:
    assert "não reconheci" in str(e), e
try:
    web.cotacao("dólar", abrir=abrir_cai)
    raise AssertionError("sem rede devia falhar")
except web.ErroPesquisa as e:
    assert "não deu para alcançar" in str(e), e

print("web ok")
