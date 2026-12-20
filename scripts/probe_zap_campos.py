"""Sondagem (só imprime): a API de busca do ZAP/Viva Real devolve a descrição se pedida em includeFields?
E aceita filtrar só coberturas (PENTHOUSE)? Evitaria abrir a página de cada anúncio (403 em metade das vezes)."""
import collections
import json

from imoveis.common import Config
from imoveis.http import Http
from imoveis.sources import grupozap as gz

cfg = Config.load()
http = Http(0.8, 1.5)
NB = "Itaim Bibi"

LISTING = ("id,title,description,amenities,unitTypes,unitSubTypes,usableAreas,totalAreas,pricingInfos,address,bedrooms,"
           "parkingSpaces,unitFloor,externalId")
INCLUDES = {
    "curto": f"search(result(listings(listing({LISTING}),link)),totalCount)",
    "com_page": f"search(result(listings(listing({LISTING}),link)),totalCount),page",
    "so_descricao": "search(result(listings(listing(id,description))),totalCount)",
}
FILTERS = {
    "subtipo": {"unitTypes": "APARTMENT", "unitSubTypes": "PENTHOUSE"},
    "tipo": {"unitTypes": "PENTHOUSE"},
    "v3": {"unitTypes": "APARTMENT", "unitSubTypes": "PENTHOUSE", "unitTypesV3": "PENTHOUSE", "usageTypes": "RESIDENTIAL"},
    "so_v3": {"unitTypesV3": "PENTHOUSE"},
}


def show(tag, r):
    print(f"\n[{tag}] HTTP {r.status_code}")
    if r.status_code != 200:
        print("   ", r.text[:300].replace("\n", " ")); return None
    try:
        data = r.json()
    except Exception:
        print("    não é JSON:", r.text[:200]); return None
    search = data.get("search") or {}
    page = (search.get("result") or {}).get("listings") or []
    print("    totalCount:", search.get("totalCount"), "| itens:", len(page))
    types = collections.Counter(t for it in page for t in (it.get("listing", it).get("unitTypes") or []))
    desc = [len(it.get("listing", it).get("description") or "") for it in page]
    print("    unitTypes:", dict(types), "| com descrição:", sum(1 for d in desc if d), "| tamanhos:", desc[:8])
    if page:
        lst = page[0].get("listing", page[0])
        print("    campos:", sorted(lst.keys()))
        print("    descrição[0]:", json.dumps((lst.get("description") or "")[:300], ensure_ascii=False))
    return page


for portal in ("zap", "vivareal"):
    site = gz.SITES[portal]
    headers = {"x-domain": site["domain"], "Origin": site["site"], "Referer": site["site"] + "/", "Accept": "application/json"}
    try:
        gz._get_page(http, portal, lambda rung, size, sort: gz._api_params(cfg, "aluguel", NB, 0, rung, size, sort), headers)
    except Exception as e:
        print(f"[{portal}] busca padrão falhou: {str(e)[:200]}"); continue
    rung, size = gz._working_rung[(portal, NB)], gz._page_size[portal]
    sort = gz.SORTS[gz._sort[portal]]
    base = gz._api_params(cfg, "aluguel", NB, 0, rung, size, sort)
    print(f"\n===== {portal}: degrau={gz.PARAM_LADDER[rung][0]} size={size} sort={sort}")
    page = show(f"{portal} padrão", http.get(site["api"], params=base, headers=headers))
    for name, inc in INCLUDES.items():
        show(f"{portal} includeFields={name}", http.get(site["api"], params={**base, "includeFields": inc}, headers=headers))
    for name, extra in FILTERS.items():
        show(f"{portal} filtro={name}", http.get(site["api"], params={**base, **extra}, headers=headers))
        show(f"{portal} filtro={name} + descrição", http.get(site["api"], params={**base, **extra, "includeFields": INCLUDES["curto"]}, headers=headers))
    if page:
        lid = page[0].get("listing", page[0]).get("id")
        for url in (f"{site['api']}/{lid}", f"{site['api'].replace('/v2/listings', '')}/v2/listing/{lid}"):
            try:
                r = http.get(url, params={"includeFields": "listing(id,description,amenities)"}, headers=headers, retries=1)
                print(f"\n[{portal} detalhe {url}] HTTP {r.status_code}: {r.text[:300]!r}")
            except Exception as e:
                print(f"\n[{portal} detalhe {url}] erro {e}")
