"""Cálculos da página "Icatu": posição de cada fundo Icatu frente aos pares.

Reaproveita (só importando) funções de services.py. Rentabilidade, volatilidade,
Sharpe e captação são agregados no banco, filtrando pelos fundos do grupo.
Drawdown e séries acumuladas são calculados em Python sobre a série
(cnpj, dt, ret_dia) apenas dos fundos do grupo.
"""

import bisect
import hashlib
import math
from datetime import timedelta

from django.core.cache import cache
from django.db.models import Avg, F, Max, Min, Q, StdDev, Sum, Value
from django.db.models.functions import Coalesce, Exp, Ln

from . import services
from .models import GoldRetornoDiario

CACHE_TTL = 600  # 10 minutos
PREFIXO = "icatu:"
MIN_RANKING = 5
RAIZ_252 = math.sqrt(252)
# Fundo sem cota há mais de N dias antes de dt_ref é tratado como encerrado
# (histórico incompleto no fim da janela), e não entra no ranking.
TOLERANCIA_FIM_DIAS = 7

GRUPOS = {"classe_xp": "Classe XP", "classe_anbima": "Classe Anbima"}
JANELAS_ICATU = [
    ("mes", "Mês"),
    ("3m", "3M"),
    ("ano", "Ano"),
    ("12m", "12M"),
    ("inicio", "Desde o início"),
]
JANELA_PADRAO = "12m"

# (chave, rótulo, maior é melhor?, formato)
METRICAS = [
    ("rentab", "Rentabilidade", True, "pct"),
    ("pct_cdi", "% CDI", True, "pct"),
    ("vol", "Volatilidade a.a.", False, "pct"),
    ("sharpe", "Sharpe", True, "num"),
    ("dd", "Máx. drawdown", True, "pct"),
    ("capt", "Captação líquida", True, "mi"),
]
SENTIDO = {chave: maior for chave, _, maior, _ in METRICAS}
METRICA_VAZIA = {"rentab": None, "pct_cdi": None, "vol": None, "sharpe": None, "capt": None}


# ---------------------------------------------------------------------------
# Funções puras
# ---------------------------------------------------------------------------

def inicios_janelas_icatu(dt_ref):
    """Janelas da página principal mais a de 12M (dt > dt_ref − 12 meses)."""
    base = services.inicios_janelas(dt_ref)
    base["12m"] = services.subtrair_meses(dt_ref, 12) + timedelta(days=1)
    return {chave: base[chave] for chave, _ in JANELAS_ICATU}


def elegivel(dt_inicio, dt_fim, inicio_janela, dt_ref):
    """O fundo entra no ranking se começou até o início da janela e segue ativo."""
    if dt_inicio is None or dt_fim is None:
        return False
    if inicio_janela is not None and dt_inicio > inicio_janela:
        return False
    return dt_fim >= dt_ref - timedelta(days=TOLERANCIA_FIM_DIAS)


def quantil(valores, q):
    """Quantil com interpolação linear (equivalente ao padrão do numpy)."""
    v = sorted(x for x in valores if x is not None)
    if not v:
        return None
    pos = (len(v) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def ranking(valores, maior_melhor=True, minimo=MIN_RANKING):
    """Posição, percentil e quartil de cada id em {id: valor}.

    1 é o melhor na posição e no quartil; 100 é o melhor no percentil. Empates
    recebem a mesma posição. Valores nulos ficam de fora. Com menos de `minimo`
    valores, posição/percentil/quartil vêm nulos (grupo pequeno).
    """
    itens = [(k, v) for k, v in valores.items() if v is not None]
    n = len(itens)
    itens.sort(key=lambda kv: kv[1], reverse=maior_melhor)
    out, pos = {}, 0
    for i, (k, v) in enumerate(itens):
        if i == 0 or v != itens[i - 1][1]:
            pos = i + 1
        if n < minimo:
            out[k] = {"pos": None, "n": n, "percentil": None, "quartil": None}
        else:
            out[k] = {
                "pos": pos,
                "n": n,
                "percentil": 100.0 if n == 1 else (n - pos) / (n - 1) * 100,
                "quartil": min(4, (pos - 1) * 4 // n + 1),
            }
    return out


def max_drawdown(retornos):
    """min(idx / pico − 1) com idx = Π(1 + r) começando em 1 e pico inicial 1."""
    if not retornos:
        return None
    idx = pico = 1.0
    pior = 0.0
    for r in retornos:
        idx *= 1 + r
        pico = max(pico, idx)
        pior = min(pior, idx / pico - 1)
    return pior


def faixa_acumulados(series):
    """Mediana, P25 e P75, data a data, dos ACUMULADOS de várias séries alinhadas.

    Não é o acumulado da mediana diária: em cada posição pega os valores já
    acumulados de cada série (ignorando nulos) e tira os quantis.
    """
    if not series:
        return [], [], []
    med, p25, p75 = [], [], []
    for valores in zip(*series):
        med.append(quantil(valores, 0.5))
        p25.append(quantil(valores, 0.25))
        p75.append(quantil(valores, 0.75))
    return med, p25, p75


def anualizar_vol(desvio):
    return None if desvio is None else desvio * RAIZ_252


def sharpe(media_excesso, desvio_excesso):
    if media_excesso is None or not desvio_excesso:
        return None
    return media_excesso / desvio_excesso * RAIZ_252


def diferenca(valor, mediana, maior_melhor):
    """(fundo − mediana, fundo é melhor?) respeitando o sentido da métrica."""
    if valor is None or mediana is None:
        return None, None
    d = valor - mediana
    if d == 0:
        return d, None
    return d, (d > 0) == maior_melhor


def _chave(*partes):
    bruto = "|".join("" if p is None else str(p) for p in partes)
    return PREFIXO + hashlib.md5(bruto.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Consultas (com cache próprio, prefixo "icatu:")
# ---------------------------------------------------------------------------

def obter_serie_cdi():
    chave = PREFIXO + "serie_cdi"
    serie = cache.get(chave)
    if serie is None:
        linhas = (
            GoldRetornoDiario.objects.filter(cdi_dia__isnull=False)
            .values("dt")
            .annotate(cdi=Max("cdi_dia"))
            .order_by("dt")
        )
        serie = services.SerieCDI([(l["dt"], l["cdi"]) for l in linhas])
        cache.set(chave, serie, CACHE_TTL)
    return serie


def obter_cadastro():
    """Última linha de cada fundo (cadastro e PL atual) e a primeira data dele."""
    chave = PREFIXO + "cadastro"
    cad = cache.get(chave)
    if cad is not None:
        return cad
    inicios = dict(
        GoldRetornoDiario.objects.values("cnpj").annotate(i=Min("dt")).order_by().values_list("cnpj", "i")
    )
    fundos = {}
    for u in (
        GoldRetornoDiario.objects.order_by("cnpj", "-dt")
        .distinct("cnpj")
        .values("cnpj", "dt", "pl", "nome_fundo", "gestor", "classe_xp", "classe_anbima", "is_icatu")
    ):
        fundos[u["cnpj"]] = {
            "cnpj": u["cnpj"],
            "nome": u["nome_fundo"] or services.fmt_cnpj(u["cnpj"]),
            "gestor": u["gestor"] or "",
            "classe_xp": u["classe_xp"],
            "classe_anbima": u["classe_anbima"],
            "icatu": bool(u["is_icatu"]),
            "pl": u["pl"],
            "inicio": inicios.get(u["cnpj"]),
            "fim": u["dt"],
        }
    dt_ref = max((f["fim"] for f in fundos.values()), default=None)
    icatu = sorted((c for c, f in fundos.items() if f["icatu"]), key=lambda c: fundos[c]["pl"] or 0, reverse=True)
    cad = {"dt_ref": dt_ref, "fundos": fundos, "icatu": icatu}
    cache.set(chave, cad, CACHE_TTL)
    return cad


def nome_grupo(valor):
    return valor or services.SEM_CLASSE


def membros_grupo(cad, tipo, valor):
    return [c for c, f in cad["fundos"].items() if f[tipo] == valor]


def metricas_grupo(tipo, valor):
    """Rentab., % CDI, vol, Sharpe e captação de cada fundo do grupo, por janela.

    Uma query agrupada por cnpj, filtrada pelos fundos do grupo.
    """
    chave = _chave("metricas", tipo, valor)
    dados = cache.get(chave)
    if dados is not None:
        return dados
    cad = obter_cadastro()
    serie = obter_serie_cdi()
    membros = membros_grupo(cad, tipo, valor)
    inicios = inicios_janelas_icatu(cad["dt_ref"])

    um = Value(1.0)
    excesso = F("ret_dia") - Coalesce(F("cdi_dia"), Value(0.0))
    aggs = {}
    for k, ini in inicios.items():
        filtro = services.FILTRO_BASE if ini is None else services.FILTRO_BASE & Q(dt__gte=ini)
        aggs[f"r_{k}"] = Exp(Sum(Ln(F("ret_dia") + um), filter=filtro)) - um
        aggs[f"v_{k}"] = StdDev("ret_dia", sample=True, filter=filtro)
        aggs[f"em_{k}"] = Avg(excesso, filter=filtro)
        aggs[f"ed_{k}"] = StdDev(excesso, sample=True, filter=filtro)
        aggs[f"c_{k}"] = Sum("captacao_liq", filter=filtro)
    linhas = GoldRetornoDiario.objects.filter(cnpj__in=membros).values("cnpj").annotate(**aggs).order_by()

    metricas = {}
    for l in linhas:
        f = cad["fundos"][l["cnpj"]]
        primeiro_ret = f["inicio"] + timedelta(days=1)
        por_janela = {}
        for k, ini in inicios.items():
            rentab = l[f"r_{k}"]
            ini_cdi = primeiro_ret if ini is None else max(ini, primeiro_ret)
            cdi = serie.periodo(ini_cdi, f["fim"]) if rentab is not None else None
            por_janela[k] = {
                "rentab": rentab,
                "pct_cdi": services.pct_do_cdi(rentab, cdi),
                "vol": anualizar_vol(l[f"v_{k}"]),
                "sharpe": sharpe(l[f"em_{k}"], l[f"ed_{k}"]),
                "capt": l[f"c_{k}"],
            }
        metricas[l["cnpj"]] = por_janela
    dados = {"membros": membros, "metricas": metricas}
    cache.set(chave, dados, CACHE_TTL)
    return dados


def series_grupo(tipo, valor):
    """{cnpj: (datas, retornos)} de todos os fundos do grupo (filtro base)."""
    chave = _chave("series", tipo, valor)
    dados = cache.get(chave)
    if dados is not None:
        return dados
    cad = obter_cadastro()
    membros = membros_grupo(cad, tipo, valor)
    dados = {c: ([], []) for c in membros}
    for cnpj, dt, ret in (
        GoldRetornoDiario.objects.filter(services.FILTRO_BASE, cnpj__in=membros)
        .values_list("cnpj", "dt", "ret_dia")
        .order_by("cnpj", "dt")
    ):
        dados[cnpj][0].append(dt)
        dados[cnpj][1].append(ret)
    cache.set(chave, dados, CACHE_TTL)
    return dados


def _recorte(serie_fundo, inicio):
    datas, rets = serie_fundo
    i = 0 if inicio is None else bisect.bisect_left(datas, inicio)
    return datas[i:], rets[i:]


def analisar_grupo(tipo, valor, janela, com_dd=True):
    """Linhas do grupo na janela, com elegibilidade, rankings e quantis."""
    chave = _chave("grupo", tipo, valor, janela, com_dd)
    dados = cache.get(chave)
    if dados is not None:
        return dados
    cad = obter_cadastro()
    g = metricas_grupo(tipo, valor)
    series = series_grupo(tipo, valor) if com_dd else None
    ini = inicios_janelas_icatu(cad["dt_ref"])[janela]

    linhas = []
    for c in g["membros"]:
        f = cad["fundos"][c]
        m = g["metricas"].get(c, {}).get(janela, METRICA_VAZIA)
        linha = {
            "cnpj": c, "nome": f["nome"], "gestor": f["gestor"], "icatu": f["icatu"],
            "pl": f["pl"], "inicio": f["inicio"].isoformat() if f["inicio"] else None,
            **m,
        }
        if com_dd:
            linha["dd"] = max_drawdown(_recorte(series.get(c, ([], [])), ini)[1])
        linha["elegivel"] = m["rentab"] is not None and elegivel(f["inicio"], f["fim"], ini, cad["dt_ref"])
        linhas.append(linha)

    metricas = METRICAS if com_dd else [m for m in METRICAS if m[0] == "rentab"]
    stats = {}
    for chave_m, _, maior, _ in metricas:
        valores = {l["cnpj"]: l.get(chave_m) for l in linhas if l["elegivel"]}
        rk = ranking(valores, maior)
        for l in linhas:
            l.setdefault("rank", {})[chave_m] = rk.get(l["cnpj"])
        vs = [v for v in valores.values() if v is not None]
        stats[chave_m] = {"mediana": quantil(vs, 0.5), "p25": quantil(vs, 0.25), "p75": quantil(vs, 0.75)}

    n_eleg = sum(1 for l in linhas if l["elegivel"])
    dados = {"linhas": linhas, "stats": stats, "n_total": len(linhas), "n_elegiveis": n_eleg,
             "pequeno": n_eleg < MIN_RANKING, "inicio_janela": ini}
    cache.set(chave, dados, CACHE_TTL)
    return dados


# ---------------------------------------------------------------------------
# Saídas da página e dos endpoints
# ---------------------------------------------------------------------------

def _status_celula(linha, analise):
    if linha is None or linha.get("rentab") is None:
        return "sem", "Sem dados na janela"
    if not linha["elegivel"]:
        return "fora", "Fora do ranking (histórico incompleto)"
    if analise["pequeno"]:
        return "pequeno", "Grupo pequeno para ranking"
    r = linha["rank"]["rentab"]
    return f"q{r['quartil']}", f"#{r['pos']} de {r['n']} · {r['quartil']}º quartil"


def mapa_quartis():
    """Uma linha por fundo Icatu × 5 janelas, com o quartil no grupo classe_xp."""
    chave = PREFIXO + "mapa"
    mapa = cache.get(chave)
    if mapa is not None:
        return mapa
    cad = obter_cadastro()
    linhas, placar = [], {"q1": 0, "q2": 0, "q3": 0, "q4": 0, "outros": 0}
    for c in cad["icatu"]:
        f = cad["fundos"][c]
        celulas, n_total = [], 0
        for k, rotulo in JANELAS_ICATU:
            a = analisar_grupo("classe_xp", f["classe_xp"], k, com_dd=False)
            n_total = a["n_total"]
            linha = next((l for l in a["linhas"] if l["cnpj"] == c), None)
            status, titulo = _status_celula(linha, a)
            r = linha["rank"]["rentab"] if linha and status.startswith("q") else None
            celulas.append({
                "janela": rotulo,
                "rentab_fmt": services.fmt_pct(linha["rentab"] if linha else None),
                "status": status,
                "titulo": titulo,
                "quartil": r["quartil"] if r else None,
                "pos": r["pos"] if r else None,
                "n": r["n"] if r else None,
            })
            if k == "12m":
                placar[status if status.startswith("q") else "outros"] += 1
        linhas.append({
            "cnpj": c,
            "nome": f["nome"],
            "classe": nome_grupo(f["classe_xp"]),
            "pl_fmt": services.fmt_mi(f["pl"]),
            "n_pares": max(n_total - 1, 0),
            "celulas": celulas,
        })
    mapa = {"linhas": linhas, "placar": placar, "dt_ref": cad["dt_ref"]}
    cache.set(chave, mapa, CACHE_TTL)
    return mapa


def detalhe(cnpj, tipo, janela):
    chave = f"{PREFIXO}{cnpj}:{tipo}:{janela}"
    dados = cache.get(chave)
    if dados is not None:
        return dados
    cad = obter_cadastro()
    f = cad["fundos"][cnpj]
    valor = f[tipo]
    a = analisar_grupo(tipo, valor, janela, com_dd=True)
    sel = next((l for l in a["linhas"] if l["cnpj"] == cnpj), None) or {
        "cnpj": cnpj, "nome": f["nome"], "elegivel": False, "rank": {}, "dd": None, **METRICA_VAZIA}

    cards = []
    for chave_m, rotulo, maior, formato in METRICAS:
        mediana = a["stats"][chave_m]["mediana"]
        dif, melhor = diferenca(sel.get(chave_m), mediana, maior)
        cards.append({
            "chave": chave_m, "rotulo": rotulo, "formato": formato, "maior_melhor": maior,
            "valor": sel.get(chave_m), "mediana": mediana, "diferenca": dif, "melhor": melhor,
            "rank": sel["rank"].get(chave_m),
        })

    def ponto(l):
        return {"cnpj": l["cnpj"], "nome": l["nome"], "icatu": l["icatu"], "selecionado": l["cnpj"] == cnpj,
                "rentab": l["rentab"], "vol": l["vol"], "sharpe": l["sharpe"], "elegivel": l["elegivel"]}

    pontos = [ponto(l) for l in a["linhas"] if (l["elegivel"] or l["cnpj"] == cnpj) and l["rentab"] is not None]

    # Elegíveis primeiro, por rentabilidade (desc); fora do ranking no fim.
    def ordem(l):
        return (not l["elegivel"], l["rentab"] is None, -(l["rentab"] or 0))

    tabela = [
        {**ponto(l), "gestor": l["gestor"], "pct_cdi": l["pct_cdi"], "dd": l["dd"], "pl": l["pl"],
         "inicio": l["inicio"], "pos": (l["rank"].get("rentab") or {}).get("pos")}
        for l in sorted(a["linhas"], key=ordem)
    ]

    ini = a["inicio_janela"] or f["inicio"]
    dados = {
        "fundo": {"cnpj": cnpj, "nome": f["nome"], "inicio": f["inicio"].isoformat() if f["inicio"] else None,
                  "elegivel": sel["elegivel"]},
        "grupo": {"tipo": tipo, "rotulo": GRUPOS[tipo], "nome": nome_grupo(valor), "n_total": a["n_total"],
                  "n_elegiveis": a["n_elegiveis"], "pequeno": a["pequeno"]},
        "janela": {"chave": janela, "rotulo": dict(JANELAS_ICATU)[janela],
                   "inicio": ini.isoformat() if ini else None, "fim": cad["dt_ref"].isoformat()},
        "cards": cards,
        "faixa": a["stats"]["rentab"],
        "mediana_vol": a["stats"]["vol"]["mediana"],
        "pontos": pontos,
        "tabela": tabela,
    }
    cache.set(chave, dados, CACHE_TTL)
    return dados


def acumulado(cnpj, tipo, janela):
    """Fundo × mediana (e P25/P75) dos acumulados dos pares elegíveis × CDI."""
    chave = f"{PREFIXO}{cnpj}:{tipo}:{janela}:acumulado"
    dados = cache.get(chave)
    if dados is not None:
        return dados
    cad = obter_cadastro()
    f = cad["fundos"][cnpj]
    ini = inicios_janelas_icatu(cad["dt_ref"])[janela]
    # "Desde o início": todos recomeçam do zero na data de início do fundo, e os
    # pares considerados são os que já existiam nessa data.
    inicio = ini or f["inicio"]
    serie = obter_serie_cdi()
    datas = serie.datas_entre(inicio, cad["dt_ref"])
    series = series_grupo(tipo, f[tipo])

    def acum(c):
        d, r = _recorte(series.get(c, ([], [])), inicio)
        return services.acumulado_fundo(datas, dict(zip(d, r)))

    pares = [
        c for c in membros_grupo(cad, tipo, f[tipo])
        if series.get(c, ([], []))[0]
        and elegivel(cad["fundos"][c]["inicio"], cad["fundos"][c]["fim"], inicio, cad["dt_ref"])
    ]
    mediana, p25, p75 = faixa_acumulados([acum(c) for c in pares])
    dados = {
        "datas": [d.isoformat() for d in datas],
        "fundo": acum(cnpj),
        "mediana": mediana,
        "p25": p25,
        "p75": p75,
        "cdi": serie.acumulado(datas),
        "n_pares": len(pares),
    }
    cache.set(chave, dados, CACHE_TTL)
    return dados
