import logging
import re
from datetime import date

from django.contrib.auth.decorators import login_required
from django.db import Error as DatabaseError
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from . import services

logger = logging.getLogger(__name__)

AVISO_BANCO = "Não foi possível conectar à base de dados. Verifique as credenciais no .env."


@login_required
def index(request):
    dados, erro = None, None
    try:
        dados = services.carregar_dados()
    except DatabaseError:
        logger.exception("Falha ao consultar o Lakebase")
        erro = AVISO_BANCO
    return render(request, "dashboard/index.html", {
        "dados": dados,
        "erro": erro,
        "janelas": services.JANELAS,
        "max_fundos": services.MAX_FUNDOS_GRAFICO,
    })


@require_GET
def api_historico(request):
    if not request.user.is_authenticated:
        return JsonResponse({"erro": "Autenticação necessária."}, status=401)

    cnpjs = []
    for c in request.GET.getlist("cnpj"):
        c = re.sub(r"\D", "", c)
        if c and c not in cnpjs:
            cnpjs.append(c)
    if len(cnpjs) > services.MAX_FUNDOS_GRAFICO:
        return JsonResponse({"erro": f"Selecione no máximo {services.MAX_FUNDOS_GRAFICO} fundos."}, status=400)

    try:
        inicio = date.fromisoformat(request.GET.get("inicio") or "1900-01-01")
        fim = date.fromisoformat(request.GET.get("fim") or "2999-12-31")
    except ValueError:
        return JsonResponse({"erro": "Datas devem estar no formato AAAA-MM-DD."}, status=400)
    if inicio > fim:
        return JsonResponse({"erro": "A data inicial deve ser anterior à final."}, status=400)

    try:
        return JsonResponse(services.historico(cnpjs, inicio, fim))
    except DatabaseError:
        logger.exception("Falha ao consultar o histórico no Lakebase")
        return JsonResponse({"erro": AVISO_BANCO}, status=503)
