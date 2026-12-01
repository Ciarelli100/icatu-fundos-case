# Databricks notebook source
# MAGIC %md
# MAGIC # ETL SILVER 

# COMMAND ----------

from pyspark.sql import functions as F, Window as W   # funções do Spark + janelas (OVER PARTITION BY)

BRONZE = "workspace.default.bronze_inf_diario"        # origem
SILVER = "workspace.default.silver_inf_diario"        # destino

b = spark.table(BRONZE)                               # lê a bronze (lazy, só o schema)
cols = set(b.columns)                                 # colunas existentes, p/ checar layout antigo/novo

def coalesce_cols(*nomes):
    ex = [n for n in nomes if n in cols]              # mantém só colunas que existem na bronze
    return f"coalesce({', '.join(ex)})" if ex else "CAST(NULL AS STRING)"  # 1º não nulo; se nenhuma existe, nulo

def num(c, tipo):
    return f"try_cast(nullif(trim({c}), '') AS {tipo})"  # tira espaço, vazio->nulo, converte (inválido vira nulo, não quebra)

mod_em = "_modificado_em" if "_modificado_em" in cols else "CAST(0 AS BIGINT)"  # bronze antiga não tem a coluna -> 0
s = b.selectExpr(
    f"trim({coalesce_cols('TP_FUNDO_CLASSE', 'TP_FUNDO')}) AS tp_fundo",           # tipo do fundo nos 2 layouts
    f"lpad(regexp_replace({coalesce_cols('CNPJ_FUNDO_CLASSE', 'CNPJ_FUNDO')}, '[^0-9]', ''), 14, '0') AS cnpj",  # CNPJ só dígitos, 14 posições
    f"nullif(trim({coalesce_cols('ID_SUBCLASSE')}), '') AS id_subclasse",          # subclasse (só layout novo); vazio->nulo
    "try_cast(trim(DT_COMPTC) AS DATE) AS dt_comptc",                              # data da cota; inválida->nulo
    f"{num('VL_QUOTA', 'DECIMAL(27,12)')} AS vl_quota",                             # cota com 12 casas
    f"{num('VL_PATRIM_LIQ', 'DECIMAL(22,2)')} AS vl_patrim_liq",                    # PL em R$
    f"{num('VL_TOTAL', 'DECIMAL(22,2)')} AS vl_total",                              # valor total da carteira
    f"{num('CAPTC_DIA', 'DECIMAL(22,2)')} AS captc_dia",                            # aplicações do dia
    f"{num('RESG_DIA', 'DECIMAL(22,2)')} AS resg_dia",                              # resgates do dia
    f"{num('NR_COTST', 'INT')} AS nr_cotst",                                        # nº de cotistas
    "_nome_arquivo AS _arquivo_bronze",                                             # linhagem: arquivo de origem
    f"{mod_em} AS _modificado_em",                                                  # usado na dedup
    "_ingerido_em",                                                                 # desempate na dedup
)

s = s.filter("cnpj IS NOT NULL AND cnpj <> '00000000000000' AND dt_comptc IS NOT NULL")  # descarta linha sem chave

w = (W.partitionBy("cnpj", F.coalesce("id_subclasse", F.lit("")), "dt_comptc")  # grupo = classe + subclasse + dia (nulo->'' p/ agrupar)
      .orderBy(F.col("_modificado_em").desc(), F.col("_ingerido_em").desc()))   # mais recente primeiro
s = s.withColumn("_rn", F.row_number().over(w)).filter("_rn = 1").drop("_rn")    # fica só a versão mais recente

s = (s.withColumn("captacao_liquida_dia", F.col("captc_dia") - F.col("resg_dia"))         # aplicações - resgates
      .withColumn("fl_cota_invalida", F.expr("vl_quota IS NULL OR vl_quota <= 0"))         # flag: cota impossível
      .withColumn("fl_pl_invalido",   F.expr("vl_patrim_liq IS NULL OR vl_patrim_liq < 0")) # flag: PL suspeito
      .withColumn("_processado_em", F.current_timestamp()))                               # auditoria

s.createOrReplaceTempView("vw_silver_inf_diario")     # expõe o DataFrame p/ SQL
spark.sql(f"""
    CREATE OR REPLACE TABLE {SILVER}
    CLUSTER BY (cnpj, dt_comptc)
    AS SELECT * FROM vw_silver_inf_diario
""")  # recria a tabela inteira (idempotente); liquid clustering acelera filtro por fundo/data

# COMMAND ----------

# MAGIC %md
# MAGIC # SILVER BASE XP

# COMMAND ----------

from pyspark.sql import functions as F, Window as W

BRONZE_XP = "workspace.default.bronze_base_fundos_xp"   # origem
SILVER_XP = "workspace.default.silver_fundos_xp"        # destino

def txt(c):  # remove _x000D_/CR/LF do Excel, trim, e "-" ou vazio viram nulo
    return f"nullif(nullif(trim(replace(replace(replace({c}, '_x000D_', ''), char(13), ''), char(10), ' ')), '-'), '')"

def num(c, tipo="DECIMAL(20,10)"):
    return f"try_cast({txt(c)} AS {tipo})"              # limpa e converte; inválido vira nulo

TEXTOS = {  # de-para: coluna bronze -> coluna silver
    "fundo": "nome_fundo", "gestor": "gestor", "administrador": "administrador",
    "custodiante": "custodiante", "cvm": "classe_cvm", "anbima": "classe_anbima",
    "classificacao_xp": "classe_xp", "fator_de_risco": "fator_risco", "publico": "publico",
    "tributacao": "tributacao", "status": "status", "benchmark": "benchmark",
    "tipo_de_cota": "tipo_cota", "cotizacao": "cotizacao_aplicacao", "cotizacao_1": "cotizacao_resgate",  # 2 colunas "Cotização" no Excel
    "liquidacao": "liquidacao_resgate", "fundo_master": "fundo_master", "disponibilidade": "disponibilidade",
}
NUMEROS = {  # de-para: coluna bronze -> (coluna silver, tipo)
    "risco_xp": ("risco_xp", "INT"),
    "aplicacao_inicial": ("aplicacao_inicial", "DECIMAL(18,2)"),
    "liquidez_total_cotizacao_liquidacao_em_numero_aproximacao_para_filtros": ("liquidez_total_dias", "INT"),
    "taxa_de_administracao": ("taxa_adm", "DECIMAL(10,6)"),           # taxas em fração (0.02 = 2%)
    "taxa_de_administracao_maxima": ("taxa_adm_max", "DECIMAL(10,6)"),
    "taxa_de_performance_sobre_o_que_exceder_o_indexador": ("taxa_perf", "DECIMAL(10,6)"),
    # xp_* = métricas da XP, só para reconciliar com o cálculo feito a partir da CVM
    "mes": ("xp_rent_mes", "DECIMAL(20,10)"),
    "ano": ("xp_rent_ano", "DECIMAL(20,10)"),
    "c_12_meses": ("xp_rent_12m", "DECIMAL(20,10)"),
    "c_24_meses_anualizado": ("xp_rent_24m_aa", "DECIMAL(20,10)"),
    "c_36_meses_anualizado": ("xp_rent_36m_aa", "DECIMAL(20,10)"),
    "volatilidade_12_meses": ("xp_vol_12m", "DECIMAL(20,10)"),
    "sharpe_12_meses": ("xp_sharpe_12m", "DECIMAL(20,10)"),
    "max_drawdown_12_meses": ("xp_max_dd_12m", "DECIMAL(20,10)"),
    "cota_fechamento": ("xp_cota_fechamento", "DECIMAL(27,12)"),
    "pl_em_milhares": ("xp_pl", "DECIMAL(22,2)"),                     # nome diz milhares, valor parece R$
    "pl_medio_12_meses_em_milhares": ("xp_pl_medio_12m", "DECIMAL(22,2)"),
    "captacao_liquida_6_meses_em_milhares": ("xp_captacao_6m", "DECIMAL(22,2)"),
}
CLASSES_COM_COTA_DIARIA = ("Renda Fixa", "Ações", "Multimercado", "Cambial")  # classes presentes no informe diário

x = spark.table(BRONZE_XP)                                              # lê a bronze XP
s = x.selectExpr(
    "lpad(regexp_replace(cnpj, '[^0-9]', ''), 14, '0') AS cnpj",        # mesma regra da CVM; devolve zero à esquerda
    *[f"{txt(c)} AS {n}" for c, n in TEXTOS.items()],                   # gera 1 expressão por coluna de texto
    *[f"{num(c, t)} AS {n}" for c, (n, t) in NUMEROS.items()],          # gera 1 expressão por coluna numérica
    f"try_cast(substr({txt('data_de_inicio')}, 1, 10) AS DATE) AS dt_inicio",  # '2008-06-30 00:00:00' -> DATE
    f"length({txt('classificacao_morningstar')}) AS estrelas_morningstar",     # '««««' -> 4
    "_data_base AS dt_base",                                            # data do snapshot do guia
)

lista = ", ".join(f"'{c}'" for c in CLASSES_COM_COTA_DIARIA)            # monta texto p/ o IN do SQL
s = (s.withColumn("is_icatu", F.lower("gestor").contains("icatu"))      # flag: fundo da casa
      .withColumn("tem_inf_diario", F.expr(f"classe_cvm IN ({lista})")) # flag: tem cota diária na CVM
      .withColumn("fl_cnpj_duplicado", F.count("*").over(W.partitionBy("dt_base", "cnpj")) > 1)  # CNPJ repetido (classes)
      .withColumn("_processado_em", F.current_timestamp()))             # auditoria

s.createOrReplaceTempView("vw_silver_fundos_xp")                        # expõe p/ SQL
spark.sql(f"CREATE OR REPLACE TABLE {SILVER_XP} AS SELECT * FROM vw_silver_fundos_xp")  # recria (idempotente); 890 linhas, sem clustering