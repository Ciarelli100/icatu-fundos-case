LAKEBASE = "lakebase"


def _is_lakebase(model):
    return model._meta.app_label == "dashboard" and model._meta.model_name == "goldretornodiario"


class LakebaseRouter:
    """GoldRetornoDiario lê do Lakebase; todo o resto fica no SQLite (default)."""

    def db_for_read(self, model, **hints):
        return LAKEBASE if _is_lakebase(model) else None

    def db_for_write(self, model, **hints):
        # Nunca escreve no Lakebase (o model também bloqueia save/delete).
        return None

    def allow_relation(self, obj1, obj2, **hints):
        return None

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        if db == LAKEBASE:
            return False
        if app_label == "dashboard" and model_name == "goldretornodiario":
            return False
        return None
