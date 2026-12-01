# Databricks notebook source
# MAGIC %md
# MAGIC # ETL BRONZE

# COMMAND ----------

from functools import reduce
from pyspark.sql import functions as F

VOL    = "/Volumes/workspace/default/raw_files_cota"
TABELA = "workspace.default.bronze_inf_diario"
N_REPROCESSA = 2  # a CVM atualiza o arquivo do mês corrente

arquivos = sorted(f.name for f in dbutils.fs.ls(VOL)
                  if f.name.startswith("inf_diario_fi_") and f.name.endswith(".csv"))

existe = spark.catalog.tableExists(TABELA)
ja_ingeridos = set()
if existe:
    ja_ingeridos = {r[0] for r in spark.table(TABELA).select("_nome_arquivo").distinct().collect()}

processar = sorted(set(a for a in arquivos if a not in ja_ingeridos) | set(arquivos[-N_REPROCESSA:]))

def ler(nome):
    # um arquivo por leitura -> o header de cada arquivo é respeitado
    return (spark.read
            .option("header", True).option("sep", ";").option("encoding", "latin1")
            .csv(f"{VOL}/{nome}")
            .withColumn("_arquivo_origem", F.col("_metadata.file_path"))
            .withColumn("_nome_arquivo", F.lit(nome))
            .withColumn("_ingerido_em", F.current_timestamp()))


if processar:
    df = reduce(lambda a, b: a.unionByName(b, allowMissingColumns=True), [ler(n) for n in processar])
    w = df.write.option("mergeSchema", True)
    if existe:
        lista = ", ".join(f"'{n}'" for n in processar)
        w.mode("overwrite").option("replaceWhere", f"_nome_arquivo IN ({lista})").saveAsTable(TABELA)
    else:
        w.mode("overwrite").saveAsTable(TABELA)

print(f"{len(processar)} arquivo(s) processado(s): {processar}")



# COMMAND ----------

# MAGIC %sql
# MAGIC SELECT _nome_arquivo,
# MAGIC        count(*) AS linhas,
# MAGIC        count_if(try_to_date(DT_COMPTC) IS NULL) AS datas_invalidas,
# MAGIC        count_if(CNPJ_FUNDO_CLASSE IS NULL)      AS cnpj_vazio
# MAGIC FROM workspace.default.bronze_inf_diario
# MAGIC GROUP BY 1 ORDER BY 1;

# COMMAND ----------



# COMMAND ----------

# MAGIC %md
# MAGIC # BRONZE BASE_FUNDOS

# COMMAND ----------

# MAGIC %pip install openpyxl

# COMMAND ----------

import re, unicodedata
import pandas as pd
from pyspark.sql import functions as F
from pyspark.sql.types import StructType, StructField, StringType

ARQ    = "/Volumes/workspace/default/raw_files_fundos/base_fundos.xlsx"
TABELA = "workspace.default.bronze_base_fundos_xp"

# data base não vem no arquivo -> parâmetro do notebook
dbutils.widgets.text("data_base", "2026-10-30")
data_base = pd.to_datetime(dbutils.widgets.get("data_base"), format="%Y-%m-%d").date()

pdf = pd.read_excel(ARQ, sheet_name=0, header=0, dtype=str)
pdf = pdf.loc[:, ~pdf.columns.astype(str).str.startswith("Unnamed")].dropna(how="all")

def limpa(c):
    c = unicodedata.normalize("NFKD", str(c)).encode("ascii", "ignore").decode().lower()
    c = re.sub(r"[^a-z0-9]+", "_", c).strip("_")
    return f"c_{c}" if c[:1].isdigit() else c   # "12 Meses" -> c_12_meses

pdf.columns = [limpa(c) for c in pdf.columns]
assert pdf.columns.is_unique, "Colunas duplicadas após limpeza"
assert "cnpj" in pdf.columns, "Header fora da linha 1? Coluna CNPJ não encontrada"
pdf = pdf.astype(object).where(pdf.notna(), None)

schema = StructType([StructField(c, StringType()) for c in pdf.columns])
df = (spark.createDataFrame(pdf.values.tolist(), schema)
        .withColumn("_data_base", F.lit(data_base).cast("date"))
        .withColumn("_arquivo_origem", F.lit(ARQ))
        .withColumn("_ingerido_em", F.current_timestamp()))

w = df.write.mode("overwrite").option("mergeSchema", True)
if spark.catalog.tableExists(TABELA):
    w = w.option("replaceWhere", f"_data_base = '{data_base}'")
w.saveAsTable(TABELA)

print(data_base, df.count(), len(df.columns))   # esperado: 890 linhas, 100 colunas