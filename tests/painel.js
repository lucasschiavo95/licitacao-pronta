// Compara a sugestão que a tela calcula com os custos digitados com a do Python. Também abre a análise que vai para terceiros.
// Uso: node tests/painel.js painel.html gabarito.json analise.html
const { chromium } = require("playwright");
const [, , pagina, gabarito, analise] = process.argv;
const { custos, editais } = JSON.parse(require("fs").readFileSync(gabarito, "utf8"));
const limpo = s => s.replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim();
// Conta de mentira, no formato do banco do claude.ai, dividida entre dois aparelhos (contextos com localStorage separado)
async function aparelho(b, erros, conta) {
  const c = await b.newContext(), p = await c.newPage();
  p.setDefaultTimeout(8000);
  p.on("pageerror", e => erros.push("aparelho: " + e.message));
  if (conta) {
    await p.exposeFunction("_le", col => Object.entries(conta.docs[col] || {}));
    await p.exposeFunction("_poe", (col, id, v) => { if (conta.fora) throw new Error("fora do ar"); conta.docs[col] ??= {}; if (v) conta.docs[col][id] = v; else delete conta.docs[col][id]; });
    await p.addInitScript(() => {
      const db = { collection: col => ({
        doc: id => { if (!/^[\w\-.~:@+]+$/.test(id)) throw new TypeError("caminho inválido: " + id); return { set: v => _poe(col, id, v), delete: () => _poe(col, id, null) }; },
        onSnapshot: f => { let antes; const olha = async () => { const l = await _le(col), j = JSON.stringify(l); if (j !== antes) { antes = j; f({ metadata: { fromCache: false }, docs: l.map(([id, v]) => ({ id, data: () => v })) }); } setTimeout(olha, 60); }; olha(); },
      }) };
      window.claude = { use: async n => n === "db" ? db : null };
    });
  }
  await p.goto("file://" + pagina);
  return p;
}
const nome = p => p.locator("h1").textContent(), cartoes = p => p.locator(".e").count();
const abreEdital = async (p, i) => { await p.locator(".e .abre").nth(i).click(); await p.locator("[role=tablist]").waitFor(); };
const volta = async p => { await p.locator("header .volta, nav button:first-child").first().click(); await p.waitForFunction(() => document.querySelector("nav button:first-child[aria-current]")); };
const custosDe = async p => { await p.getByRole("button", { name: /^Custos/ }).click(); await p.locator("h1", { hasText: "Seus custos" }).waitFor(); };
const guardado = (p, o, v) => p.waitForFunction(([o, v]) => Object.values(JSON.parse(localStorage.getItem(`radar-${o}-` + JSON.parse(document.getElementById("d").textContent).cliente) || "{}")).includes(v), [o, v]);
async function marcas(b, erros) {
  const quer = (ok, t) => { if (!ok) erros.push("marcas: " + t); }, marca = (p, t) => p.locator(".pe").getByRole("button", { name: t }).click();
  // Sem conta: vale no aparelho
  const s = await aparelho(b, erros), n = await cartoes(s), qual = await s.locator(".e").nth(1).getAttribute("data-id");
  await abreEdital(s, 1); await marca(s, "Vou disputar"); await volta(s);
  quer(await s.locator(".e").first().getAttribute("data-id") === qual && await s.locator(".e.sim").count() === 1, "o marcado não foi para o começo");
  await abreEdital(s, 1); const de = await s.url(); await marca(s, "Não interessa");
  quer(s.url() !== de, "recusar não levou ao próximo"); await volta(s);
  quer(await cartoes(s) === n - 1, "o recusado continua na lista");
  await s.reload();
  quer(await cartoes(s) === n - 1, "a marca se perdeu ao recarregar");
  await s.locator(".fil").getByRole("button", { name: "Não interessa 1" }).click();
  quer(await cartoes(s) === 1, "o filtro Não interessa não mostra o recusado");
  await s.locator(".e .lado button").click();
  quer(await cartoes(s) === n && !await s.locator(".fil").getByRole("button", { name: /Não interessa/ }).count(), "desmarcar não trouxe de volta");
  await s.locator(".e .lado button").last().click();
  quer(await cartoes(s) === n - 1, "recusar pelo cartão não funcionou");
  await s.getByRole("button", { name: "Desfazer" }).click();
  quer(await cartoes(s) === n, "Desfazer não trouxe de volta");
  // Documentos: marcar vale depois de recarregar
  await abreEdital(s, 0); await s.locator("#aba-docs").click();
  const caixa = s.locator("#" + await s.locator(".docs input[type=checkbox]:not(:checked)").first().getAttribute("id")), txt = () => s.locator("#aba-docs").innerText(), antes = await txt();
  await caixa.check(); quer(await txt() !== antes, "a contagem de documentos não mudou");
  await s.reload(); await s.locator("#aba-docs").click(); quer(await caixa.isChecked(), "o documento marcado se perdeu"); await volta(s);
  // Documento da empresa: informado uma vez, vale em todos; o que vence antes da sessão é avisado
  await s.getByRole("button", { name: /^Documentos/ }).click();
  const fed = s.locator("li", { has: s.locator("#doc-cnd_federal") }), sessoes = await s.evaluate(() => JSON.parse(document.getElementById("d").textContent).editais.map(e => e.sessao.slice(0, 10)).sort());
  await fed.locator("#doc-cnd_federal").setChecked(true); await fed.locator("input[type=date]").fill("2098-01-01");
  const meio = sessoes[0]; await fed.locator("input[type=date]").fill(meio); await volta(s);
  for (let i = 0; i < n; i++) {
    const data = (await s.evaluate(i => { const id = document.querySelectorAll(".e")[i].dataset.id; return JSON.parse(document.getElementById("d").textContent).editais.find(e => e.id === id).sessao.slice(0, 10); }, i));
    await abreEdital(s, i); await s.locator("#aba-docs").click();
    quer(/Vence antes/.test(await fed.innerText()) === data > meio, "validade da empresa errada no edital de " + data); await volta(s);
  }
  await s.getByRole("button", { name: /^Documentos/ }).click(); const ds = await s.locator(".docs li").count(), ruins = await s.locator(".docs em.bad", { hasText: /^(Falta|Vencida)$/ }).count(), livres = await s.locator(".docs input[type=checkbox]:not(:checked)").count();
  quer((await s.locator("h1 ~ p.sub").last().innerText()).startsWith(`${ds - Math.max(ruins, livres)} de ${ds} `), "a conta de documentos prontos não bate"); await volta(s);
  // Compro por caixa, menor lance, anotação e aba que abre no começo
  await custosDe(s); const it = s.locator(".it").first(); await it.getByRole("button", { name: "Compro por caixa" }).click();
  await it.locator(".cx input").nth(0).fill("30,00"); await it.locator(".cx input").nth(1).fill("400");
  quer(await it.locator(".custo>input").inputValue() === "0,075", "a conta da caixa está errada"); await volta(s);
  await s.setViewportSize({ width: 390, height: 600 }); await abreEdital(s, 0); await s.locator("#nota").fill("ligar para o fornecedor");
  await s.evaluate(() => scrollTo(0, 9999)); await s.locator("#aba-preco").click();
  quer(await s.evaluate(() => document.querySelector("#parte-preco").getBoundingClientRect().top >= 0), "a aba não abriu no começo");
  await s.reload(); quer(await s.locator("#nota").inputValue() === "ligar para o fornecedor", "a anotação se perdeu"); await volta(s);
  quer(await s.locator(".nota").count() === 1, "a anotação não aparece na lista"); await s.setViewportSize({ width: 1280, height: 720 });
  // Dado estragado no navegador é ignorado
  await s.evaluate(() => { const d = JSON.parse(document.getElementById("d").textContent), t = {}; for (const e of d.editais) for (const i of e.itens) t[i.produto] = "abc"; localStorage.setItem("radar-custos-" + d.cliente, JSON.stringify(t)); });
  await s.reload(); await custosDe(s);
  quer(!/abc|NaN/.test(await s.locator("main").innerText()) && !(await s.$$eval(".custo>input", x => x.map(q => q.value))).includes("abc"), "custo estragado entrou na conta");
  // Com conta: um aparelho vê o que o outro fez
  const conta = { docs: {} }, x = await aparelho(b, erros, conta), y = await aparelho(b, erros, conta);
  await abreEdital(x, 0); await marca(x, "Não interessa"); await volta(x);
  await y.waitForFunction(n => document.querySelectorAll(".e").length === n - 1, n);
  await custosDe(y); await y.locator(".custo>input").first().fill("3,21"); await y.locator(".custo>input").first().blur();
  await guardado(x, "custos", 3.21);
  quer(/na sua conta/.test(await y.locator(".onde").textContent()), "não diz que ficou na conta");
  // Conta fora do ar: fica pendente e segue na próxima abertura, sem ser apagado pelo que está na conta
  conta.fora = true; await abreEdital(x, 0); await marca(x, "Vou disputar"); await x.waitForTimeout(900);
  conta.fora = false; await x.reload(); await guardado(y, "marcas", "sim");
}
(async () => {
  const b = await chromium.launch(), p = await b.newPage(), erros = [];
  p.setDefaultTimeout(8000);
  p.on("pageerror", e => erros.push(e.message));
  await p.goto("file://" + pagina);
  await custosDe(p);
  for (const [produto, valor] of Object.entries(custos)) {
    const campo = p.locator(".it", { has: p.getByRole("heading", { name: produto, exact: true }) }).locator(".custo>input");
    if (await campo.count()) await campo.fill(String(valor).replace(".", ","));
  }
  await p.reload(); // os custos continuam depois de recarregar
  await p.goto("about:blank"); await p.goto("file://" + pagina);
  const tela = await p.$$eval(".e", es => es.map(e => ({ ...e.dataset })));
  if (tela.length !== editais.length) erros.push(`${tela.length} editais na tela, ${editais.length} no Python`);
  for (const e of editais) { const t = tela.find(x => x.id === e.id); if (!t || t.decisao !== e.decisao || limpo(t.motivo) !== limpo(e.motivo)) erros.push(`${e.id}: ${e.decisao}, ${e.motivo}; na tela ${t?.decisao}, ${t?.motivo}`); }
  // "Vale se você paga até": nesse custo o item cabe; um pouco acima, não
  await p.evaluate(() => localStorage.clear()); await p.reload();
  await custosDe(p);
  for (const it of await p.locator(".it").all()) {
    if (!await it.locator(".ate b").count()) continue;
    const t = await it.locator(".ate b").innerText(), v = +t.replace(/[^\d,]/g, "").replace(",", "."), q = it.locator(".custo>input"), cabe = async c => { await q.fill(String(+c.toFixed(6)).replace(".", ",")); return await it.locator(".ed .cabe").count() > 0; };
    if (!await cabe(v) || await cabe(v + (v < .1 ? .00015 : .015))) erros.push(`limite de custo errado: ${await it.locator("h3").innerText()}, ${t}`);
  }
  await p.evaluate(() => localStorage.clear()); await p.reload(); await volta(p);
  // Uso comum: um campo de custo por produto, apagar volta ao custo que vale, abas e Próximo funcionam em todos
  await p.evaluate(() => localStorage.clear()); await p.reload();
  const inicio = await nome(p), n = await cartoes(p);
  for (let i = 0; i < n; i++) {
    await abreEdital(p, i);
    for (const a of ["exig", "docs", "resumo", "preco"]) { await p.locator("#aba-" + a).click(); if (await p.locator("[role=tabpanel]:visible").count() !== 1 || !(await p.locator("#parte-" + a).innerText()).trim()) erros.push(`aba ${a} vazia ou misturada`); }
    const ids = await p.$$eval(".custo>input", x => x.map(q => q.id));
    if (new Set(ids).size !== ids.length) erros.push("campo de custo repetido no edital");
    for (const q of await p.locator(".custo>input").all()) {
      const antes = await q.inputValue();
      await q.fill(""); await q.blur();
      if (await q.inputValue() !== antes) erros.push("campo vazio com custo valendo");
    }
    const prox = p.locator("header button", { hasText: "Próximo" });
    if (await prox.count() !== (i < n - 1 ? 1 : 0)) erros.push(`botão Próximo errado no edital ${i + 1}`);
    if (await prox.count()) { const de = p.url(); await prox.click(); if (p.url() === de) erros.push("Próximo não mudou de edital"); }
    await volta(p);
  }
  if (await nome(p) !== inicio) erros.push("a lista mudou sem mexer em custo");
  await p.getByRole("button", { name: "Ajuda" }).click(); if (!/margem mínima/.test(await p.locator("dialog").innerText())) erros.push("a ajuda não abriu"); await p.keyboard.press("Escape");
  await marcas(b, erros);
  if (analise) {
    await p.goto("file://" + analise);
    const t = await p.locator("body").innerText();
    if (!/O que fazer/.test(t) || !/Documentos na data/.test(t)) erros.push("a análise não abriu inteira");
    if (/custo|margem|sugestão|menor lance|você paga|já vendeu/i.test(t)) erros.push("a análise mostra custo, margem ou sugestão");
    if (await p.locator("button, input, textarea").count()) erros.push("a análise tem botões");
  }
  await b.close();
  console.log(erros.length ? erros.join("\n") : `ok: ${editais.length} editais`);
  process.exit(erros.length ? 1 : 0);
})();
