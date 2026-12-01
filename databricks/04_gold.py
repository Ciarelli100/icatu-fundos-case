# Databricks notebook source
# MAGIC %md
# MAGIC # ETL GOLD

# COMMAND ----------

from pyspark.sql import functions as F, Window as W

CAT = "workspace.default"

xp = spark.table(f"{CAT}.silver_fundos_xp")
xp = xp.filter(F.col("dt_base") == xp.agg(F.max("dt_base")).first()[0])           # snapshot mais recente do guia
universo = (xp.filter("tem_inf_diario AND NOT fl_cnpj_duplicado")                   # cota diária e CNPJ único
              .select("cnpj", "nome_fundo", "gestor", "classe_anbima", "classe_cvm", "classe_xp", "fator_risco", "is_icatu"))

inf = (spark.table(f"{CAT}.silver_inf_diario")
            .filter("NOT fl_cota_invalida")                                         # descarta cota <= 0 / nula
            .join(universo.select("cnpj"), "cnpj")                                  # só fundos do universo
            .withColumn("cota", F.col("vl_quota").cast("double")))

# 1) retorno DENTRO de cada série (classe ou subclasse): nunca divide cota de séries diferentes
w_serie = W.partitionBy("cnpj", F.coalesce("id_subclasse", F.lit(""))).orderBy("dt_comptc")
inf = inf.withColumn("ret_serie", F.col("cota") / F.lag("cota").over(w_serie) - 1)

# 2) subclasse principal do CNPJ (maior PL médio): usada nos dias sem linha da classe
principal = (inf.filter("id_subclasse IS NOT NULL")
                .groupBy("cnpj", "id_subclasse").agg(F.avg("vl_patrim_liq").alias("pl_medio"))
                .withColumn("_rk", F.row_number().over(W.partitionBy("cnpj").orderBy(F.col("pl_medio").desc())))
                .filter("_rk = 1").select("cnpj", F.col("id_subclasse").alias("sub_principal")))

# 3) totais do dia somando as subclasses (PL, captação e cotistas do fundo inteiro)
dia = (inf.groupBy("cnpj", "dt_comptc")
          .agg(F.max(F.col("id_subclasse").isNull().cast("int")).alias("tem_classe"),
               F.sum(F.when(F.col("id_subclasse").isNotNull(), F.col("vl_patrim_liq"))).alias("pl_subs"),
               F.sum(F.when(F.col("id_subclasse").isNotNull(), F.col("captacao_liquida_dia"))).alias("capt_subs"),
               F.sum(F.when(F.col("id_subclasse").isNotNull(), F.col("nr_cotst"))).alias("cotst_subs")))

# 4) 1 linha por CNPJ/dia: linha da classe quando existe; senão, a subclasse principal
base = (inf.join(dia, ["cnpj", "dt_comptc"])
           .join(principal, "cnpj", "left")
           .filter(F.col("id_subclasse").isNull() |
                   ((F.col("tem_classe") == 0) & (F.col("id_subclasse") == F.col("sub_principal")))))

w_fundo = W.partitionBy("cnpj").orderBy("dt")
ret = (base.select(
            "cnpj", "id_subclasse", F.col("dt_comptc").alias("dt"), "cota",
            F.when(F.col("id_subclasse").isNull(), F.col("vl_patrim_liq")).otherwise(F.col("pl_subs")).cast("double").alias("pl"),
            F.when(F.col("id_subclasse").isNull(), F.col("captacao_liquida_dia")).otherwise(F.col("capt_subs")).cast("double").alias("captacao_liq"),
            F.when(F.col("id_subclasse").isNull(), F.col("nr_cotst")).otherwise(F.col("cotst_subs")).cast("int").alias("nr_cotst"),
            F.col("ret_serie").alias("ret_dia"))
          .withColumn("fl_ret_extremo", F.abs("ret_dia") > 0.5)                                # >50% num dia: erro/evento de cota
          .withColumn("fl_emenda", F.col("ret_dia").isNull() & F.lag("dt").over(w_fundo).isNotNull())  # dia da troca de série
          .withColumn("cota_idx", F.exp(F.sum(F.log1p(                                         # índice encadeado (base 1)
                F.when(F.col("fl_ret_extremo") | F.col("ret_dia").isNull(), F.lit(0.0)).otherwise(F.col("ret_dia"))
              )).over(w_fundo.rowsBetween(W.unboundedPreceding, 0))))
          .join(spark.table(f"{CAT}.silver_cdi"), "dt", "left")                                # CDI do dia
          .join(universo, "cnpj"))                                                             # atributos do fundo

(ret.write.mode("overwrite").option("overwriteSchema", "true")
    .clusterBy("cnpj", "dt").saveAsTable(f"{CAT}.gold_retorno_diario"))

# COMMAND ----------

# MAGIC %sql
# MAGIC
# MAGIC SELECT COUNT(*)
# MAGIC FROM workspace.default.gold_retorno_diario;