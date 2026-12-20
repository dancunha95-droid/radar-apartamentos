"""Sondagem (só imprime): a descrição dos anúncios do ZAP diz se piscina, ofurô ou jacuzzi são do apartamento?

1. Lê os aluguéis do ZAP em Itaim Bibi, Vila Nova Conceição e Jardim Paulista (mesma API do coletor) e imprime as
   coordenadas dos dois primeiros, para desenhar a área de interesse.
2. Abre a página de uma amostra (coberturas, anúncios com código de spa/hidro/ofurô e alguns comuns) e imprime o
   status HTTP e os trechos da descrição que falam de água.
"""
import collections
import json
import random
import re

from imoveis import details
from imoveis.common import Config
from imoveis.http import Http
from imoveis.sources import grupozap as gz

cfg = Config.load()
http = Http(0.6, 1.2)
random.seed(7)

BAIRROS = {"Itaim Bibi": 1200, "Vila Nova Conceição": 1200, "Jardim Paulista": 720}
CODES = {"WHIRLPOOL", "SPA", "HOT_TUB", "BATHTUB"}
WORDS = re.compile(r"ofur[oô]|jacuzz?i|hidro\w*|\bspa\b|piscinas?|banheira|deck|sol[aá]rium|rooftop", re.I)

site = gz.SITES["zap"]
headers = {"x-domain": site["domain"], "Origin": site["site"], "Referer": site["site"] + "/", "Accept": "application/json"}
rows, types = [], collections.Counter()
for nb, limit in BAIRROS.items():
    off = n = 0
    total = None
    while off < limit:
        try:
            data = gz._get_page(http, "zap", lambda rung, size, sort: gz._api_params(cfg, "aluguel", nb, off, rung, size, sort), headers)
        except Exception as e:
            print(f"[zap {nb}] ERRO {str(e)[:160]}"); break
        search = data.get("search") or {}
        page = (search.get("result") or {}).get("listings") or []
        total = search.get("totalCount")
        for it in page:
            lst = it.get("listing", it)
            l = gz.parse_listing(it, "zap", "aluguel")
            if not l:
                continue
            n += 1
            ut = set(lst.get("unitTypes") or [])
            types.update(ut)
            am = set(lst.get("amenities") or [])
            rows.append({"l": l, "nb": nb, "types": sorted(ut), "codes": sorted(am & CODES), "pool": bool(am & gz.POOL_CODES),
                         "cob": "PENTHOUSE" in ut or "cobertura" in l.url.lower()})
            if nb != "Jardim Paulista" and l.lat and l.lon:
                print(f"COORD\t{l.neighborhood}\t{l.lat:.5f}\t{l.lon:.5f}\t{int(l.geo_approx)}")
        off += len(page)
        if not page or off >= (total or 0):
            break
    print(f"[zap {nb}] {n} lidos de {total} (≥ {cfg.min_area:.0f} m²)")

print("unitTypes:", types.most_common())
print("coberturas:", sum(r["cob"] for r in rows), "| com código de água:", sum(bool(r["codes"]) for r in rows),
      "| cobertura sem PENTHOUSE:", sum(r["cob"] and "PENTHOUSE" not in r["types"] for r in rows))

cob = [r for r in rows if r["cob"]]
cod = [r for r in rows if r["codes"] and not r["cob"]]
rest = [r for r in rows if not r["codes"] and not r["cob"]]
sample = random.sample(cob, min(45, len(cob))) + random.sample(cod, min(15, len(cod))) + random.sample(rest, min(10, len(rest)))
status = collections.Counter()
hd = Http(1.0, 2.0)
for r in sample:
    l = r["l"]
    try:
        resp = hd.get(l.url, retries=1, timeout=20)
        code, html = resp.status_code, resp.text
    except Exception as e:
        code, html = f"erro {type(e).__name__}", ""
    status[code] += 1
    ds = details.descriptions(html) if code == 200 else []
    text = "\n".join(ds[:3])
    snips = []
    for m in WORDS.finditer(text):
        s = text[max(0, m.start() - 110): m.end() + 110].replace("\n", " ⏎ ")
        if not any(s[:60] in x for x in snips):
            snips.append(s)
    print("DESC\t" + json.dumps({"id": l.id, "http": code, "n_desc": len(ds), "len": len(text), "cob": r["cob"], "tipos": r["types"],
                                  "codes": r["codes"], "pool": r["pool"], "area": l.area, "total": l.total_monthly, "nb": l.neighborhood,
                                  "trechos": snips[:8], "url": l.url}, ensure_ascii=False))
print("Páginas de anúncio (HTTP):", dict(status))
