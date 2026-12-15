"""Lee los medios y guarda noticias.json. Solo usa la biblioteca estándar."""
import json, re, html, urllib.request, urllib.robotparser
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

MEDIOS = {  # Para agregar un medio, añade una línea
    "Los Tiempos": "https://www.lostiempos.com",
    "Opinión": "https://www.opinion.com.bo",
    "El Deber": "https://eldeber.com.bo",
    "La Razón": "https://www.la-razon.com",
    "Unitel": "https://unitel.bo",
    "ABI": "https://abi.bo",
    "eju.tv": "https://eju.tv",
    "Erbol": "https://erbol.com.bo",
    "Oxígeno": "https://oxigeno.bo",
    "Otro Kanal": "https://otrokanal.com",
    "Infobae": "https://www.infobae.com",
}
AGENTE = "LectorNoticiasPersonal/1.0"
BOLIVIA = timezone(timedelta(hours=-4))
AHORA = datetime.now(timezone.utc)
reglas = {}

def bajar(url):
    pedido = urllib.request.Request(url, headers={"User-Agent": AGENTE})
    with urllib.request.urlopen(pedido, timeout=20) as r:
        return r.read(3_000_000), r.geturl()

def permitido(url):
    base = "{0.scheme}://{0.netloc}".format(urlparse(url))
    if base not in reglas:
        rp = urllib.robotparser.RobotFileParser()
        try:
            rp.parse(bajar(base + "/robots.txt")[0].decode("utf-8", "ignore").splitlines())
        except Exception:
            rp.parse([])
        reglas[base] = rp
    return reglas[base].can_fetch(AGENTE, url)

def limpiar(texto, largo=450):
    t = html.unescape(re.sub(r"<[^>]+>", " ", texto or ""))
    t = " ".join(t.split())
    return t if len(t) <= largo else t[:largo].rsplit(" ", 1)[0] + "…"

def fecha(texto):
    for leer in (parsedate_to_datetime, lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))):
        try:
            d = leer(texto.strip())
            d = d if d.tzinfo else d.replace(tzinfo=BOLIVIA)
            return min(d, AHORA).astimezone(timezone.utc).isoformat()
        except Exception:
            pass
    return AHORA.isoformat()

class Pagina(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta, self.enlaces, self.feeds, self.actual = {}, [], [], None
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            clave = a.get("property") or a.get("name")
            if clave: self.meta[clave] = a.get("content") or ""
        elif tag == "link" and "rss" in (a.get("type") or "") and a.get("href"):
            self.feeds.append(a["href"])
        elif tag == "a" and a.get("href"):
            self.actual = [a["href"], ""]
    def handle_data(self, data):
        if self.actual: self.actual[1] += data
    def handle_endtag(self, tag):
        if tag == "a" and self.actual:
            self.enlaces.append(self.actual)
            self.actual = None

def analizar(url):
    cuerpo, final = bajar(url)
    p = Pagina()
    p.feed(cuerpo.decode("utf-8", "replace"))
    return p, final

def leer_rss(url):
    raiz = ET.fromstring(bajar(url)[0].strip())
    salida = []
    for it in raiz.iter("item"):
        enlace = (it.findtext("link") or "").strip()
        titulo = limpiar(it.findtext("title"), 220)
        if enlace.startswith("http") and titulo:
            salida.append({"url": enlace, "titulo": titulo,
                           "resumen": limpiar(it.findtext("description")),
                           "fecha": fecha(it.findtext("pubDate") or "")})
    return salida[:25]

def recoger(inicio, anteriores):
    portada, final = analizar(inicio)
    for feed in portada.feeds[:3] + ["/feed", "/rss", "/arc/outboundfeeds/rss/"]:
        url = urljoin(final, feed)
        try:
            if permitido(url):
                items = leer_rss(url)
                # Descarta canales abandonados
                limite = (AHORA - timedelta(days=3)).isoformat()
                if any(i["fecha"] > limite for i in items):
                    return items
        except Exception:
            pass
    # Sin RSS: toma los enlaces de la portada
    dominio = urlparse(final).netloc.removeprefix("www.")
    salida, vistos = [], set()
    for href, texto in portada.enlaces:
        url = urljoin(final, href).split("#")[0]
        u = urlparse(url)
        if (url in vistos or not u.netloc.endswith(dominio) or u.path.count("-") < 3
                or len(limpiar(texto)) < 30 or not permitido(url)):
            continue
        vistos.add(url)
        if url in anteriores:
            salida.append(anteriores[url])
        else:
            try:
                p, _ = analizar(url)
                salida.append({"url": url,
                    "titulo": limpiar(p.meta.get("og:title") or texto, 220),
                    "resumen": limpiar(p.meta.get("og:description") or p.meta.get("description")),
                    "fecha": fecha(p.meta.get("article:published_time", ""))})
            except Exception:
                pass
        if len(salida) >= 20: break
    return salida

def main():
    try:
        with open("noticias.json", encoding="utf-8") as f:
            noticias = {n["url"]: n for n in json.load(f)["noticias"]}
    except Exception:
        noticias = {}
    estado = {}
    for medio, inicio in MEDIOS.items():
        try:
            items = recoger(inicio, noticias) if permitido(inicio) else []
            for n in items:
                previa = noticias.get(n["url"])
                noticias[n["url"]] = {**n, "medio": medio,
                                      "fecha": previa["fecha"] if previa else n["fecha"]}
            estado[medio] = len(items)
        except Exception as e:
            estado[medio] = 0
            print(medio, "falló:", e)
        print(medio, estado[medio])
    limite = (AHORA - timedelta(days=3)).isoformat()
    lista = sorted((n for n in noticias.values() if n["fecha"] > limite),
                   key=lambda n: n["fecha"], reverse=True)[:500]
    with open("noticias.json", "w", encoding="utf-8") as f:
        json.dump({"actualizado": AHORA.isoformat(), "estado": estado,
                   "noticias": lista}, f, ensure_ascii=False, indent=1)

main()
