# Painel de Fundos — Icatu Vanguarda x Pares

Aplicação Django com uma página autenticada que compara os fundos da Icatu Vanguarda com os pares de mercado. Os dados vêm da tabela `gold_retorno_diario`, que fica no Databricks Lakebase (Postgres) e é **somente leitura**. Usuários e sessões ficam num SQLite local.

## Configuração

No Windows (PowerShell), um comando por linha:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Se o PowerShell bloquear o `Activate.ps1` ("execução de scripts foi desabilitada"), rode antes `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`. Isso vale só para a janela atual.

No Linux/macOS: `source .venv/bin/activate` e `cp .env.example .env`.

Preencha o `.env`:

| chave | valor |
|---|---|
| `DJANGO_SECRET_KEY` | qualquer string longa e aleatória |
| `DJANGO_DEBUG` | `True` para rodar localmente |
| `LAKEBASE_HOST` | host da instância Lakebase (ex.: `instance-xxxx.database.cloud.databricks.com`) |
| `LAKEBASE_PORT` | `5432` |
| `LAKEBASE_DB` | `databricks_postgres` |
| `LAKEBASE_USER` | seu e-mail/usuário Databricks ou a role Postgres |
| `LAKEBASE_PASSWORD` | token OAuth ou senha da role |
| `LAKEBASE_SCHEMA` | schema da tabela (padrão `postgres`) |

## Rodar

```bash
python manage.py migrate          # cria só as tabelas do SQLite (auth/sessões)
python manage.py createsuperuser  # não há cadastro público
python manage.py runserver
```

Acesse http://127.0.0.1:8000. Outros usuários podem ser criados em `/admin/`.

## Renovar o token do Lakebase

Se `LAKEBASE_PASSWORD` for um token OAuth, ele expira em cerca de 1 hora. Quando expirar, a página mostra o aviso *"Não foi possível conectar à base de dados"*. Para corrigir:

1. Gere um novo token no Databricks (na instância Lakebase: **Connect → Get OAuth token**, ou `databricks database generate-database-credential` na CLI).
2. Substitua `LAKEBASE_PASSWORD` no `.env`.
3. Reinicie o `runserver`.

Para não depender de token, crie uma role Postgres com senha fixa no Lakebase e coloque usuário e senha dela no `.env`. Nenhum código muda.

## Testes

```bash
python manage.py test dashboard
```

Os testes não acessam o Lakebase. Eles cobrem a rentabilidade composta, o CDI por log acumulado, a formatação, o roteador e o controle de acesso.

## Notas de implementação

- Todos os cálculos ficam em `dashboard/services.py`. As rentabilidades por janela são calculadas numa única query agrupada por fundo, com `Exp(Sum(Ln(1 + ret_dia), filter=...)) - 1`. O PL atual vem de um `DISTINCT ON (cnpj)`.
- O CDI de cada janela é calculado sobre o mesmo período em que o fundo tem dados dentro dela (de `max(início da janela, 1º retorno do fundo)` até a última data do fundo).
- Os resultados ficam em cache em memória por 10 minutos. Para forçar uma nova leitura, reinicie o servidor.
- `migrate` nunca toca o Lakebase: o roteador bloqueia migrações nesse banco e o model é `managed = False`, com `save()`/`delete()` desabilitados.
