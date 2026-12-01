# Databricks notebook source
import requests, pandas as pd
from datetime import date
from pyspark.sql import functions as F

CAT = "workspace.default"

ini = spark.table(f"{CAT}.silver_inf_diario").agg(F.min("dt_comptc")).first()[0]   # 1ª data com cota
hoje, partes, a = date.today(), [], ini.year

while a <= hoje.year:                                         # SGS limita série diária a 10 anos por consulta
    fim = min(date(a + 9, 12, 31), hoje)
    url = ("https://api.bcb.gov.br/dados/serie/bcdata.sgs.12/dados?formato=json"
           f"&dataInicial=01/01/{a}&dataFinal={fim:%d/%m/%Y}")
    r = requests.get(url, timeout=60); r.raise_for_status()  # erro HTTP interrompe aqui
    partes += r.json()                                        # [{"data": "02/01/2024", "valor": "0.043739"}, ...]
    a += 10

# bronze: texto cru, como veio da API
(spark.createDataFrame(pd.DataFrame(partes).astype(str))
      .withColumn("_ingerido_em", F.current_timestamp())
      .write.mode("overwrite").saveAsTable(f"{CAT}.bronze_cdi"))

# silver: data e taxa tipadas
(spark.table(f"{CAT}.bronze_cdi")
      .selectExpr("CAST(try_to_timestamp(data, 'dd/MM/yyyy') AS DATE) AS dt",       # dd/MM/yyyy -> DATE
                  "try_cast(valor AS DOUBLE) / 100 AS cdi_dia")                      # % a.d. -> fração (0.043739% -> 0.00043739)
      .filter("dt IS NOT NULL AND cdi_dia IS NOT NULL")
      .dropDuplicates(["dt"])                                                        # 1 linha por dia
      .write.mode("overwrite").option("overwriteSchema", "true")
      .saveAsTable(f"{CAT}.silver_cdi"))

# COMMAND ----------

# MAGIC %sql
# MAGIC SELECT min(dt), max(dt), count(*) AS dias,
# MAGIC        round((exp(sum(log1p(cdi_dia)) FILTER (WHERE dt > add_months(current_date(), -12))) - 1) * 100, 2) AS cdi_12m_pct
# MAGIC FROM workspace.default.silver_cdi;