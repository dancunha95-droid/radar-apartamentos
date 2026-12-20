"""Ensaio (só imprime, não grava estado nem avisa): coberturas do ZAP (leitura completa por bairro) + QuintoAndar,
com a descrição lida pela API de detalhe, para ver quem tem piscina, ofurô ou jacuzzi no próprio apartamento."""
import collections
import json
import time

from imoveis import details, geo
from imoveis.common import Config
from imoveis.http import Http
from imoveis.sources import grupozap as gz, quintoandar as qa

cfg = Config.load()
http = Http(0.6, 1.2)
t0 = time.time()

zap = {}
for nb in cfg.query_neighborhoods:
    try:
        items = gz._fetch_api(http, cfg, "zap", "aluguel", nb, gz.PENTHOUSE_FILTER, gz.MAX_PENTHOUSES)
    except Exception as e:
        print(f"[zap coberturas {nb}] ERRO {str(e)[:200]}"); continue
    ls = [l for l in (gz.parse_listing(it, "zap", "aluguel") for it in items) if l and l.penthouse and cfg.matches(l)]
    for l in ls:
        zap.setdefault(l.key, l)
    print(f"[zap coberturas {nb}] {len(items)} lidas, {len(ls)} nos critérios de bairro/área/metragem")
print(f"ZAP: {len(zap)} coberturas únicas ({time.time() - t0:.0f} s)")

t1 = time.time()
try:
    quinto = [l for l in qa.fetch(http, cfg) if cfg.matches(l)]
except Exception as e:
    quinto = []
    print("[quintoandar] ERRO", str(e)[:300])
print(f"QuintoAndar: {len(quinto)} nos critérios, {sum(l.pool == 'apto' for l in quinto)} com piscina privativa, "
      f"{sum(bool(l.penthouse) for l in quinto)} coberturas ({time.time() - t1:.0f} s)")
print("QuintoAndar por bairro:", collections.Counter(l.neighborhood for l in quinto).most_common(12))

poly = cfg.area_polygon
inside = lambda l: bool(l.lat and l.lon and geo.inside(l.lat, l.lon, poly))
todo = sorted(zap.values(), key=lambda l: (not inside(l), l.ref_price or 0))[:400]
hd = Http(0.5, 1.0)
t2 = time.time()
status = collections.Counter()
found = []
for l in todo:
    text = details.fetch_description(hd, l)
    status["sem resposta" if text is None else "vazia" if not text else "ok"] += 1
    w = details.water(text, True) if text else []
    if w:
        found.append((l, " · ".join(w), text))
print(f"Descrições: {dict(status)} em {time.time() - t2:.0f} s ({len(todo)} coberturas)")
found += [(l, "piscina privativa", "") for l in quinto if l.pool == "apto"]


def passes(l):
    return ((l.area or 0) >= cfg.alert_min_area and (l.bedrooms is None or l.bedrooms >= cfg.alert_min_bedrooms)
            and (not cfg.require_furnished or l.furnished is True) and (not cfg.require_ac or l.air_conditioning is True)
            and inside(l) and cfg.in_budget(l))


print(f"\n=== {len(found)} com água no apartamento ===")
for l, w, text in sorted(found, key=lambda x: (not passes(x[0]), not inside(x[0]), x[0].ref_price or 0)):
    snip = ""
    for m in details.WATER.finditer(text):
        snip = text[max(0, m.start() - 70): m.end() + 70].replace("\n", " ")
        break
    print("AGUA\t" + json.dumps({"passa_tudo": passes(l), "na_area": inside(l), "agua": w, "fonte": l.source, "bairro": l.neighborhood,
                                  "end": l.address, "area": l.area, "q": l.bedrooms, "total": l.ref_price, "mob": bool(l.furnished),
                                  "ar": bool(l.air_conditioning), "cob": bool(l.penthouse), "trecho": snip, "url": l.url}, ensure_ascii=False))
print(f"Tempo total: {time.time() - t0:.0f} s")
