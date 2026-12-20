import json

import pytest

from imoveis import __main__ as app
from imoveis.common import Config, Listing, to_float
from imoveis.sources import grupozap, quintoandar, zuk


@pytest.fixture
def cfg():
    return Config(neighborhoods=["Vila Nova Conceição", "Itaim Bibi"], min_area=100)


def test_to_float():
    assert to_float("R$ 2.500.000") == 2500000
    assert to_float("1.234,56") == 1234.56
    assert to_float("120") == 120
    assert to_float("135.5") == 135.5
    assert to_float(None) is None


ZAP_ITEM = {
    "listing": {
        "id": "2712345678",
        "title": "Apartamento com 3 quartos",
        "unitTypes": ["APARTMENT"],
        "usableAreas": [180],
        "pricingInfos": [
            {"businessType": "SALE", "price": "4500000", "monthlyCondoFee": "3200", "yearlyIptu": "12000"},
            {"businessType": "RENTAL", "price": "18000", "monthlyCondoFee": "3200",
             "rentalInfo": {"monthlyRentalTotalPrice": "22000"}},
        ],
        "address": {"neighborhood": "Vila Nova Conceição", "street": "Rua Afonso Braz", "streetNumber": "100"},
        "bedrooms": [3],
        "parkingSpaces": [3],
    },
    "link": {"href": "/imovel/venda-apartamento-3-quartos-vila-nova-conceicao-id-2712345678/"},
}


def test_grupozap_sale_and_rent(cfg):
    sale = grupozap.parse_listing(ZAP_ITEM, "zap", "venda")
    assert sale.price == 4500000 and sale.area == 180 and sale.bedrooms == 3
    assert sale.url.startswith("https://www.zapimoveis.com.br/imovel/")
    assert cfg.matches(sale)
    rent = grupozap.parse_listing(ZAP_ITEM, "vivareal", "aluguel")
    assert rent.total_monthly == 22000 and rent.url.startswith("https://www.vivareal.com.br/")
    assert sale.key != rent.key


def test_grupozap_filters(cfg):
    small = json.loads(json.dumps(ZAP_ITEM))
    small["listing"]["usableAreas"] = [80]
    assert not cfg.matches(grupozap.parse_listing(small, "zap", "venda"))
    other = json.loads(json.dumps(ZAP_ITEM))
    other["listing"]["address"]["neighborhood"] = "Moema"
    assert not cfg.matches(grupozap.parse_listing(other, "zap", "venda"))
    house = json.loads(json.dumps(ZAP_ITEM))
    house["listing"]["unitTypes"] = ["HOME"]
    assert grupozap.parse_listing(house, "zap", "venda") is None


def test_quintoandar(cfg):
    h = {"id": 893456789, "area": 140, "rent": 15000, "totalCost": 19500, "type": "Apartamento",
         "address": "Rua Tabapuã", "neighbourhood": "Itaim Bibi", "bedrooms": 3, "parkingSpots": 2,
         "forRent": True, "forSale": True, "salePrice": 3900000}
    rent = quintoandar.parse_house(h, "aluguel")
    assert rent.total_monthly == 19500 and rent.url == "https://www.quintoandar.com.br/imovel/893456789"
    assert cfg.matches(rent)
    sale = quintoandar.parse_house(h, "venda")
    assert sale.price == 3900000 and sale.url.endswith("/comprar")
    assert quintoandar.parse_house({**h, "type": "Casa"}, "aluguel") is None


ZUK_LIST = """
<a href="https://www.portalzuk.com.br/imovel/sp/sao-paulo/itaim-bibi/rua-joaquim-floriano-500/31234-198765">x</a>
<a href="/imovel/sp/sao-paulo/vila-nova-conceicao/rua-domingos-leme-300/31555-200001">y</a>
<a href="/imovel/sp/sao-paulo/moema/rua-x-1/31000-100000">z</a>
"""

ZUK_DETAIL = """<html><head><meta property="og:title" content="Apartamento 152 m² - Itaim Bibi"></head>
<body><h1>Apartamento</h1><p>Área útil: 152,30 m²</p><p>Área total 260,00 m²</p>
<p>1º Leilão 20/11/2026 às 10:00 Lance mínimo: R$ 3.200.000,00</p>
<p>2º Leilão 27/11/2026 às 10:00 Lance mínimo: R$ 1.920.000,00</p></body></html>"""


def test_zuk(cfg):
    links = zuk.extract_links(ZUK_LIST, cfg)
    assert set(links) == {"31234-198765", "31555-200001"}
    l = zuk.parse_detail(ZUK_DETAIL, links["31234-198765"], "31234-198765", "itaim-bibi", cfg)
    assert l.area == 152.3 and l.price == 1920000 and l.neighborhood == "Itaim Bibi"   # menor lance por vir (2º leilão)
    assert l.rounds[0]["date"] == "2026-11-20" and "1º leilão 2026-11-20" in l.extra and cfg.matches(l)
    casa = ZUK_DETAIL.replace("Apartamento", "Casa")
    assert zuk.parse_detail(casa, "u", "1", "itaim-bibi", cfg) is None


def test_full_cycle(tmp_path, monkeypatch, cfg):
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, items)))

    a = Listing("zap", "1", "https://z/1", "venda", neighborhood="Itaim Bibi", area=120, price=3_000_000)
    b = Listing("zap", "2", "https://z/2", "venda", neighborhood="Itaim Bibi", area=130, price=2_000_000)
    batches = iter([{"zap": [a]}, {"zap": [a, b]}, {"zap": [Listing(**{**a.to_dict(), "price": 2_800_000}), b]}])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))

    app.run()  # carga inicial: só aviso de ativação
    assert len(sent) == 1 and "ativado" in sent[0][0]
    app.run()  # b é novo
    assert "novo" in sent[1][0] and "https://z/2" in sent[1][1][0][0]
    app.run()  # a caiu de preço 6,7%
    assert "baixaram" in sent[2][0]
    assert "Itaim Bibi" in (tmp_path / "ANUNCIOS.md").read_text()
    data = json.loads((tmp_path / "dados.json").read_text())
    rows = {r["id"]: r for r in data["listings"]}
    assert rows["1"]["initial"] and not rows["2"]["initial"]
    assert [p for _, p in rows["1"]["hist"]] == [3_000_000, 2_800_000]
    assert rows["1"]["active"] and rows["1"]["ppm2"] == round(2_800_000 / 120, 2)
    assert data["history"][-1]["groups"]["venda|Itaim Bibi"]["n"] == 2


def test_whatsapp_callmebot(monkeypatch):
    from imoveis import notify
    monkeypatch.setenv("CALLMEBOT_PHONE", "+5511999998888")
    monkeypatch.setenv("CALLMEBOT_APIKEY", "123456")
    for var in ("TELEGRAM_BOT_TOKEN", "NTFY_TOPIC", "SMTP_USER"):
        monkeypatch.delenv(var, raising=False)
    calls = []

    class Resp:
        status_code, text = 200, "Message queued."

    monkeypatch.setattr(notify.Http, "get", lambda self, url, **kw: calls.append(kw["params"]) or Resp())
    monkeypatch.setattr(notify.Http, "_wait", lambda self: None)
    l = Listing("zap", "1", "https://z/1", "venda", neighborhood="Itaim Bibi", area=120, price=3_000_000)
    n = notify.Notifier()
    assert n.configured
    n.send("🏠 1 anúncio novo", [notify.describe(l)])
    assert len(calls) == 1
    assert calls[0]["phone"] == "+5511999998888" and calls[0]["apikey"] == "123456"
    assert "*🏠 1 anúncio novo*" in calls[0]["text"] and "https://z/1" in calls[0]["text"]
    # muitos anúncios: mensagens curtas (o CallMeBot corta as longas), quebradas entre anúncios, no máximo 9
    calls.clear()
    item = notify.describe(l)
    n.send("muitos", [item] * 200)
    assert len(calls) == 9 and "mais" in calls[-1]["text"]
    assert all(len(c["text"]) <= notify.Notifier.WA_MAX for c in calls)
    assert all(c["text"].count("https://z/1") * len(item[0]) <= len(c["text"]) for c in calls)   # anúncios inteiros
    assert not any(c["text"].startswith("\n") for c in calls)


def test_plausibility(cfg):
    typo = Listing("quintoandar", "1", "u", "venda", neighborhood="Itaim Bibi", area=3000, price=5_800_000)
    assert not cfg.matches(typo)
    cheap = Listing("quintoandar", "2", "u", "venda", neighborhood="Itaim Bibi", area=150, price=150_000)
    assert not cfg.matches(cheap)
    ok = Listing("quintoandar", "3", "u", "aluguel", neighborhood="Itaim Bibi", area=120, price=None, total_monthly=9959)
    assert cfg.matches(ok)
    from imoveis.notify import describe
    text = describe(Listing("quintoandar", "4", "u", "aluguel", neighborhood="Itaim Bibi", area=108,
                            total_monthly=13941, bedrooms=1, parking=1))[0]
    assert "Aluguel ?" not in text and "1 quarto ·" in text and "1 vaga" in text


def test_budget_alerts(tmp_path, monkeypatch):
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=100, max_sale=2_250_000, max_rent=10_000)
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, items)))

    def L(id_, business, price=None, total=None):
        return Listing("zap", id_, f"https://z/{id_}", business, neighborhood="Itaim Bibi", area=120,
                       price=price, total_monthly=total)

    base = [L("1", "venda", 2_000_000)]
    batches = iter([
        {"zap": base},
        {"zap": base + [L("2", "venda", 3_000_000), L("3", "aluguel", 7_000, 9_500), L("4", "aluguel", 9_000, 12_000)]},
        {"zap": base + [L("2", "venda", 2_200_000), L("3", "aluguel", 7_000, 9_500), L("4", "aluguel", 9_000, 12_000)]},
    ])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run(); sent.clear()
    app.run()  # 2 (R$ 3 mi) e 4 (R$ 12 mil/mês) estão acima do orçamento: só 3 avisa
    assert len(sent) == 1 and [t for t, _ in sent[0][1]][0].endswith("https://z/3")
    sent.clear()
    app.run()  # 2 baixou para R$ 2,2 mi e entrou no orçamento
    assert len(sent) == 1 and "entrou no seu orçamento" in sent[0][1][0][0]
    rows = {r["id"]: r for r in json.loads((tmp_path / "dados.json").read_text())["listings"]}
    assert rows["2"]["in_budget"] and not rows["4"]["in_budget"]
    assert "https://z/4" not in (tmp_path / "ANUNCIOS.md").read_text()


def test_quintoandar_rent_from_total():
    h = {"id": 1, "area": 120, "totalCost": 12500, "iptuPlusCondominium": 2500, "type": "Apartamento",
         "neighbourhood": "Itaim Bibi"}
    l = quintoandar.parse_house(h, "aluguel")
    assert l.price == 10000 and l.total_monthly == 12500


def test_grupozap_param_ladder(cfg, monkeypatch):
    """Se a API recusar os parâmetros (400), recua para um conjunto mais simples e lembra dele."""
    grupozap._working_rung.clear(); grupozap._page_size.clear(); grupozap._sort.clear()
    calls = []

    class R:
        def __init__(self, code, body):
            self.status_code, self._body = code, body
            self.text = json.dumps(body)

        def json(self):
            return self._body

    class FakeHttp:
        def get(self, url, params=None, headers=None):
            calls.append(params.copy())
            if "addressZone" in params:
                return R(400, {"err": "bad"})
            return R(200, {"search": {"totalCount": 1, "result": {"listings": [ZAP_ITEM]}}})

    items = grupozap._fetch_api(FakeHttp(), cfg, "zap", "venda", "Itaim Bibi")
    # tenta as ordenações com todos os filtros, depois simplifica voltando à ordenação preferida
    assert [("addressZone" in c, c.get("sort")) for c in calls] == [
        (True, "createdAt DESC"), (True, "updatedAt DESC"), (True, None), (False, "createdAt DESC")]
    assert len(items) == 1 and calls[3]["usableAreasMin"] == 100 and calls[3]["unitTypes"] == "APARTMENT"
    calls.clear()
    grupozap._fetch_api(FakeHttp(), cfg, "zap", "aluguel", "Itaim Bibi")
    assert len(calls) == 1  # já começa pelo conjunto que funcionou


def test_quintoandar_real_fields(cfg):
    """Formato observado no site em 11/10/2026."""
    h = {"id": "893060793", "rentPrice": 7500, "area": 168, "bedrooms": 3, "totalCost": 11414,
         "forSale": True, "forRent": False, "salePrice": 3098560, "parkingSpots": 2, "condoIptu": 3624,
         "address": {"address": "Rua Tapinas", "city": "São Paulo"}, "regionName": "Itaim Bibi",
         "neighbourhood": "Itaim Bibi", "type": "Apartamento"}
    sale = quintoandar.parse_house(h, "venda")
    assert sale.price == 3098560 and sale.address == "Rua Tapinas" and sale.condo == 3624
    assert quintoandar.parse_house(h, "aluguel") is None  # forRent False
    rent = quintoandar.parse_house({**h, "forRent": True, "salePrice": 0}, "aluguel")
    assert rent.price == 7500 and rent.total_monthly == 11414
    assert quintoandar.parse_house({**h, "salePrice": 0}, "venda") is None


def test_vivareal_dedup(monkeypatch, cfg):
    a = Listing("zap", "1", "u", "venda", neighborhood="Itaim Bibi", area=120, price=2_000_000)
    b = Listing("vivareal", "1", "u", "venda", neighborhood="Itaim Bibi", area=120, price=2_000_000)
    c = Listing("vivareal", "2", "u", "venda", neighborhood="Itaim Bibi", area=130, price=2_100_000)
    monkeypatch.setattr(grupozap, "fetch", lambda http, cfg, src: [a] if src == "zap" else [b, c])
    monkeypatch.setattr(quintoandar, "fetch", lambda http, cfg: [])
    monkeypatch.setattr(zuk, "fetch", lambda *a, **k: [])
    from imoveis.sources import caixa, mega
    monkeypatch.setattr(mega, "fetch", lambda *a, **k: [])
    monkeypatch.setattr(caixa, "fetch", lambda *a, **k: [])
    results, errors = app.collect(cfg, {"seen": {}, "zuk_rejected": []})
    assert [l.id for l in results["vivareal"]] == ["2"]


def test_grupozap_page_size_fallback(cfg):
    """Mensagem real da API: 'Size is above acceptable limit' → reduz a página, mantém os filtros."""
    grupozap._working_rung.clear(); grupozap._page_size.clear(); grupozap._sort.clear()
    sizes = []

    class R:
        def __init__(self, code, body):
            self.status_code, self._body, self.text = code, body, json.dumps(body)

        def json(self):
            return self._body

    class FakeHttp:
        def get(self, url, params=None, headers=None):
            sizes.append((params["size"], "addressZone" in params))
            if params["size"] > 15:
                return R(400, {"err": "{ details: { message: 'Size is above acceptable limit' } }"})
            return R(200, {"search": {"totalCount": 1, "result": {"listings": [ZAP_ITEM]}}})

    assert len(grupozap._fetch_api(FakeHttp(), cfg, "zap", "venda", "Itaim Bibi")) == 1
    assert sizes == [(24, True), (15, True)]


class _R:
    def __init__(self, code, text):
        self.status_code, self.text = code, text

    def json(self):
        return json.loads(self.text)


def test_quintoandar_keeps_partial_on_pagination_limit(cfg):
    """Mensagem real: 'Pagination exceeds the maximum limit' — mantém o que já veio."""
    class FakeHttp:
        def post(self, url, json=None, headers=None):
            off = json["pagination"]["offset"]
            if off >= 72:
                return _R(400, '{"code":400,"message":"Validation failed: [searchCriteria.pagination: '
                               'Pagination exceeds the maximum limit]"}')
            hits = [{"_source": {"id": off + i, "area": 120}} for i in range(36)]
            return _R(200, __import__("json").dumps({"hits": {"hits": hits, "total": {"value": 5000}}}))

    houses = quintoandar._fetch_api(FakeHttp(), cfg, "venda")
    assert len(houses) == 72 * len(cfg.neighborhoods)


def test_zuk_load_more(cfg):
    """A listagem traz 30 lotes; o resto vem do "Carregar mais" (POST na rota carrega.mais com o token da página)."""
    page1 = ('<input type="hidden" name="_token" value="tok123"><script>var Ziggy={"routes":{"carrega.mais":{"uri":"carrega-mais"}}}'
             '</script><div class="card_lotes_div" data-parceiro="0"><a href="/imovel/sp/sao-paulo/moema/rua-a-1/1-1">x</a></div>')
    more = '<div class="card_lotes_div" data-parceiro="0"><a href="/imovel/sp/sao-paulo/itaim-bibi/rua-b-2/2-2">y</a></div>'
    detail = ('<meta property="og:title" content="Apartamento 120 m²"><p>Área útil: 120 m²</p>'
              '<p>Lance mínimo: 1º Leilão 20/11/26 às 10h00 R$ 1.500.000,00 2º Leilão 10/12/26 às 10h00 R$ 900.000,00</p>'
              '<p>Imóvel desocupado</p>')
    posts = []

    class FakeHttp:
        def get(self, url, **kw):
            if "/imovel/" in url:
                return _R(200, detail)
            if "robots" in url or "sitemap" in url:
                return _R(404, "")
            return _R(200, page1)

        def post(self, url, data=None, **kw):
            posts.append((url, data))
            return _R(200, more if len(posts) == 1 else more)   # 2ª chamada não traz nada novo: para

    found = zuk.fetch(FakeHttp(), cfg, set(), set())
    assert posts[0][0].endswith("/carrega-mais") and posts[0][1]["_token"] == "tok123" and posts[0][1]["limit"] == 1
    assert len(posts) == 2
    assert [l.id for l in found] == ["2-2"] and found[0].neighborhood == "Itaim Bibi"
    l = found[0]
    assert l.occupied is False and [r["bid"] for r in l.rounds] == [1_500_000, 900_000] and l.price == 900_000


def test_new_neighborhood_is_initial_load(tmp_path, monkeypatch):
    """Bairro incluído depois: anúncios dele entram como carga inicial, sem aviso; os seguintes avisam."""
    cfg = Config(neighborhoods=["Itaim Bibi", "Jardim Paulista"], min_area=100)
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    (tmp_path / "state.json").write_text(json.dumps({"seen": {}, "initialized": ["zap"], "initialized_nbs": {"zap": ["itaim bibi"]}}))
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, items)))

    def L(i, nb):
        return Listing("zap", i, f"https://z/{i}", "venda", neighborhood=nb, area=120, price=2_000_000)

    batches = iter([{"zap": [L("1", "Itaim Bibi"), L("2", "Jardim Paulista")]},
                    {"zap": [L("1", "Itaim Bibi"), L("2", "Jardim Paulista"), L("3", "Jardim Paulista")]}])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run()
    news = [t for subj, items in sent if "novo" in subj for t, _ in items]
    assert news and all("https://z/2" not in t for t in news) and any("https://z/1" in t for t in news)
    st = json.loads((tmp_path / "state.json").read_text())
    assert st["seen"]["zap:venda:2"]["initial"] and "jardim paulista" in st["initialized_nbs"]["zap"]
    sent.clear(); app.run()
    news = [t for subj, items in sent if "novo" in subj for t, _ in items]
    assert len(news) == 1 and "https://z/3" in news[0]


def test_grupozap_zero_results_drops_zone(cfg):
    """Zona/locationId fixos podem não bater com o bairro: 0 resultados -> tenta sem eles."""
    grupozap._working_rung.clear(); grupozap._page_size.clear(); grupozap._sort.clear()
    calls = []

    class FakeHttp:
        def get(self, url, params=None, headers=None):
            calls.append("addressZone" in params)
            body = {"search": {"totalCount": 0, "result": {"listings": []}}} if "addressZone" in params else \
                   {"search": {"totalCount": 1, "result": {"listings": [ZAP_ITEM]}}}
            return _R(200, json.dumps(body))

    assert len(grupozap._fetch_api(FakeHttp(), cfg, "zap", "venda", "Jardim Paulista")) == 1
    assert calls == [True, False]
    calls.clear()
    grupozap._fetch_api(FakeHttp(), cfg, "zap", "venda", "Itaim Bibi")
    assert calls[0] is True   # memória é por bairro: outro bairro volta a tentar com zona


def test_quintoandar_tiles_large_neighborhood():
    """Jardim Paulista é dividido em faixas; cada uma é paginada; ids repetidos viram um anúncio só."""
    cfg3 = Config(neighborhoods=["Jardim Paulista"], min_area=100)
    seen_vps = []

    class FakeHttp:
        def post(self, url, json=None, headers=None):
            vp = json["filters"]["location"]["viewport"]; seen_vps.append(vp["west"])
            hits = [{"_source": {"id": 1, "area": 120, "salePrice": 2_000_000, "type": "Apartamento", "neighbourhood": "Jardim Paulista"}}]
            return _R(200, __import__("json").dumps({"hits": {"hits": hits, "total": {"value": 1}}}))

    houses = quintoandar._fetch_api(FakeHttp(), cfg3, "venda")
    assert len(set(seen_vps)) == 3 and len(houses) == 3
    assert len([l for l in quintoandar.fetch(FakeHttp(), cfg3) if l.business == "venda"]) == 1


def test_focus_parse_latest_snapshot():
    from imoveis import macro
    rows = [
        {"Indicador": "Selic", "Data": "2026-10-24", "DataReferencia": "2026", "Mediana": 15.0, "numeroRespondentes": 80},
        {"Indicador": "Selic", "Data": "2026-10-31", "DataReferencia": "2026", "Mediana": 15.0, "numeroRespondentes": 90},
        {"Indicador": "Selic", "Data": "2026-10-31", "DataReferencia": "2027", "Mediana": 12.25, "numeroRespondentes": 88},
        {"Indicador": "Selic", "Data": "2026-10-31", "DataReferencia": "2028", "Mediana": 10.5, "numeroRespondentes": 70},
    ]
    out = macro.parse_focus(rows)
    assert out["data"] == "2026-10-31" and out["anos"] == {2026: 15.0, 2027: 12.25, 2028: 10.5} and out["respondentes"] == 90


def test_focus_update_keeps_previous_on_failure(tmp_path, monkeypatch):
    from imoveis import macro
    monkeypatch.setattr(macro, "MACRO", tmp_path / "macro.json")
    (tmp_path / "macro.json").write_text(json.dumps({"atualizado": "2026-10-31T10:00:00+00:00", "selic": {"data": "2026-10-31", "anos": {"2026": 15.0}}}))

    class Down:
        def get(self, *a, **k):
            return _R(503, "fora do ar")

    out = macro.update(Down())
    assert out["selic"]["anos"] == {"2026": 15.0} and out["erro"] and out["atualizado"] == "2026-10-31T10:00:00+00:00"


def test_focus_url_uses_percent20():
    from imoveis import macro
    u = macro.odata_url({"$filter": "Indicador eq 'IGP-M' and baseCalculo eq 0", "$orderby": "Data desc"})
    assert "+" not in u.split("?", 1)[1] and "Indicador%20eq%20'IGP-M'" in u and "Data%20desc" in u


def test_dedupe_key():
    from imoveis import dedupe
    a = {"business": "venda", "neighborhood": "Itaim Bibi", "address": "Rua Joaquim Floriano, 100 - Itaim", "area": 120.4, "price": 2_000_000}
    b = {**a, "address": "R. Joaquim Floriano", "area": 120.0}            # QuintoAndar: sem número
    assert dedupe.key(a) == dedupe.key(b)
    assert dedupe.key({**a, "price": 2_010_000}) != dedupe.key(a)
    assert dedupe.key({**a, "address": ""}) is None
    assert dedupe.key({**a, "business": "leilao"}) is None
    r = {"business": "aluguel", "neighborhood": "Itaim Bibi", "address": "Rua A B", "area": 100, "price": 8000, "total_monthly": 10_000}
    assert dedupe.key(r) == dedupe.key({**r, "price": None})              # aluguel compara pelo total


def test_duplicates_grouped_and_not_alerted(tmp_path, monkeypatch):
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=100, max_sale=2_250_000, max_rent=13_000)
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, items)))

    def L(src, id_, addr="Rua Tabapuã 500", price=2_000_000):
        return Listing(src, id_, f"https://{src}/{id_}", "venda", neighborhood="Itaim Bibi", address=addr, area=130, price=price)

    batches = iter([
        {"zap": [L("zap", "1")], "quintoandar": [L("quintoandar", "9", "Rua Tabapuã", 1_500_000)]},
        # republicação no ZAP + mesma unidade no QuintoAndar + um imóvel realmente novo
        {"zap": [L("zap", "1"), L("zap", "2"), L("zap", "3", price=1_900_000)], "quintoandar": [L("quintoandar", "9", "Rua Tabapuã", 1_500_000), L("quintoandar", "8", "Rua Tabapuã")]},
    ])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run(); sent.clear()
    app.run()
    alerted = [t for subj, items in sent if "novo" in subj for t, _ in items]
    assert len(alerted) == 1 and alerted[0].endswith("https://zap/3")
    data = json.loads((tmp_path / "dados.json").read_text())
    rows = {r["key"]: r for r in data["listings"]}
    unit = rows["zap:venda:1"]
    assert {c["url"] for c in unit["also"]} == {"https://zap/2", "https://quintoandar/8"}
    assert unit["initial"] and "zap:venda:2" not in rows and len(rows) == 3
    assert data["dedupe"] == {"grupos": 1, "copias": 2, "por_fonte": {"zap": 1, "quintoandar": 1}}


def test_rent_ppm2_uses_total_and_history_is_rebased():
    from imoveis import dashboard
    assert dashboard.ppm2({"business": "aluguel", "price": 8000, "total_monthly": 10_000, "area": 100}) == 100
    assert dashboard.ppm2({"business": "aluguel", "price": None, "total_monthly": 9000, "area": 100}) == 90
    assert dashboard.ppm2({"business": "venda", "price": 2_000_000, "total_monthly": None, "area": 100}) == 20_000
    catalog = {
        "zap:aluguel:1": {"source": "zap", "business": "aluguel", "neighborhood": "Itaim Bibi", "area": 100, "price": 8000, "total_monthly": 10_000},
        "quintoandar:aluguel:2": {"source": "quintoandar", "business": "aluguel", "neighborhood": "Itaim Bibi", "area": 100, "price": None, "total_monthly": 12_000},
    }
    state = {"seen": {
        "zap:aluguel:1": {"first_seen": "2026-10-11T10:00:00+00:00", "last_seen": "2026-11-03T10:00:00+00:00",
                          "hist": [["2026-10-11T10:00:00+00:00", 11_000], ["2026-10-20T10:00:00+00:00", 10_000]]},
        "quintoandar:aluguel:2": {"first_seen": "2026-10-15T10:00:00+00:00", "last_seen": "2026-11-03T10:00:00+00:00",
                                  "hist": [["2026-10-15T10:00:00+00:00", 12_000]]},
    }}
    hist = [{"date": d, "groups": {"aluguel|Itaim Bibi": {"n": 1, "ppm2": 80.0}, "venda|Itaim Bibi": {"n": 1, "ppm2": 20_000}}}
            for d in ("2026-10-12", "2026-10-16", "2026-10-21")]
    out = dashboard.rebase_rent_history(hist, catalog, state)
    assert [h["groups"]["aluguel|Itaim Bibi"]["ppm2"] for h in out] == [110, 115, 110]   # preço vigente em cada dia
    assert all(h["groups"]["venda|Itaim Bibi"]["ppm2"] == 20_000 and h["rent_basis"] == "total" for h in out)
    out[0]["groups"]["aluguel|Itaim Bibi"]["ppm2"] = 1.0
    assert dashboard.rebase_rent_history(out, catalog, state)[0]["groups"]["aluguel|Itaim Bibi"]["ppm2"] == 1.0  # só uma vez


def test_removed_neighborhood_leaves_dashboard_and_state(tmp_path, monkeypatch):
    """Bairro retirado do config: some do painel e do estado; se voltar, entra de novo como carga inicial."""
    cfgs = {"v": Config(neighborhoods=["Itaim Bibi", "Jardim Paulista"], min_area=100)}
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfgs["v"]))
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": None)

    def L(i, nb):
        return Listing("zap", i, f"https://z/{i}", "venda", neighborhood=nb, area=120, price=2_000_000)

    batches = iter([{"zap": [L("1", "Itaim Bibi"), L("2", "Jardim Paulista")]}, {"zap": [L("1", "Itaim Bibi")]}])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run()
    cfgs["v"] = Config(neighborhoods=["Itaim Bibi"], min_area=100)
    app.run()
    rows = json.loads((tmp_path / "dados.json").read_text())["listings"]
    st = json.loads((tmp_path / "state.json").read_text())
    assert [r["id"] for r in rows] == ["1"]
    assert "zap:venda:2" not in st["seen"] and st["initialized_nbs"]["zap"] == ["itaim bibi"]
    assert "zap:venda:2" not in json.loads((tmp_path / "catalogo.json").read_text())


def test_bargain_alerts_below_median(tmp_path, monkeypatch):
    """Novo anúncio ≥ 20% abaixo da mediana (bairro + faixa) vira aviso próprio; queda que cruza o limite também."""
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=100, max_sale=3_000_000, max_rent=20_000, bargain_pct=20, bargain_min_n=5)
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, items)))

    def V(i, price, area=120, nb="Itaim Bibi"):
        return Listing("zap", str(i), f"https://z/{i}", "venda", neighborhood=nb, address=f"Rua {i} 1", area=area, price=price)

    def A(i, total, area=120):
        return Listing("zap", f"a{i}", f"https://z/a{i}", "aluguel", neighborhood="Itaim Bibi", address=f"Rua a{i} 1", area=area, price=total * .8, total_monthly=total)

    base = [V(i, 2_400_000 + i * 10_000) for i in range(10)] + [A(i, 12_000 + i * 100) for i in range(10)]   # ~R$ 20 mil/m²; ~R$ 100/m²·mês
    batches = iter([
        {"zap": base},
        {"zap": base + [V(100, 1_700_000), V(101, 2_300_000), A(100, 8_500), V(102, 2_200_000)]},          # −29% e −4%; aluguel −29%
        {"zap": base + [V(100, 1_700_000), V(101, 2_300_000), A(100, 8_500), V(102, 1_800_000)]},          # 102 baixou e cruzou o limite
    ])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run(); sent.clear()
    app.run()
    subj = [s for s, _ in sent]
    bargain = next(items for s, items in sent if s.startswith("💎"))
    texts = [t for t, _ in bargain]
    assert len(texts) == 2 and any("https://z/100" in t for t in texts) and any("https://z/a100" in t for t in texts)
    assert all("vs. mediana (Itaim Bibi, 100–150 m² no seu orçamento)" in t for t in texts)
    import re as _re
    assert all(int(_re.match(r"−(\d+)%", t).group(1)) >= 20 for t in texts)   # ex.: "−31% vs. mediana …"
    novos = [t for s, items in sent if "novo" in s for t, _ in items]
    assert any("https://z/101" in t for t in novos) and not any("https://z/100\n" in t + "\n" for t in novos)  # não repete
    sent.clear()
    app.run()
    bargain = [items for s, items in sent if s.startswith("💎")]
    assert len(bargain) == 1 and "https://z/102" in bargain[0][0][0] and "baixou de R$ 2.200.000 para R$ 1.800.000" in bargain[0][0][0]
    assert not any("https://z/102" in t for s, items in sent if s.startswith("📉") for t, _ in items)


def test_bargain_market_falls_back_to_neighborhood():
    from imoveis import bargain
    rows = [{"business": "venda", "neighborhood": "Itaim Bibi", "area": 120, "price": 2_400_000} for _ in range(20)]
    m = bargain.Market(rows, min_n=15)
    g = m.gap({"business": "venda", "neighborhood": "Itaim Bibi", "area": 400, "price": 4_000_000})   # faixa 300+ vazia → bairro
    assert g.scope == "Itaim Bibi" and round(g.pct, 2) == -0.5
    assert m.gap({"business": "leilao", "neighborhood": "Itaim Bibi", "area": 120, "price": 1}) is None
    assert m.gap({"business": "venda", "neighborhood": "Moema", "area": 120, "price": 1_000_000}) is None


def test_rent_immediate_purchase_daily_digest(tmp_path, monkeypatch):
    """Aluguel ≥ 120 m² avisa na hora; compra vai para o resumo diário (a partir das 23h de Brasília)."""
    from datetime import datetime
    cfg = Config(neighborhoods=["Itaim Bibi", "Vila Nova Conceição"], min_area=100, max_sale=3_000_000, max_rent=20_000,
                 bargain_pct=25, bargain_min_n=5, alert_min_area=120, immediate=("aluguel",), digest=("venda", "leilao"),
                 digest_hour=23, dashboard_url="https://x/painel/")
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, items)))
    clock = {"t": datetime(2026, 11, 7, 15, 17, tzinfo=app.SP)}
    monkeypatch.setattr(app, "now_sp", lambda: clock["t"])
    monkeypatch.setattr(app, "now", lambda: clock["t"].astimezone(__import__("datetime").timezone.utc).isoformat(timespec="seconds"))

    def V(i, price, area=130, nb="Itaim Bibi"):
        return Listing("zap", str(i), f"https://z/{i}", "venda", neighborhood=nb, address=f"Rua {i} 1", area=area, price=price)

    def A(i, total, area=130):
        return Listing("zap", f"a{i}", f"https://z/a{i}", "aluguel", neighborhood="Itaim Bibi", address=f"Rua a{i} 1", area=area, price=total * .8, total_monthly=total)

    base = [V(i, 2_400_000 + i * 10_000) for i in range(10)] + [A(i, 12_000 + i * 100) for i in range(10)] + [V(50, 2_700_000, nb="Vila Nova Conceição")]
    batches = iter([
        {"zap": base},
        {"zap": base + [A(100, 12_550), A(101, 11_000, area=110), V(200, 2_500_000), V(201, 1_600_000, nb="Itaim Bibi"),
                        V(202, 2_450_000, nb="Vila Nova Conceição"), V(203, 1_000_000, area=110)]},
        {"zap": base + [A(100, 12_550), A(101, 11_000, area=110), V(200, 2_500_000), V(201, 1_600_000),
                        V(202, 2_450_000, nb="Vila Nova Conceição"), V(203, 1_000_000, area=110)]},
        {"zap": base},
    ])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run(); sent.clear()
    app.run()                                                     # 15h: só o aluguel ≥ 120 m² avisa
    urls = [t for _, items in sent for t, _ in items]
    assert any("https://z/a100" in t for t in urls) and not any("https://z/a101" in t for t in urls)
    assert not any("https://z/20" in t for t in urls)              # compra não avisa na hora
    st = json.loads((tmp_path / "state.json").read_text())
    day = list(st["digest"])[0]
    assert {x["key"] for x in st["digest"][day]} == {"zap:venda:200", "zap:venda:201", "zap:venda:202"}   # 203 tem 110 m²
    sent.clear(); clock["t"] = datetime(2026, 11, 7, 23, 17, tzinfo=app.SP)
    app.run()                                                     # 23h: resumo do dia
    dig = [(s, items) for s, items in sent if s.startswith("🏢")]
    assert len(dig) == 1 and dig[0][0] == "🏢 Compra — resumo de 07/11"
    text = "\n".join(t for t, _ in dig[0][1])
    assert "3 anúncios novos de compra (120 m² ou mais, até R$ 3.000.000): Itaim Bibi 2 · Vila Nova Conceição 1" in text
    assert "Possíveis oportunidades" in text and "https://z/201" in text and "Painel: https://x/painel/#anuncios" in text
    assert "digest" not in json.loads((tmp_path / "state.json").read_text()) or not json.loads((tmp_path / "state.json").read_text())["digest"]
    sent.clear(); clock["t"] = datetime(2026, 11, 8, 23, 17, tzinfo=app.SP)
    app.run()                                                     # dia sem novidade: mensagem curta
    dig = [items for s, items in sent if s.startswith("🏢")]
    assert len(dig) == 1 and dig[0][0][0].startswith("0 anúncios novos de compra")


def test_missed_digest_goes_out_next_run():
    from datetime import datetime
    cfg = Config(neighborhoods=["Itaim Bibi"], digest=("venda",), digest_hour=23, alert_min_area=120, bargain_pct=25)
    state = {"digest": {"2026-11-07": [{"kind": "novo", "key": "k", "business": "venda", "nb": "Itaim Bibi", "area": 130, "price": 2e6,
                                         "old": None, "url": "u", "addr": "R", "bedrooms": 3, "source": "zap", "pct": -0.1, "scope": "s", "median": 1}]}}
    out = []
    class N:
        def send(self, s, items, footer=""): out.append(s)
    assert app.send_digests(state, cfg, N(), datetime(2026, 11, 8, 1, 47, tzinfo=app.SP)) == ["2026-11-07"]
    assert out == ["🏢 Compra — resumo de 07/11"] and state["digest"] == {} and state["digest_last"] == "2026-11-07"
    assert app.send_digests(state, cfg, N(), datetime(2026, 11, 8, 15, 0, tzinfo=app.SP)) == []      # antes das 23h, nada


def test_alert_min_bedrooms(tmp_path, monkeypatch):
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=100, max_rent=20_000, alert_min_area=120, alert_min_bedrooms=3, immediate=("aluguel",))
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, items)))

    def A(i, q):
        return Listing("zap", f"a{i}", f"https://z/a{i}", "aluguel", neighborhood="Itaim Bibi", address=f"Rua {chr(65 + i)} 1",
                       area=150, price=10_000 + i, total_monthly=12_000 + i, bedrooms=q)
    batches = iter([{"zap": [A(0, 3)]}, {"zap": [A(0, 3), A(1, 2), A(2, 3), A(3, None)]}])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run(); sent.clear(); app.run()
    urls = " ".join(t for _, items in sent for t, _ in items)
    assert "https://z/a2" in urls and "https://z/a3" in urls and "https://z/a1" not in urls


def test_highlights_floor_and_description():
    from imoveis import details
    L = lambda **k: Listing("zap", "1", "https://z/1", "aluguel", neighborhood="Itaim Bibi", area=150, **k)
    assert details.highlights(L(floor=14), None) == ["andar alto (14º)"]
    assert details.highlights(L(floor=3), "Lindo apartamento em andar alto com vista definitiva para o parque") == ["andar alto", "vista livre"]
    assert details.highlights(L(), "Sem prédios na frente, sol da manhã") == ["vista livre"]
    assert details.highlights(L(), "Apartamento térreo, vista para o jardim interno") == []
    html = '<script>{"description":"Apartamentos para alugar em Vila Nova Conceição. Entre em contato!","x":{"description":"Andar alto, vista livre, 3 suítes, reformado, 2 vagas e depósito."}}</script>'
    assert details.descriptions(html)[0].startswith("Apartamentos") or "Andar alto" in " ".join(details.descriptions(html))


def test_immediate_alert_star(tmp_path, monkeypatch):
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=100, max_rent=20_000, alert_min_area=120, immediate=("aluguel",), highlight=True)
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard, details
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    monkeypatch.setattr(details, "fetch_description", lambda http, l: "Andar alto e vista livre" if l.id == "a2" else "Reformado")
    monkeypatch.setattr(app.Http, "__init__", lambda self, *a, **k: None)
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, items)))

    def A(i):
        return Listing("zap", f"a{i}", f"https://z/a{i}", "aluguel", neighborhood="Itaim Bibi", address=f"Rua {chr(65 + i)} 1",
                       area=150, price=10_000 + i, total_monthly=12_000 + i, bedrooms=3)
    batches = iter([{"zap": [A(0)]}, {"zap": [A(0), A(1), A(2)]}])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run(); sent.clear(); app.run()
    subj, items = next((s, i) for s, i in sent if s.startswith("🏠"))
    assert "⭐ 1 com destaque" in subj and items[0][0].startswith("⭐ Andar alto · vista livre") and "https://z/a2" in items[0][0]


def test_geo_inside_and_coordinates_parsed():
    from imoveis import geo
    from imoveis.sources import grupozap, quintoandar
    sq = [[0, 0], [0, 10], [10, 10], [10, 0]]
    assert geo.inside(5, 5, sq) and not geo.inside(11, 5, sq) and not geo.inside(5, -1, sq)
    notch = [[0, 0], [0, 10], [10, 10], [10, 6], [4, 5], [10, 4], [10, 0]]   # "U" com entalhe no meio
    assert geo.inside(9, 2, notch) and not geo.inside(9, 5, notch) and geo.inside(2, 5, notch)
    item = {"listing": {"id": "1", "unitTypes": ["APARTMENT"], "usableAreas": [150], "bedrooms": [3],
                        "pricingInfos": [{"businessType": "RENTAL", "price": "10000", "rentalInfo": {"monthlyRentalTotalPrice": "12000"}}],
                        "address": {"neighborhood": "Itaim Bibi", "street": "Rua Joaquim Floriano", "streetNumber": "960",
                                    "point": {"lat": -23.585669, "lon": -46.679271, "source": "GOOGLE", "aproximated": False}}}}
    l = grupozap.parse_listing(item, "zap", "aluguel")
    assert (l.lat, l.lon, l.geo_approx) == (-23.585669, -46.679271, False)
    item["listing"]["address"]["point"] = {"approximateLat": -23.584, "approximateLon": -46.685}
    l = grupozap.parse_listing(item, "zap", "aluguel")
    assert (l.lat, l.lon, l.geo_approx) == (-23.584, -46.685, True)
    h = {"id": 9, "area": 150, "type": "Apartamento", "forRent": True, "rentPrice": 10000, "totalCost": 12000,
         "neighbourhood": "Itaim Bibi", "address": "Rua Itacema", "location": {"lat": -23.579689, "lon": -46.6745796}}
    l = quintoandar.parse_house(h, "aluguel")
    assert (l.lat, l.lon) == (-23.579689, -46.6745796)


def test_area_filter_on_alerts(tmp_path, monkeypatch):
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=100, max_rent=20_000, alert_min_area=120, immediate=("aluguel",),
                 area_polygon=[[-23.58, -46.69], [-23.58, -46.67], [-23.60, -46.67], [-23.60, -46.69]])
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, items)))

    def A(i, lat, lon):
        return Listing("zap", f"a{i}", f"https://z/a{i}", "aluguel", neighborhood="Itaim Bibi", address=f"Rua {chr(65 + i)} 1",
                       area=150, price=10_000 + i, total_monthly=12_000 + i, bedrooms=3, lat=lat, lon=lon)
    batches = iter([{"zap": [A(0, -23.59, -46.68)]},
                    {"zap": [A(0, -23.59, -46.68), A(1, -23.59, -46.68), A(2, -23.57, -46.68), A(3, None, None)]}])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run(); sent.clear(); app.run()
    urls = " ".join(t for _, items in sent for t, _ in items)
    assert "https://z/a1" in urls and "https://z/a3" in urls and "https://z/a2" not in urls


def test_digest_window_after_send_hour_goes_to_next_day(tmp_path, monkeypatch):
    from datetime import datetime
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=100, max_sale=3_000_000, alert_min_area=120, immediate=("aluguel",),
                 digest=("venda",), digest_hour=20)
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, items)))
    clock = {"t": datetime(2026, 11, 7, 19, 17, tzinfo=app.SP)}
    monkeypatch.setattr(app, "now_sp", lambda: clock["t"])
    monkeypatch.setattr(app, "now", lambda: clock["t"].astimezone(__import__("datetime").timezone.utc).isoformat(timespec="seconds"))
    V = lambda i: Listing("zap", str(i), f"https://z/{i}", "venda", neighborhood="Itaim Bibi", address=f"Rua {chr(65 + i)} 1", area=130, price=2_000_000 + i, bedrooms=3)
    batches = iter([{"zap": [V(0)]}, {"zap": [V(0), V(1)]}, {"zap": [V(0), V(1), V(2)]}])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run(); sent.clear()
    clock["t"] = datetime(2026, 11, 7, 20, 17, tzinfo=app.SP); app.run()     # V1 aparece às 20h17 e o resumo sai
    dig = [items for s, items in sent if s.startswith("🏢")]
    assert len(dig) == 1 and dig[0][0][0].startswith("0 anúncios")          # V1 já é do resumo de amanhã
    st = json.loads((tmp_path / "state.json").read_text())
    assert list(st["digest"]) == ["2026-11-08"] and st["digest"]["2026-11-08"][0]["key"] == "zap:venda:1"
    sent.clear(); clock["t"] = datetime(2026, 11, 7, 22, 17, tzinfo=app.SP); app.run()
    assert not [s for s, _ in sent if s.startswith("🏢")]                   # nada de segunda mensagem no mesmo dia


def test_area_accepts_other_labels_inside_polygon():
    from imoveis.sources import quintoandar
    poly = [[-23.58, -46.69], [-23.58, -46.67], [-23.60, -46.67], [-23.60, -46.69]]
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=100, area_polygon=poly, area_extra_neighborhoods=["Jardim Europa", "Itaim Bibi"])
    L = lambda nb, lat, lon: Listing("quintoandar", "1", "u", "aluguel", neighborhood=nb, area=150, price=10_000, total_monthly=12_000, lat=lat, lon=lon)
    assert cfg.matches(L("Jardim Paulista", -23.59, -46.68))        # rótulo diferente, mas dentro da área
    assert not cfg.matches(L("Jardim Paulista", -23.57, -46.68))    # fora da área e fora dos bairros
    assert cfg.matches(L("Itaim Bibi", -23.57, -46.68))             # bairro monitorado vale para o painel mesmo fora
    assert cfg.query_neighborhoods == ["Itaim Bibi", "Jardim Europa"]
    tiles = quintoandar.area_tiles(poly)
    assert len(tiles) == 4 and min(t["south"] for t in tiles) == -23.60 and max(t["east"] for t in tiles) == -46.67


def test_dashboard_includes_other_labels_inside_area(tmp_path, monkeypatch):
    """Tudo dentro do polígono vai para o painel (grupo "Outros na área", com o rótulo do site), fica no estado
    entre coletas e não volta a avisar como novo."""
    poly = [[-23.58, -46.69], [-23.58, -46.67], [-23.60, -46.67], [-23.60, -46.69]]
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=100, max_rent=20_000, immediate=("aluguel",), area_polygon=poly)
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, items)))

    def A(i, nb, lat, lon):
        return Listing("quintoandar", f"a{i}", f"https://q/a{i}", "aluguel", neighborhood=nb, address=f"Rua {chr(65 + i)} 1",
                       area=150, price=10_000 + i, total_monthly=12_000 + i, bedrooms=3, lat=lat, lon=lon)
    base = [A(0, "Itaim Bibi", -23.59, -46.68), A(2, "Jardim Europa", -23.595, -46.685)]   # 1ª coleta = carga inicial do rótulo
    batches = iter([{"quintoandar": base}, {"quintoandar": base + [A(1, "Jardim Europa", -23.59, -46.68)]},
                    {"quintoandar": base + [A(1, "Jardim Europa", -23.59, -46.68)]}])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run(); sent.clear(); app.run()
    assert "https://q/a1" in " ".join(t for _, items in sent for t, _ in items)
    sent.clear(); app.run()
    assert not sent                                                       # 3ª coleta: nada de novo
    data = json.loads((tmp_path / "dados.json").read_text())
    other = [r for r in data["listings"] if r["id"] == "a1"]
    assert other and other[0]["neighborhood"] == dashboard.OTHER_NB and other[0]["neighborhood_label"] == "Jardim Europa"
    assert data["criteria"]["neighborhoods"] == ["Itaim Bibi", dashboard.OTHER_NB]
    assert "quintoandar:aluguel:a1" in json.loads((tmp_path / "state.json").read_text())["seen"]


def test_price_drop_alert_10pct_cumulative(tmp_path, monkeypatch):
    """Queda ≥ 10% avisa (mesmos critérios dos novos); degraus somam; depois do aviso, recomeça do preço avisado."""
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=100, max_rent=20_000, alert_min_area=120, alert_min_bedrooms=3,
                 immediate=("aluguel",), price_drop_pct=10)
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, items)))

    def A(i, total, area=150):
        return Listing("zap", f"a{i}", f"https://z/a{i}", "aluguel", neighborhood="Itaim Bibi", address=f"Rua {chr(65 + i)} 1",
                       area=area, price=total - 2_000, total_monthly=total, bedrooms=3)
    steps = [(15_000, 15_000), (14_000, 12_000), (13_400, 12_000), (13_300, 12_000)]   # (a0, a1 com 100 m²)
    batches = iter([{"zap": [A(0, p0), A(1, p1, area=100)]} for p0, p1 in steps])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    clock = iter(f"2026-11-0{d}T12:00:00+00:00" for d in range(1, 9))
    monkeypatch.setattr(app, "now", lambda: next(clock))
    drops = []
    for _ in steps:
        sent.clear(); app.run()
        drops.append([t for s, items in sent if s.startswith("📉") for t, _ in items])
    assert drops[1] == []                                   # −6,7%: ainda não
    assert len(drops[2]) == 1 and "https://z/a0" in drops[2][0]   # −10,7% acumulado desde R$ 15.000
    assert drops[3] == []                                   # −0,7% depois do aviso: não repete
    assert not any("https://z/a1" in t for d in drops for t in d)   # 100 m²: fora dos critérios de aviso


def test_air_conditioning_highlight():
    from imoveis import details
    L = Listing("zap", "1", "u", "aluguel", neighborhood="Itaim Bibi", area=150)
    cases = {
        "Apartamento com ar-condicionado em todas as suítes": "ar-condicionado",
        "Ar condicionado central (VRF) e vista livre": "ar-condicionado",
        "Living climatizado": "ar-condicionado",
        "Infraestrutura para ar condicionado nos dormitórios": "infra para ar-condicionado",
        "Preparado para ar-condicionado split": "infra para ar-condicionado",
        "infra para ar condicionado. Suítes com ar-condicionado split": "ar-condicionado",
        "Não possui ar condicionado": None,
        "Sem ar condicionado": None,
        "Sala ampla e varanda": None,
    }
    for text, want in cases.items():
        assert details.air_conditioning(text) == want, text
    assert details.highlights(L, "Ar condicionado central (VRF) e vista livre") == ["vista livre"]   # AR não é destaque de aviso


def test_amenities_air_conditioning_and_view():
    from imoveis import details
    from imoveis.sources import grupozap, quintoandar
    item = {"listing": {"id": "9", "unitTypes": ["APARTMENT"], "usableAreas": [150], "amenities": ["ELEVATOR", "AIR_CONDITIONING"],
                        "pricingInfos": [{"businessType": "RENTAL", "price": "10000", "monthlyCondoFee": "2000"}],
                        "address": {"neighborhood": "Itaim Bibi", "street": "Rua A", "streetNumber": "1"}}}
    z = grupozap.parse_listing(item, "zap", "aluguel")
    assert z.air_conditioning is True and z.free_view is None
    item["listing"]["amenities"] = ["ELEVATOR"]
    assert grupozap.parse_listing(item, "zap", "aluguel").air_conditioning is None
    q = quintoandar.parse_house({"id": 5, "area": 150, "type": "Apartamento", "rentPrice": 10000, "totalCost": 12000, "forRent": True,
                                 "neighbourhood": "Itaim Bibi", "amenities": ["AR_CONDICIONADO", "VISTA_LIVRE", "BOX"]}, "aluguel")
    assert q.air_conditioning is True and q.free_view is True
    assert details.highlights(q, None) == ["vista livre"]
    assert details.highlights(q, "Vista livre e ar condicionado") == ["vista livre"]   # sem repetir


def test_new_label_initial_load_is_silent(tmp_path, monkeypatch):
    """Rótulo de bairro novo (fonte já ativa) entra como carga inicial sem mensagem de 'ativado'."""
    poly = [[-23.58, -46.69], [-23.58, -46.67], [-23.60, -46.67], [-23.60, -46.69]]
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=100, max_rent=20_000, immediate=("aluguel",), area_polygon=poly)
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append(subj))
    A = lambda i, nb: Listing("zap", f"a{i}", f"https://z/a{i}", "aluguel", neighborhood=nb, address=f"Rua {chr(65 + i)} 1",
                              area=150, price=10_000, total_monthly=12_000 + i, bedrooms=3, lat=-23.59, lon=-46.68)
    batches = iter([{"zap": [A(0, "Itaim Bibi")]}, {"zap": [A(0, "Itaim Bibi"), A(1, "Vila Olímpia")]}])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run()
    assert any("ativado" in s for s in sent)          # 1ª coleta do site: avisa
    sent.clear(); app.run()
    assert not sent                                   # rótulo novo: carga inicial calada


def test_purchase_alerts_only_with_highlight(tmp_path, monkeypatch):
    """12/11: compra no resumo diário; novo só com andar alto, vista livre ou perto de parque; queda ≥ 10% sempre;
    aluguel não avisa; abaixo da mediana não avisa."""
    from datetime import datetime
    from imoveis import geo
    monkeypatch.setattr(geo, "_PARKS", {"Parque Teste": [[-23.580, -46.680], [-23.580, -46.670], [-23.585, -46.670], [-23.585, -46.680]]})
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=100, max_sale=3_000_000, max_rent=20_000, alert_min_area=120,
                 alert_min_bedrooms=3, immediate=(), digest=("venda",), digest_hour=19, new_require_highlight=True,
                 park_max_m=500, price_drop_pct=10, bargain_pct=25, bargain_alert=False, bargain_min_n=1)
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, [t for t, _ in items])))
    clock = {"t": datetime(2026, 11, 12, 9, 17, tzinfo=app.SP)}
    monkeypatch.setattr(app, "now_sp", lambda: clock["t"])
    monkeypatch.setattr(app, "now", lambda: clock["t"].astimezone(__import__("datetime").timezone.utc).isoformat(timespec="seconds"))

    def V(i, price=2_000_000, **kw):
        return Listing("zap", f"v{i}", f"https://z/v{i}", "venda", neighborhood="Itaim Bibi", address=f"Rua {chr(65 + i)} 1",
                       area=150, price=price, bedrooms=3, **kw)
    far = dict(lat=-23.600, lon=-46.700)
    base = [V(0, **far), V(1, **far)]
    rent = Listing("zap", "a1", "https://z/a1", "aluguel", neighborhood="Itaim Bibi", address="Rua Z 1", area=150,
                   price=8_000, total_monthly=10_000, bedrooms=3, floor=15)
    later = [V(0, **far), V(1, price=1_700_000, **far),              # v1: −15%
             V(2, floor=14, **far),                                   # andar alto
             V(3, lat=-23.587, lon=-46.675),                          # ~220 m do parque
             V(4, **far),                                             # sem destaque
             V(5, price=900_000, **far),                              # muito abaixo da mediana, sem destaque
             rent]
    batches = iter([{"zap": base}, {"zap": later}, {"zap": later}])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run()
    clock["t"] = datetime(2026, 11, 12, 15, 17, tzinfo=app.SP); sent.clear(); app.run()
    assert not sent                                                                     # nada imediato
    clock["t"] = datetime(2026, 11, 12, 19, 17, tzinfo=app.SP); app.run()
    assert [s for s, _ in sent] == ["🏢 Compra — resumo de 12/11"]                    # nada imediato, nada de aluguel
    text = "\n\n".join(sent[0][1])
    assert "https://z/v2" in text and "Andar alto (14º)" in text
    assert "https://z/v3" in text and "⭐ Perto do Parque Teste (200 m)" in text
    assert "https://z/v1" in text and "baixou de R$ 2.000.000 (−15%)" in text
    assert "https://z/v4" not in text and "https://z/v5" not in text and "https://z/a1" not in text
    assert "4 anúncios novos de compra" in text and "Com destaque (andar alto, vista livre, parque, piscina ou churrasqueira do apto): 2." in text
    assert "💎" not in text


def test_real_parks_contours():
    from imoveis import geo
    geo._PARKS = None
    assert set(geo.parks()) == {"Parque Ibirapuera", "Parque do Povo"}
    assert geo.nearest_park(-23.5874, -46.6576, 500) == ("Parque Ibirapuera", 0.0)       # dentro do parque
    name, d = geo.nearest_park(-23.5910, -46.6680, 500)                                    # Av. República do Líbano
    assert name == "Parque Ibirapuera" and 300 < d < 420
    assert geo.nearest_park(-23.5990, -46.6760, 500) is None                               # longe dos dois


def test_leisure_highlights():
    """15/11: piscina privativa e churrasqueira do apartamento são destaque; as do prédio só acompanham."""
    from imoveis import details
    from imoveis.sources import grupozap, quintoandar
    L = Listing("zap", "1", "u", "venda", neighborhood="Itaim Bibi", area=150)
    assert details.highlights(L, "Condomínio com piscina aquecida e churrasqueira") == []
    assert details.extras(L, "Condomínio com piscina aquecida e churrasqueira") == ["piscina no prédio", "churrasqueira no prédio"]
    assert details.highlights(L, "Varanda gourmet com churrasqueira. Piscina privativa no terraço") == \
        ["piscina privativa", "churrasqueira na varanda"]
    assert details.highlights(L, "Não possui piscina privativa") == [] and details.extras(L, "Sem piscina") == []
    # ZAP: POOL/BARBECUE_GRILL = prédio; BARBECUE_BALCONY = varanda
    assert grupozap._leisure({"POOL", "BARBECUE_GRILL"}) == {"pool": "predio", "bbq": "predio"}
    assert grupozap._leisure({"HEATED_POOL", "BARBECUE_BALCONY", "BARBECUE_GRILL"}) == {"pool": "predio", "bbq": "apto"}
    # QuintoAndar: amenities = unidade, installations = condomínio
    assert quintoandar._leisure({"PISCINA_PRIVATIVA"}, {"PISCINA", "CHURRASQUEIRA"}) == {"pool": "apto", "bbq": "predio"}
    q = quintoandar.parse_house({"id": 7, "area": 150, "type": "Apartamento", "salePrice": 2_000_000, "forSale": True,
                                 "neighbourhood": "Itaim Bibi", "amenities": ["CHURRASQUEIRA"], "installations": ["PISCINA"]}, "venda")
    assert (q.pool, q.bbq) == ("predio", "apto")
    assert details.highlights(q, None) == ["churrasqueira na varanda"] and details.extras(q, None) == ["piscina no prédio"]


def test_configured_highlight_kinds(tmp_path):
    """avisos.destaques: piscina do prédio passa a contar; andar alto, vista e parque deixam de contar."""
    import pytest
    from imoveis import details
    from imoveis.common import Config
    kinds = frozenset({"piscina_predio", "churrasqueira_apto"})
    L = Listing("zap", "1", "u", "aluguel", neighborhood="Jardim Paulista", area=100, floor=15)
    text = "Andar alto, vista livre. Condomínio com piscina aquecida e churrasqueira"
    assert details.highlights(L, text, 0, kinds) == ["piscina no prédio"]
    assert details.extras(L, text, kinds) == ["churrasqueira no prédio"]           # sem repetir a piscina
    assert details.highlights(L, "Piscina privativa e churrasqueira na varanda", 0, kinds) == \
        ["piscina privativa", "churrasqueira na varanda"]                          # a do apto também conta
    assert details.highlights(L, None, 0, kinds) == []                             # andar alto não conta
    assert details.highlights(L, None) == ["andar alto (15º)"]                     # sem lista: padrão de antes
    cfg = tmp_path / "c.yaml"
    cfg.write_text("bairros: [Jardim Paulista]\navisos:\n  destaques: [piscina_predio, churrasqueira_apto]\n", encoding="utf-8")
    c = Config.load(cfg)
    assert c.highlight_kinds == kinds and c.highlight
    cfg.write_text("bairros: [Jardim Paulista]\navisos:\n  destaques: [sauna]\n", encoding="utf-8")
    with pytest.raises(ValueError):
        Config.load(cfg)


def test_auction_digest(tmp_path, monkeypatch):
    """Leilões: critérios próprios (≥120 m², custo total ≤ teto, sem destaque, sem mínimo de quartos), ocupado entra
    com alerta, 1ª coleta de uma fonte de leilão não é calada, e o resumo traz lances, custo total e comparações."""
    from datetime import datetime
    from imoveis import leilao
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=100, max_sale=2_250_000, alert_min_area=150, alert_min_bedrooms=3,
                 immediate=(), digest=("venda", "leilao"), digest_hour=19, new_require_highlight=True, auction_min_area=120,
                 area_extra_neighborhoods=["Jardim Europa"], bargain_pct=25, bargain_alert=False, bargain_min_n=1)
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    from imoveis import dashboard
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))

    class FakeItbi:
        period = "10/2024–09/2026"

        def building(self, address, min_n=3):
            return (6, 15_000.0) if "Joaquim Floriano" in address else None
    monkeypatch.setattr(leilao, "ItbiIndex", FakeItbi)
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, [t for t, _ in items])))
    clock = {"t": datetime(2026, 11, 16, 9, 17, tzinfo=app.SP)}
    monkeypatch.setattr(app, "now_sp", lambda: clock["t"])
    monkeypatch.setattr(app, "now", lambda: clock["t"].astimezone(__import__("datetime").timezone.utc).isoformat(timespec="seconds"))

    def A(src, i, nb, area, bids, **kw):
        rounds = [{"n": n + 1, "date": f"2026-12-{10 + 10 * n}", "bid": b} for n, b in enumerate(bids)]
        return Listing(src, str(i), f"https://{src}/{i}", "leilao", neighborhood=nb, address=kw.pop("address", f"Rua {i}, 10"),
                       area=area, price=min(bids), rounds=rounds, auction_kind="judicial", **kw)
    venda = [Listing("zap", f"v{i}", f"https://z/v{i}", "venda", neighborhood="Itaim Bibi", address=f"Rua V{i} 1", area=150,
                     price=2_700_000 + i * 10_000, bedrooms=3) for i in range(3)]
    lots = [A("zuk", 1, "Itaim Bibi", 160, [2_400_000, 1_600_000], appraisal=2_400_000, occupied=True,
              address="Rua Joaquim Floriano, 100"),                                 # entra: ocupado, 2º leilão no teto
            A("mega", 2, "Jardim Europa", None, [1_500_000]),                       # entra: extra da área, área desconhecida
            A("mega", 3, "Itaim Bibi", 100, [900_000]),                             # fora: < 120 m²
            A("zuk", 4, "Itaim Bibi", 200, [2_200_000]),                            # fora: custo total 2,398 mi > teto
            A("caixa", 5, "Moema", 200, [1_000_000])]                               # fora: bairro
    batches = iter([{"zap": venda}, {"zap": venda, "zuk": [lots[0], lots[3]], "mega": [lots[1], lots[2]], "caixa": [lots[4]]},
                    {"zap": venda, "zuk": [lots[0], lots[3]], "mega": [lots[1], lots[2]], "caixa": [lots[4]]}])
    # como o collect() real: só o que passa em cfg.matches (bairro/área de interesse, área mínima do painel)
    monkeypatch.setattr(app, "collect", lambda c, s: ({k: [l for l in v if c.matches(l)] for k, v in next(batches).items()}, {}))
    app.run()
    clock["t"] = datetime(2026, 11, 16, 13, 17, tzinfo=app.SP); sent.clear(); app.run()
    assert not [s for s, _ in sent if s.startswith("🏢")]
    clock["t"] = datetime(2026, 11, 16, 19, 17, tzinfo=app.SP); app.run()
    dig = [items for s, items in sent if s.startswith("🏢")]
    assert len(dig) == 1
    text = "\n\n".join(dig[0])
    assert "Leilões no seu perfil: 2." in text and "🔨 Leilões (2)" in text
    assert "https://zuk/1" in text and "https://mega/2" in text
    assert all(f"https://{u}" not in text for u in ("mega/3", "zuk/4", "caixa/5"))
    assert "1º leilão 10/12: R$ 2.400.000" in text and "2º leilão 20/12: R$ 1.600.000" in text
    assert "custo total ≈ R$ 1.744.000" in text                           # 1,6 mi × 1,09
    assert "avaliação R$ 2.400.000 (−33%)" in text
    assert "vs. 6 vendas no prédio (ITBI)" in text and "⚠️ ocupado" in text
    assert "0 anúncios novos de compra" in text                           # leilão não conta como anúncio de compra


def test_furnished_and_ac_requirements(tmp_path):
    """16/11: mobiliado (ZAP/VR: FURNISHED; QuintoAndar: isFurnished) e ar-condicionado obrigatórios nos avisos."""
    import copy
    from imoveis.common import Config
    from imoveis.sources import grupozap, quintoandar
    item = copy.deepcopy(ZAP_ITEM)
    lst = item.get("listing", item)
    lst["amenities"] = ["FURNISHED", "AIR_CONDITIONING"]
    z = grupozap.parse_listing(item, "zap", "aluguel")
    assert z.furnished is True and z.air_conditioning is True
    lst["amenities"] = ["PLANNED_FURNITURE"]                       # armários planejados não são mobília
    assert grupozap.parse_listing(item, "zap", "aluguel").furnished is None
    base = {"id": 9, "area": 120, "type": "Apartamento", "rentPrice": 8000, "totalCost": 10000, "forRent": True,
            "neighbourhood": "Jardim Paulista"}
    assert quintoandar.parse_house({**base, "isFurnished": True}, "aluguel").furnished is True
    assert quintoandar.parse_house({**base, "isFurnished": False}, "aluguel").furnished is False
    assert quintoandar.parse_house(base, "aluguel").furnished is None
    cfg = tmp_path / "c.yaml"
    cfg.write_text("bairros: [Jardim Paulista]\navisos:\n  exigir_mobiliado: true\n  exigir_ar_condicionado: true\n",
                   encoding="utf-8")
    c = Config.load(cfg)
    assert c.require_furnished and c.require_ac



# --- 20/12: piscina, ofurô ou jacuzzi no próprio apartamento -------------------------------------------------------
# Frases tiradas das descrições reais do ZAP (sondagem de 20/12) e variações: (descrição, é cobertura, esperado).
WATER_CASES = [('Cobertura com 241m², 3 dormitórios sendo 3 suítes e 4 vagas. O imovel possui piscina, churrasqueira, forno de pizza, lareira.\n'
  'Coberturas para alugar com 3 quartos e Piscina, 241 m² por R$ 16.800,00 na Zona Sul em Vila Nova Conceição. Entre em contato com Olimpia House!',
  True,
  ['piscina privativa']),
 ('Conta ainda com sauna úmida e infraestrutura pronta para instalação de uma jacuzzi, caso o futuro morador deseje. Suíte master com varanda '
  'privativa, closet e um banheiro espaçoso equipado com uma sofisticada banheira de hidromassagem, perfeita para relaxar. O condomínio oferece '
  'completa infraestrutura de lazer e segurança, incluindo piscina, espaço gourmet.',
  True,
  []),
 ('Imóvel com ar condicionado em todos os cômodos, piscina privativa e churrasqueira individual. O prédio possui garagem para visitas, área de lazer '
  'com churrasqueira',
  True,
  ['piscina privativa']),
 ('Cobertura triplex para locação, 250m² de área privativa, 2 suítes, 3 vagas de garagem, rooftop privativo com piscina, espaço gourmet.\n'
  '\n'
  'Condomínio completo: Piscina e Solarium, Playground, Área fitness, Espaço gourmet, Bicicletário, Sala de jogos, Sauna, Spa/Ofurô, Bikes',
  True,
  ['piscina privativa']),
 ('O terraço reúne piscina com hidromassagem e vista aberta da cidade.\n'
  '\n'
  'A área íntima ocupa o piso inferior, com suíte master, closets senhor e senhora, banheira, sala íntima. Edifício boutique com piscina e academia. '
  '-\n'
  'Coberturas na Zona Sul em Vila Nova Conceição para alugar com mobiliados, 306 m² por R$ 95.000,',
  True,
  ['piscina privativa']),
 ('esta cobertura à venda e para alugar no Jardim Paulista, em São Paulo, fica no Studio Oliveira Dias, com piscina e academia no condomínio, e está '
  'pronta. O Studio Oliveira Dias tem piscina para os fins de semana, academia para o treino sem sair do prédio e salão de festas',
  True,
  []),
 ('Área de lazer com, piscina, churrasqueira, playground, jardim e salão de festas.', True, []),
 ('O Galerie des Arts, de 1997, tem piscina, sauna, academia, quadra de squash e salão de festas. A cobertura fica na Rua Itacema', True, []),
 ('amplo salão com ar condicionado reverse, terraço com boa piscina, churrasqueira, forno.\n'
  'Prédio com recuo, jardim, salão de festas, quadra, piscina, churrasqueira.',
  True,
  ['piscina privativa']),
 ('Piso superior espaço Ampla com churrasqueira, forno de pizza e piscina, amplo living com lareira, Lavabo com chuveiro, para servir a piscina\n'
  'Na área externa : Piscina aquecida Forno de Pizza',
  True,
  ['piscina privativa']),
 ('a propriedade se destaca por seu terraço privativo com piscina, paisagismo exuberante', True, ['piscina privativa']),
 ('o condomínio conta com uma quadra de squash, uma sauna seca, um solarium e um spa, permitindo que os moradores se exercitem', False, []),
 ('Características do Condomínio: salão de festa, area de lazer, piscina adulto, jardim, sauna, hidromassagem, salão gourmet', False, []),
 ('o edifício oferece: recepção, área social, elevadores, sala de ginástica e piscina coberta.', False, []),
 ('excelente infraestrutura de lazer, incluindo espaço gourmet, piscina aquecida com raia, solarium, sauna', False, []),
 ('Cobertura duplex com terraço, churrasqueira e ofurô. Vista livre.', True, ['ofurô']),
 ('Apartamento garden com quintal, deck com jacuzzi aquecida e 2 vagas', False, ['jacuzzi']),
 ('Lazer completo: piscina com deck, ofurô, sauna e academia', False, []),
 ('3 suítes, sendo a master com closet e banheira de hidromassagem. Varanda gourmet.', False, []),
 ('Suíte master com jacuzzi e closet', False, []),
 ('Cobertura com 2 suítes, terraço com jacuzzi e churrasqueira', True, ['jacuzzi']),
 ('Sem piscina. Não possui ofurô.', True, []),
 ('Linda cobertura duplex com piscina e churrasqueira, 3 vagas', True, ['piscina privativa']),
 ('Apartamento de 2 quartos com piscina e academia', False, []),
 ('Spa privativo com hidromassagem no terraço', True, ['spa privativo']),
 ('Terraço com hidro e churrasqueira', True, ['hidromassagem na área externa']),
 ('Andar inteiro, Área Boma: 1.609,96 m2', False, []),
 ('Cobertura no Edifício Maison, com terraço e piscina aquecida', True, ['piscina privativa']),
 ('Condomínio com piscina na cobertura, academia e spa', False, []),
 ('Lazer no rooftop com piscina, spa e academia', False, []),
 ('Lazer privativo no rooftop: piscina e ofurô', True, ['piscina privativa', 'ofurô']),
 ('Cobertura duplex em prédio com lazer completo, piscina, sauna e quadra', True, []),
 ('Varanda com ofurô e vista para o parque', False, ['ofurô']),
 ('Apartamento com 120m², 2 suítes, jacuzzi, varanda gourmet', False, []),
 ('Studio mobiliado. Prédio com piscina, jacuzzi e sauna no rooftop.', False, [])]


def test_water_in_unit_from_description():
    from imoveis import details
    for text, penthouse, expected in WATER_CASES:
        assert details.water(text, penthouse) == expected, text[:80]
    assert details.water(None) == [] and details.water("") == []
    assert details.water_label("apto", "ofurô") == "piscina privativa · ofurô"
    assert details.water_label("predio", "") is None and details.water_label(None, None) is None
    assert details.water_label("apto", "piscina privativa") == "piscina privativa"       # sem repetir


def test_zap_detail_description_and_penthouse(tmp_path):
    """API de detalhe devolve a descrição em JSON; PENTHOUSE marca cobertura; com água exigida, lê todas as coberturas."""
    import copy
    from imoveis import details

    class R:
        def __init__(self, code, body):
            self.status_code, self._body, self.text = code, body, json.dumps(body)

        def json(self):
            return self._body

    calls = []

    class FakeHttp:
        def get_once(self, url, **kw):
            return self.get(url, **kw)

        def get(self, url, params=None, headers=None, **kw):
            calls.append((url, dict(params or {})))
            if url.endswith("/v2/listing/429"):
                return R(429, {})
            if url.endswith("/v2/listing/77"):
                return R(200, {"listing": {"id": "77", "description": "Cobertura com terraço e ofurô"}})
            if "/v2/listing/" in url:
                return R(200, {})                                             # id desconhecido: sem resposta útil
            if params.get("unitTypesV3") == "PENTHOUSE":
                return R(200, {"search": {"totalCount": 1, "result": {"listings": [pent]}}})
            return R(200, {"search": {"totalCount": 1, "result": {"listings": [ZAP_ITEM]}}})

    pent = copy.deepcopy(ZAP_ITEM)
    pent["listing"].update(id="88", unitTypes=["PENTHOUSE"])
    assert grupozap.parse_listing(pent, "zap", "aluguel").penthouse is True
    assert grupozap.parse_listing(ZAP_ITEM, "zap", "aluguel").penthouse is None
    assert grupozap.fetch_description(FakeHttp(), "zap", "77") == "Cobertura com terraço e ofurô"
    assert calls[-1][0] == "https://glue-api.zapimoveis.com.br/v2/listing/77"
    assert grupozap.fetch_description(FakeHttp(), "vivareal", "1") is None
    with pytest.raises(grupozap.RateLimited):
        grupozap.fetch_description(FakeHttp(), "zap", "429")
    L = Listing("zap", "77", "https://z/77", "aluguel", penthouse=True)
    assert details.water(details.fetch_description(FakeHttp(), L), True) == ["ofurô"]
    assert details.fetch_description(FakeHttp(), Listing("quintoandar", "1", "https://q/1", "aluguel")) is None

    grupozap._working_rung.clear(); grupozap._page_size.clear(); grupozap._sort.clear()
    base = Config(neighborhoods=["Vila Nova Conceição"], min_area=100, businesses=["aluguel"])
    assert {l.id for l in grupozap.fetch(FakeHttp(), base, "zap")} == {"2712345678"}
    wet = Config(neighborhoods=["Vila Nova Conceição"], min_area=100, businesses=["aluguel"], require_water=True)
    assert {l.id for l in grupozap.fetch(FakeHttp(), wet, "zap")} == {"2712345678", "88"}
    assert {l.id for l in grupozap.fetch(FakeHttp(), wet, "vivareal")} == {"2712345678"}   # Viva Real repete o estoque
    cfg = tmp_path / "c.yaml"
    cfg.write_text("bairros: [Jardim Paulista]\navisos:\n  exigir_agua_no_apto: true\n  descricoes_por_coleta: 40\n", encoding="utf-8")
    c = Config.load(cfg)
    assert c.require_water and c.desc_budget == 40 and not Config(neighborhoods=["X"]).require_water


def _water_cycle(tmp_path, monkeypatch, cfg, texts):
    from imoveis import dashboard, details
    monkeypatch.setattr(app, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(app, "CURRENT", tmp_path / "anuncios.json")
    monkeypatch.setattr(app, "REPORT", tmp_path / "ANUNCIOS.md")
    monkeypatch.setattr(dashboard, "CATALOG", tmp_path / "catalogo.json")
    monkeypatch.setattr(dashboard, "HISTORY", tmp_path / "historico.json")
    monkeypatch.setattr(dashboard, "OUTPUT", tmp_path / "dados.json")
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfg))
    monkeypatch.setattr(app.Http, "__init__", lambda self, *a, **k: None)
    read = []
    monkeypatch.setattr(details, "fetch_description", lambda http, l: (read.append(l.id), texts.get(l.id))[1])
    sent = []
    monkeypatch.setattr(app.Notifier, "send", lambda self, subj, items, footer="": sent.append((subj, items)))
    return sent, read


def test_alerts_require_water_in_unit(tmp_path, monkeypatch):
    """Só avisa com água no apartamento; descrição ainda não lida espera na fila; quem já estava no ar ganha aviso próprio."""
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=70, max_rent=20_000, alert_min_area=90, immediate=("aluguel",),
                 require_water=True, desc_budget=10)
    texts = {"z0": "Apartamento reformado, condomínio com piscina", "z1": "Cobertura duplex, terraço com ofurô e churrasqueira",
             "z2": "Suíte master com banheira de hidromassagem. Prédio com piscina.", "z3": None, "z5": "Varanda com jacuzzi"}
    sent, read = _water_cycle(tmp_path, monkeypatch, cfg, texts)

    def Z(i, **k):
        return Listing("zap", f"z{i}", f"https://z/z{i}", "aluguel", neighborhood="Itaim Bibi", address=f"Rua {chr(65 + i)} 1",
                       area=120 + i, price=10_000 + i, total_monthly=12_000 + i, bedrooms=3, **k)
    Q = lambda i, pool: Listing("quintoandar", f"q{i}", f"https://q/q{i}", "aluguel", neighborhood="Itaim Bibi", address=f"Av {i}",
                                area=130 + i, price=9_000 + i, total_monthly=11_000 + i, bedrooms=2, pool=pool)
    first = {"zap": [Z(0), Z(5)], "quintoandar": [Q(0, "predio")]}
    second = {"zap": [Z(0), Z(5), Z(1, penthouse=True), Z(2), Z(3)], "quintoandar": [Q(0, "predio"), Q(1, "apto"), Q(2, "predio")]}
    batches = iter([first, second, second, second])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))

    app.run()                                           # carga inicial: z5 já estava no ar e a descrição diz jacuzzi
    urls = lambda prefix: " ".join(t for s, items in sent if s.startswith(prefix) for t, _ in items)
    assert "https://z/z5" in urls("💧") and "https://z/z0" not in urls("💧") and "💧 Jacuzzi" in urls("💧")
    assert set(read) == {"z0", "z5"}
    sent.clear(); read.clear(); app.run()               # novos: z1 (ofurô) e q1 (piscina privativa do portal) avisam
    new = urls("🏠")
    assert "https://z/z1" in new and "https://q/q1" in new and "💧 Ofurô" in new and "💧 Piscina privativa" in new
    assert all(u not in new for u in ("https://z/z2", "https://z/z3", "https://q/q2", "https://z/z0"))
    assert set(read) == {"z1", "z2", "z3"}             # z0 e z5 já lidos; QuintoAndar não tem descrição
    state = json.loads((tmp_path / "state.json").read_text())
    assert state["agua_fila"] == ["zap:aluguel:z3"] and state["seen"]["zap:aluguel:z3"]["agua_n"] == 1
    assert state["seen"]["zap:aluguel:z2"]["agua"] == "" and state["seen"]["zap:aluguel:z1"]["agua"] == "ofurô"
    data = json.loads((tmp_path / "dados.json").read_text())
    water = {r["key"]: r["water"] for r in data["listings"]}
    assert water["zap:aluguel:z1"] == "ofurô" and water["quintoandar:aluguel:q1"] == "piscina privativa" and water["zap:aluguel:z2"] is None
    assert data["criteria"]["require_water"] is True and data["criteria"]["water_pending"] == 1

    texts["z3"] = "Linda cobertura com piscina privativa"   # a leitura que faltava chega na coleta seguinte
    sent.clear(); read.clear(); app.run()
    assert "https://z/z3" in urls("🏠") and read == ["z3"]
    sent.clear(); read.clear(); app.run()               # nada novo: não relê nem reavisa
    assert not sent and not read


def test_without_water_requirement_nothing_changes(tmp_path, monkeypatch):
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=70, max_rent=20_000, immediate=("aluguel",))
    sent, read = _water_cycle(tmp_path, monkeypatch, cfg, {})
    Z = lambda i: Listing("zap", f"z{i}", f"https://z/z{i}", "aluguel", neighborhood="Itaim Bibi", address=f"Rua {i}",
                          area=120 + i, price=10_000, total_monthly=12_000 + i, bedrooms=3)
    batches = iter([{"zap": [Z(0)]}, {"zap": [Z(0), Z(1)]}])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run(); sent.clear(); app.run()
    assert "https://z/z1" in sent[0][1][0][0] and not read and "💧" not in sent[0][1][0][0]
    assert "agua_fila" not in json.loads((tmp_path / "state.json").read_text())


def test_area_change_is_silent_initial_load(tmp_path, monkeypatch):
    """Área redesenhada: o que passa a ser visto por causa disso entra calado (já estava no ar), sem virar "novo"."""
    small = [[-23.58, -46.69], [-23.58, -46.67], [-23.60, -46.67], [-23.60, -46.69]]
    big = [[-23.56, -46.69], [-23.56, -46.67], [-23.60, -46.67], [-23.60, -46.69]]
    cfgs = {"v": Config(neighborhoods=["Itaim Bibi"], min_area=70, max_rent=20_000, immediate=("aluguel",), area_polygon=small)}
    sent, _ = _water_cycle(tmp_path, monkeypatch, cfgs["v"], {})
    monkeypatch.setattr(app.Config, "load", classmethod(lambda c: cfgs["v"]))
    A = lambda i, lat: Listing("zap", f"a{i}", f"https://z/a{i}", "aluguel", neighborhood="Itaim Bibi", address=f"Rua {i}",
                               area=120 + i, price=10_000, total_monthly=12_000 + i, bedrooms=3, lat=lat, lon=-46.68)
    batches = iter([{"zap": [A(0, -23.59)]}, {"zap": [A(0, -23.59), A(1, -23.59)]},
                    {"zap": [A(0, -23.59), A(1, -23.59), A(2, -23.57)]}, {"zap": [A(0, -23.59), A(1, -23.59), A(2, -23.57), A(3, -23.57)]}])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run(); sent.clear(); app.run()
    assert "https://z/a1" in sent[0][1][0][0]            # mesma área: novo avisa
    cfgs["v"] = Config(neighborhoods=["Itaim Bibi"], min_area=70, max_rent=20_000, immediate=("aluguel",), area_polygon=big)
    sent.clear(); app.run()
    assert not sent                                      # a2 só apareceu porque a área cresceu
    assert json.loads((tmp_path / "state.json").read_text())["seen"]["zap:aluguel:a2"]["initial"] is True
    sent.clear(); app.run()
    assert "https://z/a3" in sent[0][1][0][0]            # na coleta seguinte, novo volta a avisar


def test_description_reading_backs_off_when_api_rate_limits(tmp_path, monkeypatch):
    """API de detalhe com 429: espera e segue; na 4ª vez para por esta coleta, sem gastar as tentativas do anúncio."""
    from imoveis import details
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=70, max_rent=20_000, immediate=("aluguel",), require_water=True, desc_budget=50)
    sent, _ = _water_cycle(tmp_path, monkeypatch, cfg, {})
    calls, naps = [], []

    def fetch(http, l):
        calls.append(l.id)
        if len(calls) > 2:
            raise grupozap.RateLimited("zap")
        return "Terraço com ofurô"
    monkeypatch.setattr(details, "fetch_description", fetch)
    monkeypatch.setattr(app.time, "sleep", lambda s: naps.append(s))
    Z = lambda i: Listing("zap", f"z{i}", f"https://z/z{i}", "aluguel", neighborhood="Itaim Bibi", address=f"Rua {i}",
                          area=120 + i, price=10_000, total_monthly=12_000 + i, bedrooms=3)
    monkeypatch.setattr(app, "collect", lambda c, s: ({"zap": [Z(i) for i in range(10)]}, {}))
    app.run()
    seen = json.loads((tmp_path / "state.json").read_text())["seen"]
    assert len(calls) == 6 and naps == [app.WATER_PAUSE] * 3            # 2 lidas, 4 recusas, 3 esperas
    assert sum("agua" in v for v in seen.values()) == 2 and not any("agua_n" in v for v in seen.values())


def test_watched_building_alerts_regardless_of_filters(tmp_path, monkeypatch):
    """20/12: prédio acompanhado avisa anúncio novo e queda de preço mesmo fora do orçamento e dos demais filtros."""
    watched = [{"nome": "Rua Urussuí 110 (Itaim)", "endereco": "Rua Urussuí 110", "lat": -23.58456, "lon": -46.67695, "raio_m": 35}]
    cfg = Config(neighborhoods=["Itaim Bibi"], min_area=70, max_rent=12_000, alert_min_area=80, alert_min_bedrooms=2,
                 immediate=("aluguel",), require_furnished=True, require_water=True, price_drop_pct=5, watched=watched)
    sent, read = _water_cycle(tmp_path, monkeypatch, cfg, {"w1": "Cobertura duplex com piscina privativa na varanda", "w2": "Duplex", "o1": ""})

    def Z(i, addr, total, **k):
        return Listing("zap", i, f"https://z/{i}", "aluguel", neighborhood="Itaim Bibi", address=addr, area=90, price=total - 2000,
                       total_monthly=total, bedrooms=1, **k)
    q = Listing("quintoandar", "q1", "https://q/q1", "aluguel", neighborhood="Itaim Bibi", address="Rua Urussuí", area=95,
                price=9000, total_monthly=11_000, bedrooms=1, lat=-23.58470, lon=-46.67700)                    # ~16 m do prédio
    far = Listing("quintoandar", "q2", "https://q/q2", "aluguel", neighborhood="Itaim Bibi", address="Rua Urussuí", area=95,
                  price=9000, total_monthly=11_000, bedrooms=1, lat=-23.58650, lon=-46.67800)                  # ~240 m
    assert cfg.watched_building(Z("x", "Rua Urussuí 110", 1)) and cfg.watched_building(Z("x", "R. Urussui, 110 - apto 12", 1)) is None
    assert cfg.watched_building(Z("x", "Rua Urussuí 1100", 1)) is None and cfg.watched_building(Z("x", "Rua Urussuí 271", 1)) is None
    assert cfg.watched_building(q) == "Rua Urussuí 110 (Itaim)" and cfg.watched_building(far) is None
    assert cfg.watched_building(Z("x", "Rua Urussuí", 1, lat=-23.58456, lon=-46.67695, geo_approx=True)) is None   # localização aproximada não vale
    base = [Z("b0", "Rua Tabapuã 500", 9000)]
    qbase = Listing("quintoandar", "q0", "https://q/q0", "aluguel", neighborhood="Itaim Bibi", address="Rua Tabapuã", area=90,
                    price=7000, total_monthly=9000, bedrooms=2)
    batches = iter([{"zap": base, "quintoandar": [qbase]},
                    {"zap": base + [Z("w1", "Rua Urussuí 110", 14_450), Z("w2", "Rua Urussuí 110", 7_450), Z("o1", "Rua Urussuí 271", 9_000)],
                     "quintoandar": [qbase, q, far]},
                    {"zap": base + [Z("w1", "Rua Urussuí 110", 13_000), Z("w2", "Rua Urussuí 110", 7_400), Z("o1", "Rua Urussuí 271", 8_000)],
                     "quintoandar": [qbase, q, far]}])
    monkeypatch.setattr(app, "collect", lambda c, s: (next(batches), {}))
    app.run(); sent.clear(); app.run()
    assert [s for s, _ in sent] == ["🏢 3 novidades em prédio que você acompanha"]
    text = "\n".join(t for _, items in sent for t, _ in items)
    assert all(u in text for u in ("https://z/w1", "https://z/w2", "https://q/q1")) and "https://z/o1" not in text and "https://q/q2" not in text
    assert "Novo em Rua Urussuí 110 (Itaim) · 💧 Piscina privativa" in text
    sent.clear(); app.run()                                # w1 caiu 10%: avisa; w2 caiu 0,7% e o1 não é do prédio: não
    assert [s for s, _ in sent] == ["🏢 1 novidade em prédio que você acompanha"]
    assert "baixou de R$ 14.450 para R$ 13.000 (−10%)" in sent[0][1][0][0] and "https://z/w1" in sent[0][1][0][0]
