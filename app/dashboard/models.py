from django.db import models


class GoldRetornoDiario(models.Model):
    """Tabela gold do Lakebase (somente leitura).

    A chave real é (cnpj, dt). `cnpj` é declarado como primary_key apenas para
    satisfazer o ORM: nunca use .get(), .save() ou acesso por PK. Consulte sempre
    com .values()/.annotate()/.aggregate().
    """

    cnpj = models.TextField(primary_key=True)
    dt = models.DateField()
    id_subclasse = models.TextField(null=True)
    cota = models.FloatField(null=True)
    pl = models.FloatField(null=True)
    captacao_liq = models.FloatField(null=True)
    nr_cotst = models.IntegerField(null=True)
    ret_dia = models.FloatField(null=True)
    cdi_dia = models.FloatField(null=True)
    fl_ret_extremo = models.BooleanField(null=True)
    nome_fundo = models.TextField(null=True)
    gestor = models.TextField(null=True)
    classe_anbima = models.TextField(null=True)
    classe_cvm = models.TextField(null=True)
    classe_xp = models.TextField(null=True)
    fator_risco = models.TextField(null=True)
    is_icatu = models.BooleanField(null=True)

    class Meta:
        managed = False
        db_table = "gold_retorno_diario"

    def save(self, *args, **kwargs):
        raise NotImplementedError("gold_retorno_diario é somente leitura.")

    def delete(self, *args, **kwargs):
        raise NotImplementedError("gold_retorno_diario é somente leitura.")
