// Compara a sugestão que a tela calcula com os custos digitados com a do Python. Também abre a análise que vai para terceiros.
// Uso: node tests/painel.js painel.html gabarito.json analise.html
const { chromium } = require("playwright");
const [, , pagina, gabarito, analise] = process.argv;
const { custos, editais } = JSON.parse(require("fs").readFileSync(gabarito, "utf8"));
const limpo = s => s.replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim();
// Conta de mentira, no formato do banco do claude.ai, dividida entre dois aparelhos (contextos com localStorage separado)
async function aparelho(b, erros, conta) {
  const c = await b.newContext({ viewport: { width: 900, height: 800 } }), p = await c.newPage();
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
  quer(s.url() !== de, "recusar não levou ao próximo"); quer(n < 3 || /saiu da lista\. Este é o próximo/.test(await s.locator(".toast").innerText()), "recusar não avisa que mudou de edital");
  if (n > 2) { await s.getByRole("button", { name: "Desfazer" }).click(); quer(s.url() === de, "Desfazer não voltou ao edital recusado"); await marca(s, "Não interessa"); }
  if (await s.locator("header .volta").count()) await volta(s);
  quer(await cartoes(s) === n - 1, "o recusado continua na lista");
  await s.reload();
  quer(await cartoes(s) === n - 1, "a marca se perdeu ao recarregar");
  await s.locator(".fil").getByRole("button", { name: "Não interessa 1" }).click();
  quer(await cartoes(s) === 1, "o filtro Não interessa não mostra o recusado");
  await s.getByRole("button", { name: "Voltar para a lista" }).click();
  quer(await cartoes(s) === n && !await s.locator(".fil").getByRole("button", { name: /Não interessa/ }).count(), "desmarcar não trouxe de volta");
  await abreEdital(s, n - 1); await marca(s, "Não interessa"); await s.locator(".toast", { hasText: "Saiu da lista" }).waitFor();
  quer(await cartoes(s) === n - 1, "recusar o último não voltou para a lista");
  await s.getByRole("button", { name: "Desfazer" }).click();
  quer(await cartoes(s) === n, "Desfazer não trouxe de volta");
  // Documentos: marcar vale depois de recarregar
  await abreEdital(s, 0); await s.locator("#aba-docs").click();
  const caixa = s.locator("#" + await s.locator(".docs input[type=checkbox]:not(:checked)").first().getAttribute("id")), txt = () => s.locator("#aba-docs").innerText(), antes = await txt();
  await caixa.check(); quer(await txt() !== antes, "a contagem de documentos não mudou");
  await s.reload(); await s.locator("#aba-docs").click(); quer(await caixa.isChecked(), "o documento marcado se perdeu"); await volta(s);
  // Passos: marcar como feito vale depois de recarregar, aparece na lista de quem vai disputar, e só um botão chama atenção
  await abreEdital(s, 0); const cheios = () => s.locator("main .bt.cheio:visible").count(); quer(await cheios() <= 1, "mais de um botão em destaque no edital");
  await s.getByRole("button", { name: /^Já li/ }).click(); quer(await s.locator(".linha .feito", { hasText: "Leia o edital" }).count() === 1, "o passo não ficou como feito");
  await s.reload(); quer(await s.locator(".linha .feito", { hasText: "Leia o edital" }).count() === 1, "o passo feito se perdeu ao recarregar");
  if (await s.locator(".pe [data-v=sim]").getAttribute("aria-pressed") !== "true") await marca(s, "Vou disputar"); quer(await cheios() <= 1, "mais de um botão em destaque depois de escolher"); await volta(s);
  const agora = await s.locator(".e.sim .det").innerText(); quer(/^Agora: /.test(agora) && !/leia o edital/.test(agora), "a lista não diz o próximo passo");
  await abreEdital(s, 0); await marca(s, "Vou disputar"); await s.getByRole("button", { name: /^Desfazer: Leia/ }).click(); quer(await s.getByRole("button", { name: /^Já li/ }).count() === 1, "não desfez o passo"); await volta(s);
  // Documento da empresa: informado uma vez, vale em todos; o que vence antes da sessão é avisado
  await s.getByRole("button", { name: /^Documentos/ }).click();
  const fed = s.locator("li", { has: s.locator("#doc-cnd_federal") }), sessoes = await s.evaluate(() => JSON.parse(document.getElementById("d").textContent).editais.map(e => e.sessao.slice(0, 10)).filter(d => d >= new Date().toISOString().slice(0, 10)).sort()); // sem os que já passaram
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
  quer(await it.locator(".rs input").inputValue() === "0,075", "a conta da caixa está errada"); await volta(s);
  await s.setViewportSize({ width: 390, height: 600 }); await abreEdital(s, 0); await s.locator("#nota").fill("ligar para o fornecedor");
  await s.evaluate(() => scrollTo(0, 9999)); await s.locator("#aba-preco").click();
  quer(await s.evaluate(() => document.querySelector("#parte-preco").getBoundingClientRect().top >= 0), "a aba não abriu no começo");
  await s.reload(); quer(await s.locator("#nota").inputValue() === "ligar para o fornecedor", "a anotação se perdeu"); await volta(s);
  quer(await s.locator(".nota").count() === 1, "a anotação não aparece na lista"); await s.setViewportSize({ width: 900, height: 800 });
  // Dado estragado no navegador é ignorado
  await s.evaluate(() => { const d = JSON.parse(document.getElementById("d").textContent), t = {}; for (const e of d.editais) for (const i of e.itens) t[i.produto] = "abc"; localStorage.setItem("radar-custos-" + d.cliente, JSON.stringify(t)); });
  await s.reload(); await custosDe(s);
  quer(!/abc|NaN/.test(await s.locator("main").innerText()) && !(await s.$$eval(".rs input", x => x.map(q => q.value))).includes("abc"), "custo estragado entrou na conta");
  // Com conta: um aparelho vê o que o outro fez
  const conta = { docs: {} }, x = await aparelho(b, erros, conta), y = await aparelho(b, erros, conta);
  await abreEdital(x, 0); await marca(x, "Não interessa"); await volta(x);
  await y.waitForFunction(n => document.querySelectorAll(".e").length === n - 1, n);
  await custosDe(y); await y.locator(".rs input").first().fill("3,21"); await y.locator(".rs input").first().blur();
  await guardado(x, "custos", 3.21);
  quer(/na sua conta/.test(await y.locator(".onde").textContent()), "não diz que ficou na conta");
  // Conta fora do ar: fica pendente e segue na próxima abertura, sem ser apagado pelo que está na conta
  conta.fora = true; await abreEdital(x, 0); await marca(x, "Vou disputar"); await x.waitForTimeout(900);
  conta.fora = false; await x.reload(); await guardado(y, "marcas", "sim");
}
(async () => {
  const b = await chromium.launch(), p = await b.newPage({ viewport: { width: 900, height: 800 } }), erros = [];
  p.setDefaultTimeout(8000);
  p.on("pageerror", e => erros.push(e.message));
  await p.goto("file://" + pagina);
  await custosDe(p);
  for (const [produto, valor] of Object.entries(custos)) {
    const campo = p.locator(".it", { has: p.getByRole("heading", { name: produto, exact: true }) }).locator(".rs input");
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
    const t = await it.locator(".ate b").innerText(), v = +t.replace(/[^\d,]/g, "").replace(",", "."), q = it.locator(".rs input"), cabe = async c => { await q.fill(String(+c.toFixed(6)).replace(".", ",")); return await it.locator(".ed .cabe").count() > 0; };
    if (!await cabe(v) || await cabe(v + (v < .1 ? .00015 : .015))) erros.push(`limite de custo errado: ${await it.locator("h2").innerText()}, ${t}`);
  }
  await p.evaluate(() => localStorage.clear()); await p.reload(); await volta(p);
  // Uso comum: um campo de custo por produto, apagar volta ao custo que vale, abas e Próximo funcionam em todos
  await p.evaluate(() => localStorage.clear()); await p.reload();
  const inicio = await nome(p), n = await cartoes(p);
  for (let i = 0; i < n; i++) {
    await abreEdital(p, i);
    for (const a of ["exig", "docs", "resumo", "preco"]) { await p.locator("#aba-" + a).click(); if (await p.locator("[role=tabpanel]:visible").count() !== 1 || !(await p.locator("#parte-" + a).innerText()).trim()) erros.push(`aba ${a} vazia ou misturada`); }
    const ids = await p.$$eval(".rs input", x => x.map(q => q.id));
    if (new Set(ids).size !== ids.length) erros.push("campo de custo repetido no edital");
    for (const q of await p.locator(".rs input").all()) {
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
  // Computador: lista e edital lado a lado
  const g = await aparelho(b, erros); await g.setViewportSize({ width: 1366, height: 768 }); await g.waitForSelector("body.dupla");
  const t = () => g.locator("main h1").innerText(), total = await g.locator("#l .e").count(), ok = (c, m) => { if (!c) erros.push("computador: " + m); };
  for (let i = 0; i < total; i++) { await g.locator("#l .abre").nth(i).click(); ok(await g.locator("#l .e").nth(i).getAttribute("class").then(c => /sel/.test(c)) && await t() === await g.locator("#l .e h3").nth(i).innerText(), "o edital aberto não é o escolhido"); }
  await g.locator("#l .abre").first().click(); const era = await t(); await g.locator(".pe").getByRole("button", { name: "Não interessa" }).click();
  ok(await g.locator("#l .e").count() === total - 1, "recusar não tirou da lista ao lado"); await g.getByRole("button", { name: "Desfazer" }).click(); ok(await g.locator("#l .e").count() === total, "Desfazer não trouxe de volta");
  ok(await g.locator("#l .fil").evaluateAll(x => x.every(f => f.scrollWidth <= f.clientWidth + 1)), "os filtros ficaram cortados");
  const passo = await g.locator("main .linha li > b").allInnerTexts(); ok(new Set(passo).size === passo.length && passo.some(x => /^Cadastre a proposta/.test(x)), "os passos não dizem o que fazer"); ok((await g.locator("main .oq").innerText()).length > 2, "o edital aberto não diz o produto");
  await g.locator("nav button").nth(1).click(); const q1 = g.locator(".rs input").first();
  if (await q1.count()) { ok(!/Salvo/.test(await g.locator(".salvo").innerText()), "disse salvo antes de digitar"); await q1.fill("7"); await q1.blur(); ok(await q1.inputValue() === "7,00" && /Salvo/.test(await g.locator(".salvo").innerText()), "o custo digitado não mostrou que foi salvo"); }
  await g.locator("nav button").nth(2).click(); const tira = await g.locator(".docs .tira:visible").evaluateAll(x => x.map(a => [a.textContent, a.href]));
  ok(tira.length > 0 && tira.every(([t, u]) => /^(Tirar|Ver|Pedir) /.test(t) && /^https:\/\/[^/]+\.(gov|jus)\.br\//.test(u)), "onde tirar os documentos: " + JSON.stringify(tira)); ok(await g.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "documentos rolam de lado"); await g.goBack();
  await g.goBack(); ok(await g.locator("main h1").count() === 1, "voltar deixou a tela vazia");
  await g.setViewportSize({ width: 800, height: 768 }); await g.waitForFunction(() => !document.body.classList.contains("dupla")); ok(await g.locator("#l .e").count() === 0, "a lista ficou duplicada na tela estreita");
  // Dois dias depois da sessão: só fica o que foi marcado, e a pessoa diz se ganhou
  const f = await aparelho(b, erros), prim = await f.locator(".e:has(.dia)").first().getAttribute("data-id"), sess = editais.find(e => e.id === prim)?.sessao || await f.evaluate(id => JSON.parse(document.getElementById("d").textContent).editais.find(e => e.id === id).sessao, prim);
  await abreEdital(f, 0); await f.locator(".pe").getByRole("button", { name: "Vou disputar" }).click(); await f.clock.install({ time: new Date(new Date(sess + "-03:00").getTime() + 48 * 36e5) }); await f.reload();
  const dep = async m => { if (!await f.locator(`.e[data-id="${prim}"]`).count()) await volta(f); const c = await f.locator(".e").first(); if (await c.getAttribute("data-id") !== prim || !m.test(await c.innerText())) erros.push("depois da sessão: " + m); };
  await dep(/Já aconteceu/); const resto = await f.evaluate(id => { const t = new Date(Date.now() - 3 * 36e5).toISOString().slice(0, 10), ds = JSON.parse(document.getElementById("d").textContent).editais; return [...document.querySelectorAll(".e")].filter(c => c.dataset.id !== id && ds.find(e => e.id === c.dataset.id).sessao.slice(0, 10) < t).length; }, prim); if (resto) erros.push("depois da sessão: sobrou edital que ninguém disputou");
  await abreEdital(f, 0); await f.getByRole("button", { name: "Ganhei", exact: true }).click(); if (!/Envie proposta e documentos/.test(await f.locator(".linha .prox").innerText())) erros.push("ganhou e não diz o próximo passo"); await dep(/Você ganhou/);
  await abreEdital(f, 0); await f.getByRole("button", { name: /^Desfazer: Você/ }).click(); await f.getByRole("button", { name: "Não ganhei" }).click(); if (!/Não ganhou/.test(await f.locator(".cabe_ .tag").innerText())) erros.push("a etiqueta não mudou para Não ganhou");
  if (analise) {
    await p.goto("file://" + analise);
    const t = await p.locator("body").innerText();
    if (!/O que fazer/.test(t) || !/Documentos na data/.test(t)) erros.push("a análise não abriu inteira");
    if (/custo|margem|sugestão|menor lance|você paga|já vendeu|vale até|vale a pena/i.test(t)) erros.push("a análise mostra custo, margem ou sugestão");
    if (await p.locator("button, input, textarea").count()) erros.push("a análise tem botões");
  }
  await b.close();
  console.log(erros.length ? erros.join("\n") : `ok: ${editais.length} editais`);
  process.exit(erros.length ? 1 : 0);
})();
