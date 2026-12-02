import logging
import re

from django.contrib.auth.decorators import login_required
from django.db import Error as DatabaseError
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from . import icatu_services as svc
from .services import fmt_data

logger = logging.getLogger(__name__)

AVISO_BANCO = "Não foi possível conectar à base de dados. Verifique as credenciais no .env."


def _so_digitos(valor):
    return re.sub(r"\D", "", valor or "")


@login_required
def icatu(request):
    mapa, cad, erro = None, None, None
    try:
        cad = svc.obter_cadastro()
        mapa = svc.mapa_quartis()
    except DatabaseError:
        logger.exception("Falha ao consultar o Lakebase (página Icatu)")
        erro = AVISO_BANCO

    fundos, selecionado = [], None
    if cad and cad["icatu"]:
        fundos = [{"cnpj": c, "nome": cad["fundos"][c]["nome"]} for c in cad["icatu"]]
        pedido = _so_digitos(request.GET.get("cnpj"))
        selecionado = pedido if pedido in cad["icatu"] else cad["icatu"][0]

    return render(request, "dashboard/icatu.html", {
        "erro": erro,
        "mapa": mapa,
        "dt_ref_fmt": fmt_data(cad["dt_ref"]) if cad and cad["dt_ref"] else None,
        "janelas": svc.JANELAS_ICATU,
        "grupos": svc.GRUPOS,
        "config": {
            "fundos": fundos,
            "selecionado": selecionado,
            "janela": svc.JANELA_PADRAO,
            "grupo": "classe_xp",
            "apiDetalhe": "/api/icatu/detalhe",
            "apiAcumulado": "/api/icatu/acumulado",
        },
    })


def _validar(request):
    """Retorna (params, None) ou (None, JsonResponse de erro)."""
    if not request.user.is_authenticated:
        return None, JsonResponse({"erro": "Autenticação necessária."}, status=401)
    tipo = request.GET.get("grupo") or "classe_xp"
    janela = request.GET.get("janela") or svc.JANELA_PADRAO
    if tipo not in svc.GRUPOS:
        return None, JsonResponse({"erro": "Grupo inválido."}, status=400)
    if janela not in dict(svc.JANELAS_ICATU):
        return None, JsonResponse({"erro": "Janela inválida."}, status=400)
    cnpj = _so_digitos(request.GET.get("cnpj"))
    try:
        icatu = svc.obter_cadastro()["icatu"]
    except DatabaseError:
        logger.exception("Falha ao consultar o Lakebase (cadastro Icatu)")
        return None, JsonResponse({"erro": AVISO_BANCO}, status=503)
    if cnpj not in icatu:
        return None, JsonResponse({"erro": "Fundo Icatu não encontrado."}, status=404)
    return (cnpj, tipo, janela), None


def _responder(request, funcao):
    params, erro = _validar(request)
    if erro:
        return erro
    try:
        return JsonResponse(funcao(*params))
    except DatabaseError:
        logger.exception("Falha ao consultar o Lakebase (API Icatu)")
        return JsonResponse({"erro": AVISO_BANCO}, status=503)


@require_GET
def api_detalhe(request):
    return _responder(request, svc.detalhe)


@require_GET
def api_acumulado(request):
    return _responder(request, svc.acumulado)
