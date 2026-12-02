"""Cálculos do painel de fundos.

As agregações pesadas rodam no banco (ORM). Em Python ficam apenas as funções
puras (CDI acumulado, médias ponderadas, formatação), que são testáveis sem o
Lakebase.
"""

import bisect
import calendar
import math
from datetime import date, timedelta

from django.core.cache import cache
from django.db.models import F, Max, Min, Q, Sum, Value
from django.db.models.functions import Exp, Ln

from .models import GoldRetornoDiario

CACHE_TTL = 600  # 10 minutos
CACHE_DADOS = "dashboard:dados:v1"
CACHE_SERIE_CDI = "dashboard:serie_cdi:v1"
MAX_FUNDOS_GRAFICO = 6
SEM_CLASSE = "Sem classificação"

# (chave, cabeçalho rentabilidade, cabeçalho captação)
JANELAS = [
    ("mes", "Rentab. Mês", "Captação Mês"),
    ("3m", "Rentab. 3M", "Captação 3M"),
    ("ano", "Rentab. Ano", "Captação Ano"),
    ("inicio", "Desde o início", "Captação desde o início"),
]

# Filtro base de todos os cálculos: sem retornos suspeitos e sem o 1º dia do fundo.
# ret_dia > -1 protege o ln() de valores fora do domínio.
FILTRO_BASE = Q(ret_dia__isnull=False, ret_dia__gt=-1) & ~Q(fl_ret_extremo=True)


# ---------------------------------------------------------------------------
# Funções puras
# ---------------------------------------------------------------------------

def rentab_composta(retornos):
    """exp(Σ ln(1 + r)) − 1. Retorna None para lista vazia."""
    rets = [r for r in retornos if r is not None]
    if not rets:
        return None
    return math.expm1(sum(math.log1p(r) for r in rets))


def subtrair_meses(d, meses):
    ano, mes = divmod(d.year * 12 + (d.month - 1) - meses, 12)
    mes += 1
    dia = min(d.day, calendar.monthrange(ano, mes)[1])
    return date(ano, mes, dia)


def inicios_janelas(dt_ref):
    """Primeira data (inclusiva) de cada janela. None = desde o início."""
    return {
        "mes": dt_ref.replace(day=1),
        "3m": subtrair_meses(dt_ref, 3) + timedelta(days=1),  # dt > dt_ref − 3 meses
        "ano": date(dt_ref.year, 1, 1),
        "inicio": None,
    }


class SerieCDI:
    """Série diária do CDI com log acumulado L[d] = Σ ln(1 + cdi_dia) até d."""

    def __init__(self, pontos):
        pontos = sorted(pontos)
        self.datas = [d for d, _ in pontos]
        self.log_acum = []
        total = 0.0
        for _, cdi in pontos:
            total += math.log1p(cdi or 0.0)
            self.log_acum.append(total)

    def __bool__(self):
        return bool(self.datas)

    def _log_antes(self, inicio):
        """L na última data estritamente anterior a `inicio` (0 se não houver)."""
        i = bisect.bisect_left(self.datas, inicio) - 1
        return self.log_acum[i] if i >= 0 else 0.0

    def periodo(self, inicio, fim):
        """CDI composto das datas d com inicio <= d <= fim: exp(L[fim] − L[antes]) − 1."""
        i_fim = bisect.bisect_right(self.datas, fim) - 1
        if i_fim < 0 or self.datas[i_fim] < inicio:
            return None
        return math.expm1(self.log_acum[i_fim] - self._log_antes(inicio))

    def primeira_data_em(self, inicio):
        i = bisect.bisect_left(self.datas, inicio)
        return self.datas[i] if i < len(self.datas) else None

    def datas_entre(self, inicio, fim):
        a = bisect.bisect_left(self.datas, inicio)
        b = bisect.bisect_right(self.datas, fim)
        return self.datas[a:b]

    def acumulado(self, datas):
        """Acumulado do CDI recomeçando do zero na primeira data da lista."""
        if not datas:
            return []
        base = self._log_antes(datas[0])
        out = []
        for d in datas:
            i = bisect.bisect_right(self.datas, d) - 1
            out.append(math.expm1(self.log_acum[i] - base) if i >= 0 else None)
        return out


def acumulado_fundo(datas, ret_por_data):
    """Rentabilidade acumulada em cada data do eixo, recomeçando do zero no início.

    acum(d) = exp(Σ ln(1 + ret) do início até d) − 1. Antes do primeiro retorno
    e depois do último o valor é None (sem linha); dias sem retorno no meio
    (ex.: retorno extremo descartado) repetem o último acumulado.
    """
    if not ret_por_data:
        return [None] * len(datas)
    primeira, ultima = min(ret_por_data), max(ret_por_data)
    soma, out = 0.0, []
    for d in datas:
        if d < primeira or d > ultima:
            out.append(None)
            continue
        r = ret_por_data.get(d)
        if r is not None:
            soma += math.log1p(r)
        out.append(math.expm1(soma))
    return out


def media_ponderada(pares):
    """Média de (valor, peso) ignorando valores nulos e pesos não positivos."""
    num = den = 0.0
    for valor, peso in pares:
        if valor is None or not peso or peso <= 0:
            continue
        num += valor * peso
        den += peso
    return num / den if den else None


def pct_do_cdi(rentab, cdi):
    if rentab is None or not cdi:
        return None
    return rentab / cdi


# --- Formatação pt-BR -------------------------------------------------------

def fmt_num(valor, casas=2):
    if valor is None:
        return "–"
    s = f"{valor:,.{casas}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def fmt_pct(fracao, casas=2):
    """0.0123 -> '1,23%'."""
    return "–" if fracao is None else f"{fmt_num(fracao * 100, casas)}%"


def fmt_mi(reais):
    """12_345_678 -> 'R$ 12,3 mi'."""
    return "–" if reais is None else f"R$ {fmt_num(reais / 1e6, 1)} mi"


def fmt_bi(reais):
    if reais is None:
        return "–"
    if abs(reais) >= 1e9:
        return f"R$ {fmt_num(reais / 1e9, 2)} bi"
    return fmt_mi(reais)


def fmt_data(d):
    return "–" if d is None else d.strftime("%d/%m/%Y")


def fmt_cnpj(c):
    c = (c or "").zfill(14)
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"


def sinal(valor):
    if valor is None or valor == 0:
        return ""
    return "pos" if valor > 0 else "neg"


# ---------------------------------------------------------------------------
# Consultas (ORM) e montagem dos dados da página
# ---------------------------------------------------------------------------

def obter_serie_cdi():
    serie = cache.get(CACHE_SERIE_CDI)
    if serie is None:
        linhas = (
            GoldRetornoDiario.objects.filter(cdi_dia__isnull=False)
            .values("dt")
            .annotate(cdi=Max("cdi_dia"))
            .order_by("dt")
        )
        serie = SerieCDI([(l["dt"], l["cdi"]) for l in linhas])
        cache.set(CACHE_SERIE_CDI, serie, CACHE_TTL)
    return serie


def carregar_dados():
    dados = cache.get(CACHE_DADOS)
    if dados is None:
        dados = calcular_dados()
        cache.set(CACHE_DADOS, dados, CACHE_TTL)
    return dados


def _celula(rentab, cdi, capt, incompleto):
    pct = pct_do_cdi(rentab, cdi)
    return {
        "r": rentab,
        "r_fmt": fmt_pct(rentab),
        "r_sinal": "neg" if rentab is not None and rentab < 0 else "",
        "p": pct,
        "p_fmt": fmt_pct(pct),
        "c": capt,
        "c_fmt": fmt_mi(capt),
        "c_sinal": sinal(capt),
        "incompleto": incompleto,
    }


def calcular_dados():
    serie = obter_serie_cdi()
    if not serie:
        return None
    dt_ref = serie.datas[-1]
    inicios = inicios_janelas(dt_ref)

    # 1 query agrupada por fundo, com agregações filtradas por janela.
    um = Value(1.0)
    aggs = {}
    for chave, inicio in inicios.items():
        filtro = FILTRO_BASE if inicio is None else FILTRO_BASE & Q(dt__gte=inicio)
        aggs[f"r_{chave}"] = Exp(Sum(Ln(F("ret_dia") + um), filter=filtro)) - um
        aggs[f"c_{chave}"] = Sum("captacao_liq", filter=filtro)
    linhas = (
        GoldRetornoDiario.objects.values("cnpj")
        .annotate(dt_inicio=Min("dt"), dt_fim=Max("dt"), **aggs)
        .order_by()
    )

    # Última linha de cada fundo (DISTINCT ON): PL atual e cadastro.
    ultimas = {
        u["cnpj"]: u
        for u in GoldRetornoDiario.objects.order_by("cnpj", "-dt")
        .distinct("cnpj")
        .values("cnpj", "pl", "nome_fundo", "gestor", "classe_xp", "is_icatu")
    }

    primeira_na_janela = {
        chave: serie.primeira_data_em(inicio) if inicio else None
        for chave, inicio in inicios.items()
    }

    fundos = []
    for l in linhas:
        cad = ultimas.get(l["cnpj"], {})
        ini_fundo, fim_fundo = l["dt_inicio"], l["dt_fim"]
        primeiro_ret = ini_fundo + timedelta(days=1)  # o 1º dia do fundo não tem retorno
        janelas = []
        for chave, _, _ in JANELAS:
            inicio = inicios[chave]
            rentab = l[f"r_{chave}"]
            # CDI no mesmo período efetivo do fundo dentro da janela.
            ini_cdi = primeiro_ret if inicio is None else max(inicio, primeiro_ret)
            cdi = serie.periodo(ini_cdi, fim_fundo) if rentab is not None else None
            p0 = primeira_na_janela[chave]
            incompleto = inicio is not None and p0 is not None and ini_fundo >= p0
            janelas.append(_celula(rentab, cdi, l[f"c_{chave}"], incompleto))
        pl = cad.get("pl")
        fundos.append({
            "cnpj": l["cnpj"],
            "cnpj_fmt": fmt_cnpj(l["cnpj"]),
            "nome": cad.get("nome_fundo") or fmt_cnpj(l["cnpj"]),
            "gestor": cad.get("gestor") or "",
            "classe": cad.get("classe_xp") or SEM_CLASSE,
            "is_icatu": bool(cad.get("is_icatu")),
            "pl": pl,
            "pl_fmt": fmt_mi(pl),
            "inicio": ini_fundo,
            "inicio_fmt": fmt_data(ini_fundo),
            "inicio_iso": ini_fundo.isoformat(),
            "janelas": janelas,
        })

    classes = agrupar_por_classe(fundos)
    icatu = [f for f in fundos if f["is_icatu"]]
    pl_icatu = sum(f["pl"] or 0 for f in icatu)
    cdi_ano = serie.periodo(inicios["ano"], dt_ref)

    return {
        "dt_ref": dt_ref,
        "dt_ref_fmt": fmt_data(dt_ref),
        "dt_ref_iso": dt_ref.isoformat(),
        "dt_min_iso": serie.datas[0].isoformat(),
        "cards": {
            "n_fundos": fmt_num(len(fundos), 0),
            "n_icatu": fmt_num(len(icatu), 0),
            "pl_icatu": fmt_bi(pl_icatu),
            "cdi_ano": fmt_pct(cdi_ano),
        },
        "classes": classes,
        "fundos_selecao": [
            {"cnpj": f["cnpj"], "nome": f["nome"], "classe": f["classe"],
             "icatu": f["is_icatu"], "pl": f["pl"] or 0}
            for c in classes for f in c["fundos"]
        ],
    }


def agrupar_por_classe(fundos):
    """Linha-resumo por classe_xp: rentab e % CDI ponderados pelo PL atual,
    PL e captação somados. Classes ordenadas por PL total (desc)."""
    grupos = {}
    for f in fundos:
        grupos.setdefault(f["classe"], []).append(f)

    classes = []
    for nome, membros in grupos.items():
        membros.sort(key=lambda f: f["pl"] or 0, reverse=True)
        janelas = []
        for i in range(len(JANELAS)):
            rentab = media_ponderada((f["janelas"][i]["r"], f["pl"]) for f in membros)
            pct = media_ponderada((f["janelas"][i]["p"], f["pl"]) for f in membros)
            capts = [f["janelas"][i]["c"] for f in membros if f["janelas"][i]["c"] is not None]
            capt = sum(capts) if capts else None
            cel = _celula(rentab, None, capt, False)
            cel["p"], cel["p_fmt"] = pct, fmt_pct(pct)
            janelas.append(cel)
        pl = sum(f["pl"] or 0 for f in membros)
        classes.append({
            "nome": nome,
            "n_fundos": len(membros),
            "tem_icatu": any(f["is_icatu"] for f in membros),
            "pl": pl,
            "pl_fmt": fmt_mi(pl),
            "janelas": janelas,
            "fundos": membros,
        })
    classes.sort(key=lambda c: c["pl"], reverse=True)
    return classes


def historico(cnpjs, inicio, fim):
    """Séries acumuladas (recomeçando do zero em `inicio`) dos fundos e do CDI."""
    serie = obter_serie_cdi()
    datas = serie.datas_entre(inicio, fim) if serie else []
    resposta = {"datas": [d.isoformat() for d in datas], "series": [], "cdi": []}
    if not datas:
        return resposta
    resposta["cdi"] = [_arred(v) for v in serie.acumulado(datas)]

    if cnpjs:
        nomes = dict(
            GoldRetornoDiario.objects.filter(cnpj__in=cnpjs)
            .values("cnpj")
            .annotate(nome=Max("nome_fundo"))
            .values_list("cnpj", "nome")
        )
        rets = {c: {} for c in cnpjs}
        for cnpj, dt, ret in (
            GoldRetornoDiario.objects.filter(FILTRO_BASE, cnpj__in=cnpjs, dt__gte=datas[0], dt__lte=datas[-1])
            .values_list("cnpj", "dt", "ret_dia")
            .order_by("cnpj", "dt")
        ):
            rets[cnpj][dt] = ret
        for cnpj in cnpjs:
            if cnpj not in nomes:
                continue
            resposta["series"].append({
                "cnpj": cnpj,
                "nome": nomes[cnpj] or fmt_cnpj(cnpj),
                "valores": [_arred(v) for v in acumulado_fundo(datas, rets[cnpj])],
            })
    return resposta


def _arred(v):
    return None if v is None else round(v, 8)
