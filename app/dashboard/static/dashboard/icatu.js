(function () {
  "use strict";

  const cfgEl = document.getElementById("icatu-config");
  if (!cfgEl || typeof Chart === "undefined") return;
  const cfg = JSON.parse(cfgEl.textContent);
  if (!cfg.fundos.length) return;

  /* ---------------- Formatação pt-BR ---------------- */
  const nf = (casas) => new Intl.NumberFormat("pt-BR", { minimumFractionDigits: casas, maximumFractionDigits: casas });
  const nf2 = nf(2), nf1 = nf(1);
  const vazio = (v) => v === null || v === undefined || Number.isNaN(v);
  const pct = (v) => (vazio(v) ? "–" : nf2.format(v * 100) + "%");
  const num = (v) => (vazio(v) ? "–" : nf2.format(v));
  const mi = (v) => (vazio(v) ? "–" : "R$ " + nf1.format(v / 1e6) + " mi");
  const comSinal = (txt, v) => (v > 0 ? "+" : "") + txt;
  const dataBR = (iso) => { if (!iso) return "–"; const [a, m, d] = iso.split("-"); return `${d}/${m}/${a}`; };
  const fmtValor = { pct, num, mi };
  const fmtDif = {
    pct: (d) => comSinal(nf2.format(d * 100), d) + " p.p.",
    num: (d) => comSinal(nf2.format(d), d),
    mi: (d) => comSinal("R$ " + nf1.format(d / 1e6) + " mi", d),
  };

  /* ---------------- Cores ---------------- */
  const COR = { sel: "#00BADB", icatu: "#1B3157", par: "#B8C2CE", cdi: "#9CA3AF", mediana: "#1B3157" };

  /* ---------------- Estado e elementos ---------------- */
  const estado = { cnpj: cfg.selecionado, grupo: cfg.grupo, janela: cfg.janela, verTodos: false, ordem: null };
  const $ = (s) => document.querySelector(s);
  const selFundo = $("[data-fundo]");
  const pillsGrupo = Array.from(document.querySelectorAll("[data-grupo]"));
  const pillsJanela = Array.from(document.querySelectorAll("[data-janela]"));
  const info = $("[data-info]");
  const alertas = $("[data-alertas]");
  const cardsEl = $("[data-cards]");
  const paresEl = $("[data-pares]");
  const btnTodos = $("[data-ver-todos]");
  const carregando = $("[data-carregando]");
  const acumSub = $("[data-acum-sub]");
  const linhasMapa = Array.from(document.querySelectorAll(".icatu-mapa-linha"));

  cfg.fundos.forEach((f) => {
    const o = document.createElement("option");
    o.value = f.cnpj;
    o.textContent = f.nome;
    selFundo.appendChild(o);
  });

  function sincronizarControles() {
    selFundo.value = estado.cnpj;
    pillsGrupo.forEach((b) => b.classList.toggle("ativo", b.dataset.grupo === estado.grupo));
    pillsJanela.forEach((b) => b.classList.toggle("ativo", b.dataset.janela === estado.janela));
    linhasMapa.forEach((tr) => tr.classList.toggle("icatu-ativo", tr.dataset.cnpj === estado.cnpj));
  }

  function mudar(campo, valor) {
    if (estado[campo] === valor) return;
    estado[campo] = valor;
    if (campo !== "janela") estado.verTodos = false;
    if (campo === "cnpj") {
      const url = new URL(window.location.href);
      url.searchParams.set("cnpj", valor);
      history.replaceState(null, "", url);
    }
    sincronizarControles();
    carregar();
  }

  selFundo.addEventListener("change", () => mudar("cnpj", selFundo.value));
  pillsGrupo.forEach((b) => b.addEventListener("click", () => mudar("grupo", b.dataset.grupo)));
  pillsJanela.forEach((b) => b.addEventListener("click", () => mudar("janela", b.dataset.janela)));
  linhasMapa.forEach((tr) => {
    const ir = () => {
      mudar("cnpj", tr.dataset.cnpj);
      document.getElementById("detalhe").scrollIntoView({ behavior: "smooth", block: "start" });
    };
    tr.addEventListener("click", ir);
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ir(); } });
  });

  /* ---------------- Plugin de linhas de referência ---------------- */
  const pluginRefs = {
    id: "icatuRefs",
    beforeDatasetsDraw(chart, _args, o) {
      const q = o && o.quadrante;
      if (!q || vazio(q.x) || vazio(q.y)) return;
      const { ctx, chartArea: a, scales } = chart;
      const px = Math.min(Math.max(scales.x.getPixelForValue(q.x), a.left), a.right);
      const py = Math.min(Math.max(scales.y.getPixelForValue(q.y), a.top), a.bottom);
      ctx.save();
      ctx.fillStyle = "rgba(94, 186, 71, 0.07)";
      ctx.fillRect(a.left, a.top, px - a.left, py - a.top);
      ctx.fillStyle = "#3E8E2C";
      ctx.font = '600 11px "Inter", system-ui, sans-serif';
      ctx.textBaseline = "top";
      ctx.fillText("Mais retorno, menos risco", a.left + 8, a.top + 6);
      ctx.restore();
    },
    afterDatasetsDraw(chart, _args, o) {
      if (!o) return;
      const { ctx, chartArea: a, scales } = chart;
      ctx.save();
      ctx.font = '600 11px "Inter", system-ui, sans-serif';
      (o.verticais || []).forEach((l) => {
        if (vazio(l.valor)) return;
        const px = scales.x.getPixelForValue(l.valor);
        if (px < a.left || px > a.right) return;
        ctx.strokeStyle = l.cor || "#6B7280";
        ctx.lineWidth = l.largura || 1;
        ctx.setLineDash(l.tracejado ? [4, 4] : []);
        ctx.beginPath(); ctx.moveTo(px, a.top); ctx.lineTo(px, a.bottom); ctx.stroke();
        if (l.rotulo) {
          ctx.fillStyle = l.cor || "#6B7280";
          ctx.textAlign = "center"; ctx.textBaseline = "bottom";
          ctx.fillText(l.rotulo, px, a.top - 2);
        }
      });
      (o.horizontais || []).forEach((l) => {
        if (vazio(l.valor)) return;
        const py = scales.y.getPixelForValue(l.valor);
        if (py < a.top || py > a.bottom) return;
        ctx.strokeStyle = l.cor || "#6B7280";
        ctx.lineWidth = 1;
        ctx.setLineDash(l.tracejado ? [4, 4] : []);
        ctx.beginPath(); ctx.moveTo(a.left, py); ctx.lineTo(a.right, py); ctx.stroke();
      });
      ctx.setLineDash([]);
      // Rótulo do fundo selecionado.
      chart.data.datasets.forEach((ds, i) => {
        if (!ds.icatuRotulo) return;
        const meta = chart.getDatasetMeta(i);
        meta.data.forEach((pt, j) => {
          const nome = ds.data[j] && ds.data[j].nome;
          if (!nome) return;
          const texto = nome.length > 34 ? nome.slice(0, 33) + "…" : nome;
          ctx.font = '700 11px "Inter", system-ui, sans-serif';
          const w = ctx.measureText(texto).width;
          let x = pt.x + 10;
          if (x + w > a.right) x = pt.x - 10 - w;
          ctx.fillStyle = "rgba(255,255,255,.85)";
          ctx.fillRect(x - 3, pt.y - 16, w + 6, 15);
          ctx.fillStyle = "#00839B";
          ctx.textAlign = "left"; ctx.textBaseline = "bottom";
          ctx.fillText(texto, x, pt.y - 3);
        });
      });
      ctx.restore();
    },
  };

  Chart.defaults.font.family = '"Inter", system-ui, sans-serif';
  Chart.defaults.color = "#6B7280";
  const tooltipBase = { backgroundColor: "#1B3157", padding: 10, displayColors: false };

  function jitter(cnpj) {
    let h = 0;
    for (const ch of cnpj) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
    return ((h % 1000) / 1000 - 0.5) * 1.3;
  }

  function separarPontos(pontos, montar) {
    const pares = [], icatu = [], sel = [];
    pontos.forEach((p) => {
      const d = montar(p);
      if (d === null) return;
      (p.selecionado ? sel : p.icatu ? icatu : pares).push(d);
    });
    return [
      { label: "Pares", data: pares, backgroundColor: COR.par, borderColor: COR.par, pointRadius: 4.5, pointHoverRadius: 6, order: 3 },
      { label: "Outros Icatu", data: icatu, backgroundColor: COR.icatu, borderColor: COR.icatu, pointRadius: 5.5, pointHoverRadius: 7, order: 2 },
      { label: "Fundo selecionado", data: sel, backgroundColor: COR.sel, borderColor: "#fff", borderWidth: 2, pointRadius: 9, pointHoverRadius: 10, order: 1, icatuRotulo: true },
    ];
  }

  const legendaPontos = { position: "bottom", labels: { usePointStyle: true, pointStyle: "circle", boxWidth: 8, padding: 16 } };

  const regua = new Chart($("[data-regua]"), {
    type: "scatter",
    data: { datasets: [] },
    plugins: [pluginRefs],
    options: {
      maintainAspectRatio: false, animation: { duration: 200 },
      layout: { padding: { top: 16 } },
      scales: {
        x: { grid: { color: "#EEF2F6" }, border: { display: false }, ticks: { callback: (v) => pct(v) } },
        y: { display: false, min: -1, max: 1 },
      },
      plugins: {
        legend: legendaPontos,
        tooltip: { ...tooltipBase, callbacks: { label: (c) => `${c.raw.nome}: ${pct(c.raw.x)}` } },
        icatuRefs: {},
      },
    },
  });

  const scatter = new Chart($("[data-scatter]"), {
    type: "scatter",
    data: { datasets: [] },
    plugins: [pluginRefs],
    options: {
      maintainAspectRatio: false, animation: { duration: 200 },
      scales: {
        x: { title: { display: true, text: "Volatilidade a.a." }, grid: { color: "#EEF2F6" }, ticks: { callback: (v) => pct(v) } },
        y: { title: { display: true, text: "Rentabilidade" }, grid: { color: "#EEF2F6" }, ticks: { callback: (v) => pct(v) } },
      },
      plugins: {
        legend: legendaPontos,
        tooltip: {
          ...tooltipBase,
          callbacks: {
            title: (items) => items[0].raw.nome,
            label: (c) => [`Rentab.: ${pct(c.raw.y)}`, `Vol. a.a.: ${pct(c.raw.x)}`, `Sharpe: ${num(c.raw.sharpe)}`],
          },
        },
        icatuRefs: {},
      },
    },
  });

  const acum = new Chart($("[data-acumulado]"), {
    type: "line",
    data: { labels: [], datasets: [] },
    options: {
      maintainAspectRatio: false, animation: { duration: 200 },
      interaction: { mode: "index", intersect: false },
      elements: { point: { radius: 0, hoverRadius: 4 }, line: { borderWidth: 2, tension: 0 } },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 7, maxRotation: 0, autoSkip: true } },
        y: { grid: { color: "#EEF2F6" }, border: { display: false }, ticks: { callback: (v) => nf2.format(v) + "%" } },
      },
      plugins: {
        legend: {
          position: "bottom",
          labels: { usePointStyle: true, pointStyle: "line", boxWidth: 26, padding: 14, filter: (it, data) => !data.datasets[it.datasetIndex].icatuOculto },
        },
        tooltip: {
          backgroundColor: "#1B3157", padding: 10,
          filter: (it) => it.parsed.y !== null,
          callbacks: { label: (c) => ` ${c.dataset.icatuNome || c.dataset.label}: ${vazio(c.parsed.y) ? "–" : nf2.format(c.parsed.y) + "%"}` },
        },
      },
    },
  });

  /* ---------------- Carga ---------------- */
  const memoria = new Map();
  let controlador = null;

  async function buscar(url, sinal) {
    if (memoria.has(url)) return memoria.get(url);
    const r = await fetch(url, { signal: sinal, headers: { Accept: "application/json" }, credentials: "same-origin" });
    if (r.status === 401 || r.status === 403) { window.location.href = "/login/?next=" + encodeURIComponent(location.pathname + location.search); throw new Error("Sessão expirada."); }
    const j = await r.json();
    if (!r.ok) throw new Error(j.erro || "Erro ao carregar os dados.");
    memoria.set(url, j);
    return j;
  }

  async function carregar() {
    const qs = new URLSearchParams({ cnpj: estado.cnpj, grupo: estado.grupo, janela: estado.janela });
    if (controlador) controlador.abort();
    controlador = new AbortController();
    const sinal = controlador.signal;
    const timer = setTimeout(() => { carregando.hidden = false; }, 120);
    try {
      const [det, ac] = await Promise.all([
        buscar(`${cfg.apiDetalhe}?${qs}`, sinal),
        buscar(`${cfg.apiAcumulado}?${qs}`, sinal),
      ]);
      if (sinal.aborted) return;
      desenhar(det, ac);
    } catch (e) {
      if (e.name === "AbortError") return;
      alertas.innerHTML = "";
      alertas.appendChild(alerta(e.message, true));
    } finally {
      clearTimeout(timer);
      if (!sinal.aborted) carregando.hidden = true;
    }
  }

  function alerta(texto, erro) {
    const d = document.createElement("div");
    d.className = "icatu-alerta" + (erro ? " icatu-alerta-erro" : "");
    d.textContent = texto;
    return d;
  }

  /* ---------------- Desenho ---------------- */
  let ultimo = null;

  function desenhar(det, ac) {
    ultimo = det;
    const g = det.grupo, j = det.janela;
    info.innerHTML = "";
    const partes = [
      ["Grupo", `${g.rotulo}: ${g.nome}`],
      ["Fundos no grupo", String(g.n_total)],
      ["Elegíveis na janela", String(g.n_elegiveis)],
      ["Janela", `${dataBR(j.inicio)} a ${dataBR(j.fim)}`],
    ];
    partes.forEach(([k, v], i) => {
      if (i) info.appendChild(document.createTextNode(" · "));
      info.appendChild(document.createTextNode(k + ": "));
      const s = document.createElement("strong"); s.textContent = v; info.appendChild(s);
    });

    alertas.innerHTML = "";
    if (!det.fundo.elegivel) alertas.appendChild(alerta(`Fundo fora do ranking nesta janela (histórico incompleto: iniciou em ${dataBR(det.fundo.inicio)}). Os valores aparecem só para referência.`));
    if (g.pequeno) alertas.appendChild(alerta(`Grupo pequeno para ranking: ${g.n_elegiveis} fundo(s) elegível(is) nesta janela. Quartis e percentis não são exibidos.`));

    desenharCards(det);
    desenharRegua(det);
    desenharScatter(det);
    desenharAcumulado(ac, det);
    desenharTabela();
  }

  function badgeRank(rank, elegivel, pequeno) {
    if (!elegivel) return { texto: "fora do ranking", classe: "icatu-qx" };
    if (pequeno || !rank || !rank.quartil) return { texto: "grupo pequeno para ranking", classe: "icatu-qx" };
    return { texto: `#${rank.pos} de ${rank.n} · Q${rank.quartil}`, classe: `icatu-q${rank.quartil}` };
  }

  function desenharCards(det) {
    cardsEl.innerHTML = "";
    det.cards.forEach((c) => {
      const el = document.createElement("div");
      el.className = "icatu-card";
      const fv = fmtValor[c.formato];
      const b = badgeRank(c.rank, det.fundo.elegivel, det.grupo.pequeno);
      let dif = "–", cls = "";
      if (!vazio(c.diferenca)) {
        const seta = c.melhor === true ? "▲ " : c.melhor === false ? "▼ " : "";
        dif = seta + fmtDif[c.formato](c.diferenca) + " vs. mediana";
        cls = c.melhor === true ? " icatu-melhor" : c.melhor === false ? " icatu-pior" : "";
      }
      el.innerHTML = `
        <span class="icatu-card-rotulo"></span>
        <span class="icatu-card-valor"></span>
        <span class="icatu-card-mediana"></span>
        <span class="icatu-card-dif${cls}"></span>
        <span class="icatu-card-badge ${b.classe}"></span>`;
      el.querySelector(".icatu-card-rotulo").textContent = c.rotulo + (c.maior_melhor ? "" : " (menor é melhor)");
      el.querySelector(".icatu-card-valor").textContent = fv(c.valor);
      el.querySelector(".icatu-card-mediana").textContent = "Mediana do grupo: " + fv(c.mediana);
      el.querySelector(".icatu-card-dif").textContent = dif;
      el.querySelector(".icatu-card-badge").textContent = b.texto;
      cardsEl.appendChild(el);
    });
  }

  function desenharRegua(det) {
    regua.data.datasets = separarPontos(det.pontos, (p) => (vazio(p.rentab) ? null : { x: p.rentab, y: jitter(p.cnpj), nome: p.nome }));
    const f = det.faixa;
    regua.options.plugins.icatuRefs = {
      verticais: [
        { valor: f.p25, cor: "#6B7280", tracejado: true, rotulo: "P25" },
        { valor: f.mediana, cor: "#1B3157", largura: 1.5, rotulo: "Mediana" },
        { valor: f.p75, cor: "#6B7280", tracejado: true, rotulo: "P75" },
      ],
    };
    regua.update();
  }

  function desenharScatter(det) {
    scatter.data.datasets = separarPontos(det.pontos, (p) =>
      vazio(p.rentab) || vazio(p.vol) ? null : { x: p.vol, y: p.rentab, nome: p.nome, sharpe: p.sharpe });
    scatter.options.plugins.icatuRefs = {
      verticais: [{ valor: det.mediana_vol, cor: "#9CA3AF", tracejado: true }],
      horizontais: [{ valor: det.faixa.mediana, cor: "#9CA3AF", tracejado: true }],
      quadrante: { x: det.mediana_vol, y: det.faixa.mediana },
    };
    scatter.update();
  }

  function desenharAcumulado(ac, det) {
    const p100 = (arr) => arr.map((v) => (vazio(v) ? null : v * 100));
    acum.data.labels = ac.datas.map(dataBR);
    acum.data.datasets = [
      { label: det.fundo.nome, data: p100(ac.fundo), borderColor: COR.sel, backgroundColor: COR.sel, borderWidth: 2.5, order: 1 },
      { label: `Mediana dos pares (${ac.n_pares})`, data: p100(ac.mediana), borderColor: COR.mediana, backgroundColor: COR.mediana, order: 2 },
      { label: "P25", icatuNome: "P25 dos pares", icatuOculto: true, data: p100(ac.p25), borderColor: "transparent", backgroundColor: "transparent", pointHoverRadius: 0, order: 4 },
      { label: "Faixa P25–P75", icatuNome: "P75 dos pares", data: p100(ac.p75), borderColor: "transparent", backgroundColor: "rgba(27, 49, 87, 0.09)", fill: "-1", pointHoverRadius: 0, order: 5, pointStyle: "rect" },
      { label: "CDI", data: p100(ac.cdi), borderColor: COR.cdi, backgroundColor: COR.cdi, borderDash: [6, 4], borderWidth: 1.75, order: 3 },
    ];
    acum.update();
    acumSub.textContent = det.janela.chave === "inicio"
      ? `Desde o início do fundo (${dataBR(det.fundo.inicio)}): pares que já existiam nessa data, recomeçando do zero. A mediana é dos acumulados, não da rentabilidade diária.`
      : "Fundo × mediana dos acumulados dos pares elegíveis × CDI, recomeçando do zero no início da janela.";
  }

  /* ---------------- Tabela de pares ---------------- */
  const colunas = {
    pos: { txt: false, melhorDesc: false },
    nome: { txt: true },
    gestor: { txt: true },
    rentab: { melhorDesc: true },
    pct_cdi: { melhorDesc: true },
    vol: { melhorDesc: false },
    sharpe: { melhorDesc: true },
    dd: { melhorDesc: true },
    pl: { melhorDesc: true },
  };
  const ths = Array.from(document.querySelectorAll(".icatu-pares thead th"));
  ths.forEach((th) => th.addEventListener("click", () => {
    const col = th.dataset.col;
    const def = colunas[col];
    const melhor = def.txt ? "asc" : def.melhorDesc ? "desc" : "asc";
    const atual = estado.ordem && estado.ordem.col === col ? estado.ordem.dir : null;
    estado.ordem = { col, dir: atual ? (atual === "asc" ? "desc" : "asc") : melhor };
    desenharTabela();
  }));
  btnTodos.addEventListener("click", () => { estado.verTodos = !estado.verTodos; desenharTabela(); });

  function ordenar(linhas) {
    const o = estado.ordem;
    if (!o) return linhas.slice();  // ordem padrão do servidor: rentabilidade
    const f = o.dir === "asc" ? 1 : -1;
    const txt = colunas[o.col].txt;
    return linhas.slice().sort((a, b) => {
      if (a.elegivel !== b.elegivel) return a.elegivel ? -1 : 1;  // fora do ranking sempre no fim
      const va = a[o.col], vb = b[o.col];
      if (vazio(va) && vazio(vb)) return 0;
      if (vazio(va)) return 1;
      if (vazio(vb)) return -1;
      return txt ? f * String(va).localeCompare(String(vb), "pt-BR", { sensitivity: "base" }) : f * (va - vb);
    });
  }

  function desenharTabela() {
    if (!ultimo) return;
    const todas = ordenar(ultimo.tabela);
    ths.forEach((th) => {
      if (estado.ordem && th.dataset.col === estado.ordem.col) th.dataset.ordem = estado.ordem.dir;
      else delete th.dataset.ordem;
    });

    // Top 10 + selecionado com 2 vizinhos acima e abaixo.
    const iSel = todas.findIndex((l) => l.selecionado);
    const mostrar = new Set();
    if (estado.verTodos) todas.forEach((_, i) => mostrar.add(i));
    else {
      for (let i = 0; i < Math.min(10, todas.length); i++) mostrar.add(i);
      if (iSel >= 0) for (let i = Math.max(0, iSel - 2); i <= Math.min(todas.length - 1, iSel + 2); i++) mostrar.add(i);
    }
    btnTodos.hidden = todas.length <= mostrar.size && !estado.verTodos;
    btnTodos.textContent = estado.verTodos ? "Mostrar resumo" : `Ver todos (${todas.length})`;

    paresEl.innerHTML = "";
    let anterior = -1;
    todas.forEach((l, i) => {
      if (!mostrar.has(i)) return;
      if (anterior >= 0 && i > anterior + 1) {
        const gap = document.createElement("tr");
        gap.className = "icatu-gap";
        gap.innerHTML = `<td colspan="9">• • •</td>`;
        paresEl.appendChild(gap);
      }
      anterior = i;
      const tr = document.createElement("tr");
      tr.className = [l.selecionado ? "icatu-sel" : l.icatu ? "icatu-outro" : "", l.elegivel ? "" : "icatu-fora-rk"].join(" ").trim();
      const cel = (txt, cls) => { const td = document.createElement("td"); td.className = cls || "num"; td.textContent = txt; tr.appendChild(td); return td; };
      cel(l.pos ? `#${l.pos}` : "–", "num icatu-pos");
      const tdNome = cel("", "col-nome");
      const nome = document.createElement("span"); nome.className = "fundo-nome"; nome.textContent = l.nome; tdNome.appendChild(nome);
      if (l.icatu) { const b = document.createElement("span"); b.className = "badge"; b.textContent = "Icatu"; tdNome.appendChild(b); }
      if (!l.elegivel) { const s = document.createElement("span"); s.className = "icatu-tag-fora"; s.textContent = `fora do ranking (histórico incompleto, início ${dataBR(l.inicio)})`; tdNome.appendChild(s); }
      cel(l.gestor || "–", "icatu-esq");
      const tdR = cel(pct(l.rentab)); if (l.rentab < 0) tdR.classList.add("neg");
      cel(pct(l.pct_cdi));
      cel(pct(l.vol));
      cel(num(l.sharpe));
      const tdD = cel(pct(l.dd)); if (l.dd < 0) tdD.classList.add("neg");
      cel(mi(l.pl));
      paresEl.appendChild(tr);
    });
  }

  sincronizarControles();
  carregar();
})();
