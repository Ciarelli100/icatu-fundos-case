# Icatu Vanguarda × Pares: pipeline de fundos com dados abertos da CVM

Case técnico: um pipeline de dados que ingere os **dados abertos de fundos da CVM**, organiza tudo num **lakehouse (arquitetura medalhão) no Databricks** e serve uma aplicação **Django** que compara os fundos da Icatu Vanguarda com os pares da indústria.

---

## Arquitetura

```mermaid
flowchart LR
    CVM["CVM<br/>informe diário (CSV)"] --> VOL[(Volume<br/>raw_files_cota)]
    XP["Guia de fundos<br/>(classificação)"] --> VOL2[(Volume<br/>raw_files_fundos)]
    BCB["Banco Central<br/>SGS série 12 (CDI)"] --> CDI

    subgraph Databricks["Databricks (Unity Catalog + Delta Lake)"]
        VOL --> B1[bronze_inf_diario]
        VOL2 --> B2[bronze_base_fundos_xp]
        B1 --> S1[silver_inf_diario]
        B2 --> S2[silver_fundos_xp]
        CDI[bronze_cdi → silver_cdi]
        S1 --> G[gold_retorno_diario]
        S2 --> G
        CDI --> G
    end

    G -- synced table --> LB[(Lakebase<br/>Postgres)]
    LB --> DJ["Django<br/>painel de análise"]
```

| Camada | Tabela | Conteúdo | Carga |
|---|---|---|---|
| Bronze | `bronze_inf_diario` | Informe diário da CVM como veio (texto) + metadados de origem | Incremental por arquivo |
| Bronze | `bronze_base_fundos_xp` | Planilha de classificação dos fundos, um snapshot por data base | Por snapshot (`replaceWhere`) |
| Bronze/Silver | `bronze_cdi` / `silver_cdi` | CDI diário do Banco Central | Recarga completa |
| Silver | `silver_inf_diario` | Tipada, CNPJ padronizado, deduplicada, flags de qualidade | Recarga completa |
| Silver | `silver_fundos_xp` | Cadastro limpo: classificações, taxas, flags | Recarga completa |
| Gold | `gold_retorno_diario` | 1 linha por fundo/dia: cota, retorno, CDI, PL, captação e atributos | Recarga completa |

A gold é sincronizada para o **Lakebase** (Postgres gerenciado do Databricks) como *synced table*. O Django lê dali com baixa latência, sem depender de um SQL Warehouse. As métricas por janela (mês, 3M, ano, 12M, desde o início), o % do CDI e o posicionamento nos pares são calculados na aplicação a partir da série diária.

---

## Orquestração

O pipeline roda num **Databricks Job** (`pipeline_fundos_cvm`) com 5 tarefas em sequência, todas em compute serverless. Uma tarefa só começa se a anterior terminou com sucesso. Assim, se a gold falhar, o Postgres continua com a última versão válida.

![Execução do Job pipeline_fundos_cvm](docs/pipeline_job.png)

| Tarefa | Tipo | O que faz |
|---|---|---|
| `01_bronze` | Notebook | Ingere os arquivos novos e reprocessa os 2 meses mais recentes do volume |
| `02_silver` | Notebook | Reconstrói as silvers do informe diário e da classificação |
| `03_cdi` | Notebook | Atualiza o CDI diário pela API do Banco Central |
| `04_gold` | Notebook | Reconstrói a série diária consolidada por fundo |
| `05_sync_lakebase` | Pipeline (Database Table Sync) | Replica a gold para o Lakebase (full refresh) |

Todas as etapas são idempotentes: rodar o Job de novo, sem arquivos novos, gera o mesmo resultado.

---

## Estrutura do repositório

```
├── databricks/
│   ├── 01_bronze.py     # ingestão do informe diário + planilha de classificação
│   ├── 02_silver.py     # tipagem, padronização, deduplicação e flags
│   ├── 03_cdi.py        # CDI diário (API SGS do Banco Central)
│   └── 04_gold.py       # série diária consolidada por fundo
├── app/                 # aplicação Django (painel)
└── docs/
    └── pipeline_job.png # execução do Job no Databricks
```

Os notebooks estão no **formato source do Databricks** (`.py`). Para usar, importe-os no workspace ou clone o repositório via *Git folder*. A ordem de execução é a da numeração.

---

## Decisões técnicas

**Layout da CVM 175.** O informe diário mudou de layout com a Resolução CVM 175 (`CNPJ_FUNDO` → `CNPJ_FUNDO_CLASSE`, nova coluna `ID_SUBCLASSE`). Ler vários CSVs com headers diferentes numa única leitura faz o Spark alinhar as colunas **por posição** e corromper os dados sem dar erro. Por isso a bronze lê **um arquivo por vez** (cada um com o seu header) e une tudo com `unionByName(allowMissingColumns=True)`. Na silver, os dois layouts são unificados com `coalesce`.

**Bronze incremental e idempotente.** A bronze só processa arquivos novos e reprocessa sempre os 2 meses mais recentes, porque a CVM republica o mês corrente. A substituição usa `replaceWhere` por arquivo, numa transação atômica. Rodar duas vezes não duplica nada.

**Silver e gold reconstruídas.** As duas usam `CREATE OR REPLACE` / `overwrite`: são idempotentes e simples de manter. Com esse volume, a reconstrução completa leva segundos.

**CNPJ como chave.** Nas duas fontes, o CNPJ é normalizado para `lpad(só dígitos, 14, '0')`. A planilha de classificação perdia os zeros à esquerda (CNPJ lido como número pelo Excel).

**Emenda de séries (classe → subclasse).** Fundos que se adaptaram à CVM 175 durante o período trocaram de série: publicavam cota da classe até uma data e, depois, só das subclasses. Escolher uma única série perderia parte do histórico. A gold faz a emenda:
- o retorno diário é calculado **dentro de cada série** (nunca divide a cota de uma série pela de outra);
- a cada dia, usa a linha da classe quando ela existe e, senão, a **subclasse principal** (a de maior PL);
- PL, captação e cotistas **somam as subclasses**;
- o dia da troca fica sem retorno e é marcado em `fl_emenda`;
- `cota_idx` é um índice encadeado (base 1) contínuo entre as séries.

**Qualidade marcada, não apagada.** Cotas inválidas (`fl_cota_invalida`), PL suspeito (`fl_pl_invalido`) e retornos diários acima de 50% (`fl_ret_extremo`) ficam na tabela com flag. Cada consumidor decide o que excluir.

**Rentabilidade composta.** Rentabilidade de qualquer janela = `exp(Σ ln(1 + ret_dia)) − 1`, nunca a soma dos retornos diários. O CDI de uma janela é calculado da mesma forma.

**Camada de serving.** O Django não consulta o Delta direto: cada consulta passaria por um SQL Warehouse, com latência, cold start e custo. A gold é replicada para o Lakebase (Postgres) via *synced table*, e a aplicação usa o ORM normalmente.

---

## Como executar

### Databricks
1. Crie os volumes `workspace.default.raw_files_cota` e `workspace.default.raw_files_fundos`.
2. Coloque em `raw_files_cota` os arquivos mensais `inf_diario_fi_YYYYMM.csv`, disponíveis em [dados.cvm.gov.br](https://dados.cvm.gov.br/dataset/fi-doc-inf_diario).
3. Coloque a planilha de classificação em `raw_files_fundos` (não incluída no repositório, ver *Dados*).
4. Crie a *synced table* de `gold_retorno_diario` num projeto Lakebase, com a chave primária `(cnpj, dt)` e o modo On-demand.
5. Crie o Job com as 5 tarefas da seção [Orquestração](#orquestração) e execute (manualmente ou com agendamento diário). Alternativa: rode os notebooks na ordem `01` → `04` e sincronize a synced table manualmente.

### Aplicação Django
```bash
cd app
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env          # preencher com os dados de conexão do Lakebase
python manage.py migrate      # cria apenas o SQLite de usuários
python manage.py createsuperuser
python manage.py runserver
```

O banco `lakebase` é somente leitura. Um *database router* impede escrita e migrações nele. Se a credencial for um token OAuth do Lakebase, ela expira em 1 hora: gere um novo, atualize o `.env` e reinicie o servidor.

---

## Dados

- **Informe diário de fundos (CVM):** dados abertos, baixados de dados.cvm.gov.br.
- **CDI:** API SGS do Banco Central (série 12).
- **Planilha de classificação dos fundos:** material de terceiros, **não versionado** neste repositório. É usada para classificar os fundos (grupos de pares) e como gabarito para reconciliar as métricas calculadas.

Nenhum arquivo de dados nem credencial é versionado (ver `.gitignore`).

---

## Limitações

- **Histórico a partir de jan/2025.** As janelas vão até 12 meses. Janelas de 24 e 36 meses exigem carregar 2023–2024 (a bronze já lê os dois layouts).
- **Universo de pares:** fundos disponíveis na planilha de classificação, não a indústria inteira.
- **Viés de sobrevivência:** a classificação é um snapshot dos fundos existentes. Fundos encerrados no período não entram nos pares.
- **% do CDI** não é uma boa medida para fundos de ações. Para esses, o posicionamento no grupo é mais informativo.
- **Correções da CVM em meses antigos** (fora dos 2 últimos) não são detectadas pela bronze.

## Próximos passos

- Automatizar o download dos arquivos da CVM como primeira tarefa do Job. Hoje os CSVs são colocados no volume manualmente.
- Na bronze, detectar arquivos alterados pela data de modificação, e não só os 2 últimos meses.
- Separar as camadas em schemas próprios (`bronze`, `silver`, `gold`).
- Carregar o histórico desde 2023 para janelas de 24 e 36 meses.
- Testes de qualidade automatizados (unicidade de `(cnpj, dt)`, cota > 0, cobertura de datas).
