(function () {
  "use strict";

  const normalizar = (s) =>
    (s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();

  const fmtPct = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const pct = (v) => (v == null || isNaN(v) ? "–" : fmtPct.format(v) + "%");

  const dataBR = (iso) => {
    const [a, m, d] = iso.split("-");
    return `${d}/${m}/${a}`;
  };

  /* ======================================================================
   * Seções 1 e 2: acordeão por classe, busca, filtro Icatu e ordenação
   * ==================================================================== */
  function iniciarSecao(secao) {
    const grupos = Array.from(secao.querySelectorAll("[data-grupo]"));
    const busca = secao.querySelector("[data-busca]");
    const soIcatu = secao.querySelector("[data-so-icatu]");
    const vazio = secao.querySelector("[data-vazio]");

    const definirAberto = (grupo, aberto) => {
      grupo.classList.toggle("aberto", aberto);
      grupo.querySelector("[data-toggle]").setAttribute("aria-expanded", String(aberto));
    };

    grupos.forEach((g) => {
      const linha = g.querySelector("[data-toggle]");
      const alternar = () => definirAberto(g, !g.classList.contains("aberto"));
      linha.addEventListener("click", alternar);
      linha.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); alternar(); }
      });
      g.querySelectorAll(".linha-fundo").forEach((tr) => { tr._busca = normalizar(tr.dataset.nome); });
    });

    secao.querySelector("[data-expandir]").addEventListener("click", () =>
      grupos.forEach((g) => !g.classList.contains("oculto") && definirAberto(g, true)));
    secao.querySelector("[data-recolher]").addEventListener("click", () =>
      grupos.forEach((g) => definirAberto(g, false)));

    function aplicarFiltros() {
      const termo = normalizar(busca.value);
      let visiveis = 0;
      grupos.forEach((g) => {
        let ocultar = soIcatu.checked && !g.classList.contains("tem-icatu");
        let achados = 0;
        g.querySelectorAll(".linha-fundo").forEach((tr) => {
          const bate = !termo || tr._busca.includes(termo);
          tr.classList.toggle("oculto", !bate);
          if (bate) achados++;
        });
        if (termo && achados === 0) ocultar = true;
        g.classList.toggle("oculto", ocultar);
        if (termo && !ocultar) definirAberto(g, true);
        if (!ocultar) visiveis++;
      });
      vazio.hidden = visiveis > 0;
    }

    let timer;
    busca.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(aplicarFiltros, 120); });
    soIcatu.addEventListener("change", aplicarFiltros);

    // Ordenação por coluna, dentro de cada classe.
    const ths = Array.from(secao.querySelectorAll("thead th"));
    ths.forEach((th, idx) => {
      th.addEventListener("click", () => {
        const texto = th.dataset.tipo === "txt";
        const dir = th.dataset.ordem === "desc" ? "asc" : th.dataset.ordem === "asc" ? "desc" : (texto ? "asc" : "desc");
        ths.forEach((o) => delete o.dataset.ordem);
        th.dataset.ordem = dir;
        const fator = dir === "asc" ? 1 : -1;
        grupos.forEach((g) => {
          const linhas = Array.from(g.querySelectorAll(".linha-fundo"));
          linhas.sort((a, b) => {
            const va = a.children[idx].dataset.v ?? "";
            const vb = b.children[idx].dataset.v ?? "";
            if (texto) return fator * va.localeCompare(vb, "pt-BR", { sensitivity: "base" });
            const na = va === "" ? null : parseFloat(va);
            const nb = vb === "" ? null : parseFloat(vb);
            if (na === null && nb === null) return 0;
            if (na === null) return 1;   // vazios sempre no fim
            if (nb === null) return -1;
            return fator * (na - nb);
          });
          linhas.forEach((tr) => g.appendChild(tr));
        });
      });
    });
  }

  document.querySelectorAll("[data-secao]").forEach(iniciarSecao);

  /* ======================================================================
   * Seção 3: histórico de rentabilidade acumulada
   * ==================================================================== */
  const cfgEl = document.getElementById("config-data");
  const fundosEl = document.getElementById("fundos-data");
  if (!cfgEl || !fundosEl || typeof Chart === "undefined") return;

  const cfg = JSON.parse(cfgEl.textContent);
  const fundos = JSON.parse(fundosEl.textContent);
  const PALETA = ["#00BADB", "#1B3157", "#5EBA47", "#01658B", "#F2A93B", "#8E6CC9"];
  const COR_CDI = "#9CA3AF";

  const raiz = document.getElementById("historico");
  const caixa = raiz.querySelector("[data-seletor-caixa]");
  const chipsEl = raiz.querySelector("[data-chips]");
  const buscaSel = raiz.querySelector("[data-seletor-busca]");
  const lista = raiz.querySelector("[data-seletor-lista]");
  const inpInicio = raiz.querySelector("[data-inicio]");
  const inpFim = raiz.querySelector("[data-fim]");
  const botoesPeriodo = Array.from(raiz.querySelectorAll("[data-periodo]"));
  const carregando = raiz.querySelector("[data-carregando]");
  const erroEl = raiz.querySelector("[data-grafico-erro]");

  const porCnpj = new Map(fundos.map((f) => [f.cnpj, f]));
  fundos.forEach((f) => { f._busca = normalizar(f.nome + " " + f.cnpj); });

  // Grupos por classe; classes com Icatu primeiro e, dentro delas, fundos Icatu primeiro.
  const classes = [];
  const idxClasse = new Map();
  fundos.forEach((f) => {
    if (!idxClasse.has(f.classe)) { idxClasse.set(f.classe, classes.length); classes.push({ nome: f.classe, fundos: [] }); }
    classes[idxClasse.get(f.classe)].fundos.push(f);
  });
  classes.forEach((c) => {
    c.icatu = c.fundos.some((f) => f.icatu);
    c.fundos.sort((a, b) => (b.icatu - a.icatu) || (b.pl - a.pl));
  });
  classes.sort((a, b) => b.icatu - a.icatu);

  // Pré-seleção: o fundo Icatu de maior PL.
  const icatuTop = fundos.filter((f) => f.icatu).sort((a, b) => b.pl - a.pl)[0];
  let selecionados = icatuTop ? [icatuTop.cnpj] : [];

  function corDe(cnpj) {
    return PALETA[selecionados.indexOf(cnpj) % PALETA.length];
  }

  function renderChips() {
    chipsEl.innerHTML = "";
    selecionados.forEach((cnpj) => {
      const f = porCnpj.get(cnpj);
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.innerHTML = `<span class="chip-cor"></span><span class="chip-nome"></span><button type="button" aria-label="Remover">×</button>`;
      chip.querySelector(".chip-cor").style.background = corDe(cnpj);
      chip.querySelector(".chip-nome").textContent = f ? f.nome : cnpj;
      chip.title = f ? f.nome : cnpj;
      chip.querySelector("button").addEventListener("click", (e) => { e.stopPropagation(); alternarFundo(cnpj); });
      chipsEl.appendChild(chip);
    });
    buscaSel.placeholder = selecionados.length >= cfg.maxFundos ? `Máximo de ${cfg.maxFundos} fundos` : "Adicionar fundo…";
  }

  function renderLista() {
    const termo = normalizar(buscaSel.value);
    const cheio = selecionados.length >= cfg.maxFundos;
    const frag = document.createDocumentFragment();
    let total = 0;
    if (cheio) {
      const av = document.createElement("div");
      av.className = "seletor-aviso";
      av.textContent = `Limite de ${cfg.maxFundos} fundos atingido. Remova um para adicionar outro.`;
      frag.appendChild(av);
    }
    classes.forEach((c) => {
      const itens = c.fundos.filter((f) => !termo || f._busca.includes(termo)).slice(0, termo ? 200 : 60);
      if (!itens.length) return;
      const titulo = document.createElement("div");
      titulo.className = "seletor-grupo";
      titulo.textContent = c.nome;
      frag.appendChild(titulo);
      itens.forEach((f) => {
        const marcado = selecionados.includes(f.cnpj);
        const item = document.createElement("div");
        item.className = "seletor-item" + (cheio && !marcado ? " desabilitado" : "");
        item.innerHTML = `<input type="checkbox" tabindex="-1"${marcado ? " checked" : ""}><span class="item-nome"></span>${f.icatu ? '<span class="badge">Icatu</span>' : ""}`;
        item.querySelector(".item-nome").textContent = f.nome;
        item.addEventListener("mousedown", (e) => e.preventDefault());
        item.addEventListener("click", () => {
          if (cheio && !marcado) return;
          alternarFundo(f.cnpj);
          buscaSel.focus();
        });
        frag.appendChild(item);
        total++;
      });
    });
    lista.innerHTML = "";
    if (!total) {
      const nada = document.createElement("div");
      nada.className = "seletor-aviso";
      nada.textContent = "Nenhum fundo encontrado.";
      frag.appendChild(nada);
    }
    lista.appendChild(frag);
  }

  function alternarFundo(cnpj) {
    const i = selecionados.indexOf(cnpj);
    if (i >= 0) selecionados.splice(i, 1);
    else if (selecionados.length < cfg.maxFundos) selecionados.push(cnpj);
    renderChips();
    if (!lista.hidden) renderLista();
    agendarCarga();
  }

  caixa.addEventListener("click", () => buscaSel.focus());
  buscaSel.addEventListener("focus", () => { lista.hidden = false; renderLista(); });
  buscaSel.addEventListener("input", renderLista);
  buscaSel.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { lista.hidden = true; buscaSel.blur(); }
    if (e.key === "Backspace" && !buscaSel.value && selecionados.length) alternarFundo(selecionados[selecionados.length - 1]);
  });
  document.addEventListener("click", (e) => {
    if (!raiz.querySelector("[data-seletor]").contains(e.target)) lista.hidden = true;
  });

  // ----- Período -----
  const iso = (d) => d.toISOString().slice(0, 10);
  const dtRef = new Date(cfg.dtRef + "T00:00:00Z");

  function subtrairMeses(d, n) {
    const r = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() - n, 1));
    const ultimo = new Date(Date.UTC(r.getUTCFullYear(), r.getUTCMonth() + 1, 0)).getUTCDate();
    r.setUTCDate(Math.min(d.getUTCDate(), ultimo));
    r.setUTCDate(r.getUTCDate() + 1);
    return r;
  }

  function aplicarPeriodo(chave) {
    let ini;
    if (chave === "3m") ini = iso(subtrairMeses(dtRef, 3));
    else if (chave === "6m") ini = iso(subtrairMeses(dtRef, 6));
    else if (chave === "ano") ini = `${dtRef.getUTCFullYear()}-01-01`;
    else ini = cfg.dtMin;
    if (ini < cfg.dtMin) ini = cfg.dtMin;
    inpInicio.value = ini;
    inpFim.value = cfg.dtRef;
    botoesPeriodo.forEach((b) => b.classList.toggle("ativo", b.dataset.periodo === chave));
  }

  botoesPeriodo.forEach((b) => b.addEventListener("click", () => { aplicarPeriodo(b.dataset.periodo); agendarCarga(); }));
  [inpInicio, inpFim].forEach((inp) => inp.addEventListener("change", () => {
    botoesPeriodo.forEach((b) => b.classList.remove("ativo"));
    agendarCarga();
  }));

  // ----- Gráfico -----
  Chart.defaults.font.family = '"Inter", system-ui, sans-serif';
  Chart.defaults.color = "#6B7280";

  const grafico = new Chart(document.getElementById("grafico-historico"), {
    type: "line",
    data: { labels: [], datasets: [] },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 250 },
      interaction: { mode: "index", intersect: false },
      elements: { point: { radius: 0, hoverRadius: 4 }, line: { borderWidth: 2, tension: 0 } },
      scales: {
        x: {
          grid: { display: false },
          ticks: { maxTicksLimit: 8, maxRotation: 0, autoSkip: true },
        },
        y: {
          grid: { color: "#EEF2F6" },
          border: { display: false },
          ticks: { callback: (v) => pct(v) },
        },
      },
      plugins: {
        legend: { position: "bottom", labels: { usePointStyle: true, pointStyle: "line", boxWidth: 28, padding: 18 } },
        tooltip: {
          backgroundColor: "#1B3157",
          padding: 12,
          itemSort: (a, b) => (b.parsed.y ?? -Infinity) - (a.parsed.y ?? -Infinity),
          callbacks: { label: (ctx) => ` ${ctx.dataset.label}: ${pct(ctx.parsed.y)}` },
        },
      },
    },
  });

  let controlador = null;
  let timerCarga = null;
  function agendarCarga() { clearTimeout(timerCarga); timerCarga = setTimeout(carregar, 200); }

  async function carregar() {
    const ini = inpInicio.value || cfg.dtMin;
    const fim = inpFim.value || cfg.dtRef;
    erroEl.hidden = true;
    if (ini > fim) { mostrarErro("A data inicial deve ser anterior à final."); return; }

    const params = new URLSearchParams();
    selecionados.forEach((c) => params.append("cnpj", c));
    params.set("inicio", ini);
    params.set("fim", fim);

    if (controlador) controlador.abort();
    controlador = new AbortController();
    carregando.hidden = false;
    try {
      const resp = await fetch(`${cfg.api}?${params}`, {
        signal: controlador.signal,
        headers: { Accept: "application/json" },
        credentials: "same-origin",
      });
      if (resp.status === 401 || resp.status === 403) { window.location.href = "/login/"; return; }
      const json = await resp.json();
      if (!resp.ok) throw new Error(json.erro || "Erro ao carregar o histórico.");
      desenhar(json);
    } catch (e) {
      if (e.name === "AbortError") return;
      mostrarErro(e.message || "Erro ao carregar o histórico.");
    } finally {
      carregando.hidden = true;
    }
  }

  function mostrarErro(msg) {
    grafico.data.labels = [];
    grafico.data.datasets = [];
    grafico.update();
    erroEl.textContent = msg;
    erroEl.hidden = false;
  }

  function desenhar(json) {
    if (!json.datas.length) { mostrarErro("Sem dados no período selecionado."); return; }
    const em100 = (arr) => arr.map((v) => (v == null ? null : v * 100));
    const datasets = json.series.map((s) => ({
      label: s.nome,
      data: em100(s.valores),
      borderColor: corDe(s.cnpj),
      backgroundColor: corDe(s.cnpj),
      spanGaps: false,
    }));
    datasets.push({
      label: "CDI",
      data: em100(json.cdi),
      borderColor: COR_CDI,
      backgroundColor: COR_CDI,
      borderDash: [6, 4],
      borderWidth: 1.75,
    });
    grafico.data.labels = json.datas.map(dataBR);
    grafico.data.datasets = datasets;
    grafico.update();
  }

  aplicarPeriodo("ano");
  renderChips();
  carregar();
})();
