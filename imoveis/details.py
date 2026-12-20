"""Detalhes de anúncio buscados só para quem vai gerar aviso: descrição e destaques (andar alto, vista livre,
perto de parque). O ar-condicionado é lido (air_conditioning) e aparece no painel, mas não é destaque de aviso.

Ar-condicionado e vista livre também vêm das comodidades da busca (ZAP/Viva Real: AIR_CONDITIONING;
QuintoAndar: AR_CONDICIONADO e VISTA_LIVRE), sem baixar a página. As APIs de busca não trazem a descrição; a página do anúncio no ZAP traz a do anunciante (1–2 mil caracteres).
O QuintoAndar só tem um texto padrão do portal e o Viva Real bloqueia a página (403): nesses, o destaque usa só o
andar informado na busca (ZAP/Viva Real; vem em menos da metade dos anúncios).
"""
from __future__ import annotations

import json
import re

from . import geo
from .common import Listing
from .http import Http
from .sources import grupozap

PATTERNS = {
    "andar alto": re.compile(r"andar(es)?\s+alt[oa]s?|alt[oí]ssim[oa]\s+andar|últimos?\s+andar|andar\s+elevado|cobertura", re.I),
    "vista livre": re.compile(r"vista\s+(livre|definitiva|panor[aâ]mica|eterna|desimpedida|aberta|para\s+o\s+parque|do\s+parque|"
                              r"para\s+o\s+ibirapuera|indevass[aá]vel|privilegiada)|sem\s+(prédio|vizinho)s?\s+(na\s+)?frente", re.I),
}
HIGH_FLOOR = 10
# Lazer. Do apartamento (conta como destaque): piscina privativa, churrasqueira na varanda. Do prédio (só ⭐ extra
# em quem já tem destaque): qualquer outra menção. "sem piscina" não conta.
LEISURE_APTO = {
    "piscina": re.compile(r"piscinas?\s+(privativas?|exclusivas?|pr[óo]prias?|particular)|piscinas?\s+(na|no|da|do)\s+"
                          r"(cobertura|terra[çc]o|varanda|apartamento|unidade|sacada)", re.I),
    "churrasqueira": re.compile(r"churrasqueiras?\s+(na|no|da|do)\s+(varanda|terra[çc]o|sacada|apartamento|unidade|cobertura)|"
                                r"(varanda|sacada|terra[çc]o)\s+gourmet\s+(com|e)\s+churrasqueira|"
                                r"churrasqueiras?\s+(privativas?|pr[óo]prias?|exclusivas?)", re.I),
}
LEISURE_ANY = {
    "piscina": re.compile(r"\bpiscinas?\b", re.I),
    "churrasqueira": re.compile(r"\bchurrasqueiras?\b", re.I),
}
LEISURE_TAG = {("piscina", "apto"): "piscina privativa", ("churrasqueira", "apto"): "churrasqueira na varanda",
               ("piscina", "predio"): "piscina no prédio", ("churrasqueira", "predio"): "churrasqueira no prédio"}


def mentions(text: str | None, pat: re.Pattern) -> bool:
    """Alguma menção que não seja negada logo antes ("sem piscina", "não possui churrasqueira")."""
    return any(not AC_NEG.search(text[max(0, m.start() - 25):m.start()]) for m in pat.finditer(text or ""))
# Ar-condicionado: instalado × só infraestrutura (tubulação/ponto/preparado); "sem ar" não conta.
AC = re.compile(r"ar[\s-]*condicionados?|ar\s+central|\bsplits?\b|climatizad[oa]s?|\bvrf\b", re.I)
AC_INFRA = re.compile(r"(infra[\s-]*(estrutura)?|preparad[oa]s?|pr[ée][\s-]*(instala\w*|disposi\w*)|pontos?|tubula\w*|"
                      r"previs[ãa]o|espera)\s+(completa\s+|pronta\s+)?(para|p/|de|do|com)?\s*(o\s+|os\s+)?$", re.I)
AC_NEG = re.compile(r"\b(sem|n[ãa]o\s+(tem|possui|h[áa]))\s+(o\s+)?$", re.I)


def air_conditioning(text: str | None) -> str | None:
    """'ar-condicionado' se alguma menção é de aparelho; 'infra para ar-condicionado' se só há preparação."""
    kinds, infra_end = set(), -99
    for m in AC.finditer(text or ""):
        before = text[max(0, m.start() - 45):m.start()]
        if AC_NEG.search(before):
            continue
        # "preparado para ar-condicionado split": o "split" logo depois ainda é a mesma infraestrutura
        same_phrase = m.start() - infra_end <= 12 and not re.search(r"[.;!\n]", text[infra_end:m.start()])
        if AC_INFRA.search(before) or same_phrase:
            kinds.add("infra"); infra_end = m.end()
        else:
            kinds.add("ar")
    return "ar-condicionado" if "ar" in kinds else "infra para ar-condicionado" if kinds else None


def descriptions(html: str) -> list[str]:
    out = []
    for m in re.finditer(r'"description"\s*:\s*"((?:[^"\\]|\\.){20,6000})"', html):
        try:
            out.append(json.loads('"' + m.group(1) + '"'))
        except Exception:
            out.append(m.group(1))
    return sorted(set(out), key=len, reverse=True)


def fetch_description(http: Http, l: Listing) -> str | None:
    """Descrição do anunciante. ZAP e Viva Real: API de detalhe; se ela não responder, a página do anúncio (só ZAP).
    None = não foi possível ler agora; "" = lido, sem descrição. Se a API pedir para ir mais devagar, levanta
    grupozap.RateLimited (quem chama decide: esperar, ou tentar a página com fetch_page)."""
    if l.source not in ("zap", "vivareal"):
        return None
    text = grupozap.fetch_description(http, l.source, l.id)
    return text if text is not None else fetch_page(http, l)


def fetch_page(http: Http, l: Listing) -> str | None:
    """Descrição lida da página do anúncio (só ZAP; o Viva Real bloqueia). Dá 403 em cerca de metade das vezes."""
    if l.source != "zap":
        return None
    try:
        r = http.get(l.url, retries=1, timeout=20)
    except Exception:
        return None
    if r.status_code != 200:
        return None
    ds = descriptions(r.text)
    return "\n".join(ds[:3]) if ds else None   # a maior costuma ser a do anunciante; as outras são resumos do portal


# --- Água no próprio apartamento: piscina, ofurô, jacuzzi ou spa privativos ------------------------------------
# Lido da descrição do anunciante, frase a frase (sondagem de 20/12 com 37 descrições do ZAP). O contexto mais
# próximo decide: "terraço com piscina" é do apartamento; "condomínio com piscina", do prédio; "suíte com
# hidromassagem" é banheira e não conta. O resumo automático do portal ("Coberturas para alugar com 3 quartos e
# Piscina, 241 m² por R$ …") repete a comodidade do prédio e é ignorado.
WATER = re.compile(r"(?P<piscina>\bpiscinas?\b)|(?P<ofuro>\bofur[ôo]s?\b)|(?P<jacuzzi>\bjacuzz?is?\b)|(?P<spa>\bspas?\b)|"
                   r"(?P<hidro>\bhidro(massage(m|ns))?\b|\bwhirlpool\b)", re.I)
WATER_TAG = {"piscina": "piscina privativa", "ofuro": "ofurô", "jacuzzi": "jacuzzi", "spa": "spa privativo",
             "hidro": "hidromassagem na área externa"}
W_PRIVATE = r"privativ[oa]s?|exclusiv[oa]s?|pr[óo]pri[oa]s?|particular(es)?|individua(l|is)"
W_BUILDING = (r"condom[íi]nios?|pr[ée]dios?|edif[íi]cios?|empreendimentos?|lazer|[áa]reas?\s+comu(m|ns)|(infra[\s-]*)?estrutura|"
              r"clube|torres?|moradores|residencial")
W_OUTDOOR = (r"terra[çc]os?|coberturas?|varand\w+|sacad\w+|rooftop|[áa]rea\s+externa|quintal|garden|"
             r"(piso|pavimento|andar)\s+superior")
W_OUTDOOR_WEAK = r"deck|sol[áa]rium|jardim"     # também são itens de lazer do prédio: só valem sem contexto de prédio
W_BATH = r"su[íi]tes?|banheiros?|banho|lavabo|closet|dormit[óo]rios?|quartos?"
W_UNIT = re.compile(r"\b(im[óo]vel|apartamento|apto|unidade|cobertura|duplex|triplex|penthouse)\b", re.I)
W_CTX = re.compile(rf"(?P<priv>{W_PRIVATE})|(?P<build>{W_BUILDING})|(?P<out>{W_OUTDOOR})|(?P<weak>{W_OUTDOOR_WEAK})|(?P<bath>{W_BATH})", re.I)
# Não instalado ou negado: "sem piscina", "infraestrutura pronta para instalação de uma jacuzzi", "espaço para ofurô".
W_NEG = re.compile(r"(\bsem|\bn[ãa]o\s+(tem|possui|h[áa])|instala[çc][ãa]o\s+de|preparad[oa]s?\s+para|previs[ãa]o\s+(de|para)|"
                   r"pontos?\s+(de|para)|espa[çc]o\s+para|possibilidade\s+de|op[çc][ãa]o\s+de)\s+(um|uma|o|a|os|as)?\s*$", re.I)
PORTAL_SUMMARY = re.compile(r"\bpara\s+(alugar|comprar)\b.*\bm²\s+por\s+R\$|[àa]\s+venda\b.*\bm²\s+por\s+R\$|Entre em contato com", re.I)
W_SENTENCE = re.compile(r"[.!?;\n•✔✅➡]+|\s[-–—]\s")


def _water_level(sent: str, m: re.Match, penthouse: bool) -> str | None:
    """'apto', 'predio' ou None (banheira no banheiro, não instalado, sem pista) para uma menção dentro da frase."""
    kind = m.lastgroup
    before, after = sent[max(0, m.start() - 160):m.start()], sent[m.end():m.end() + 90]
    if W_NEG.search(before):
        return None
    ctx = lambda text: [c for c in W_CTX.finditer(text) if not (kind == "piscina" and c.lastgroup == "bath")]
    near = next(iter(ctx(after[:40])), None)                 # "piscina privativa", "piscina do condomínio"
    if near and near.lastgroup in ("priv", "build"):
        return "apto" if near.lastgroup == "priv" else "predio"
    # Prédio citado só como endereço ("cobertura no Edifício X, com terraço e piscina") não é contexto de lazer.
    locative = lambda c: c.lastgroup == "build" and re.search(r"\b(n[oa]s?|d[oa]s?|em|neste|nesse)\s+(\w+\s+)?$", before[:c.start()], re.I)
    prior = [c for c in ctx(before) if not locative(c)]
    has_building = any(c.lastgroup == "build" for c in prior + ctx(after))
    last_build = max((c.start() for c in prior if c.lastgroup == "build"), default=-1)
    if last_build >= 0:    # frase de lazer do prédio ("Condomínio com piscina na cobertura, academia e spa"), salvo "privativo" depois
        return "apto" if any(c.lastgroup == "priv" and c.start() > last_build for c in prior) else "predio"
    for c in list(reversed(prior)) + ctx(after):              # contexto mais próximo: antes da menção, depois dela
        g = c.lastgroup
        if g == "weak":
            if has_building:
                continue
            g = "out"
        return {"priv": "apto", "out": "apto", "build": "predio", "bath": None}[g]
    # Sem pista na frase: ofurô e jacuzzi quase sempre são do apartamento; piscina só se a frase fala da unidade
    # de uma cobertura ("O imóvel possui piscina"); spa e hidromassagem soltos ficam de fora.
    if kind in ("ofuro", "jacuzzi"):
        return "apto"
    if kind == "piscina":
        return "apto" if penthouse and W_UNIT.search(before) else "predio"
    return None


def water(text: str | None, penthouse: bool = False) -> list[str]:
    """Água no próprio apartamento segundo a descrição: ["piscina privativa", "ofurô", …] ou []."""
    lines = [ln for ln in (text or "").split("\n") if not PORTAL_SUMMARY.search(ln)]
    found = []
    for sent in W_SENTENCE.split("\n".join(lines)):
        for m in WATER.finditer(sent or ""):
            if _water_level(sent, m, penthouse) == "apto" and WATER_TAG[m.lastgroup] not in found:
                found.append(WATER_TAG[m.lastgroup])
    if len(found) > 1 and "hidromassagem na área externa" in found:
        found.remove("hidromassagem na área externa")          # "piscina com hidromassagem": é a mesma piscina
    return sorted(found, key=list(WATER_TAG.values()).index)


def water_label(pool: str | None, cached: str | None) -> str | None:
    """Rótulo final: comodidade do portal (QuintoAndar: piscina privativa) + o que a descrição disse (cached)."""
    tags = (["piscina privativa"] if pool == "apto" else []) + [t for t in (cached or "").split(" · ") if t]
    return " · ".join(dict.fromkeys(tags)) or None


def leisure(l: Listing, text: str | None) -> dict:
    """{"piscina"|"churrasqueira": "apto"|"predio"}: dados da busca e, se houver, a descrição (o do apartamento prevalece)."""
    out = {}
    for name, flag in (("piscina", "pool"), ("churrasqueira", "bbq")):
        api = getattr(l, flag, None)
        if api == "apto" or mentions(text, LEISURE_APTO[name]):
            out[name] = "apto"
        elif api == "predio" or mentions(text, LEISURE_ANY[name]):
            out[name] = "predio"
    return out


def extras(l: Listing, text: str | None, kinds: frozenset | None = None) -> list[str]:
    """Marcas que não contam como destaque (lazer do prédio): só aparecem junto de um destaque."""
    return [LEISURE_TAG[n, v] for n, v in leisure(l, text).items()
            if v == "predio" and not (kinds and f"{n}_predio" in kinds)]


# Destaques configuráveis (avisos.destaques no config.yaml). Sem a lista: andar alto, vista livre, parque e lazer do apto.
DEFAULT_KINDS = frozenset({"andar_alto", "vista_livre", "parque", "piscina_apto", "churrasqueira_apto"})


def counts(name: str, level: str, kinds: frozenset) -> bool:
    """Lazer conta como destaque? O do prédio conta se configurado; o do apto também conta nesse caso (é melhor)."""
    return f"{name}_{level}" in kinds or (level == "apto" and f"{name}_predio" in kinds)


def highlights(l: Listing, text: str | None, park_max_m: float = 0, kinds: frozenset | None = None) -> list[str]:
    """Destaques que contam para os avisos: andar alto, vista livre, piscina, churrasqueira e perto de parque
    (ar-condicionado não conta). kinds limita quais contam (None = DEFAULT_KINDS)."""
    kinds = DEFAULT_KINDS if kinds is None else kinds
    tags = []
    if "andar_alto" in kinds and l.floor and l.floor >= HIGH_FLOOR:
        tags.append(f"andar alto ({l.floor}º)")
    if "vista_livre" in kinds and getattr(l, "free_view", False):
        tags.append("vista livre")
    for name, pat in PATTERNS.items():
        if name.replace(" ", "_") in kinds and text and pat.search(text) and not any(t.startswith(name) for t in tags):
            tags.append(name)
    for name, level in leisure(l, text).items():
        if counts(name, level, kinds):
            tags.append(LEISURE_TAG[name, level])
    if "parque" not in kinds:
        park_max_m = 0
    park = geo.nearest_park(l.lat, l.lon, park_max_m)
    if park:
        tags.append(f"perto do {park[0]} ({round(park[1] / 50) * 50:.0f} m)" if park[1] else f"no {park[0]}")
    return tags
