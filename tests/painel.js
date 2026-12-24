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
async function marcas(b, erros) {
  const quer = (ok, t) => { if (!ok) erros.push("marcas: " + t); }, cartoes = p => p.locator("button.e").count(), volta = async p => { await p.locator(".topo button").click(); await p.locator("h1").filter({ hasNotText: "Seus custos" }).waitFor(); await p.waitForFunction(() => !document.querySelector(".topo")); };
  // Sem conta: vale no aparelho
  const s = await aparelho(b, erros), n = await cartoes(s);
  const nome = await s.locator("button.e h3").nth(1).textContent();
  await s.locator("button.e").nth(1).click(); await s.getByRole("button", { name: "Vou disputar" }).click(); await volta(s);
  quer(await s.locator("button.e h3").first().textContent() === nome && await s.locator("button.e .marca").count() === 1, "o marcado não foi para o começo");
  await s.locator("button.e").nth(1).click(); await s.getByRole("button", { name: "Não interessa" }).click();
  await s.getByRole("button", { name: "Ver o próximo edital" }).click(); await volta(s);
  quer(await cartoes(s) === n - 1, "o recusado continua na lista");
  await s.reload();
  quer(await cartoes(s) === n - 1, "a marca se perdeu ao recarregar");
  await s.getByRole("button", { name: "Não interessa (1)" }).click();
  quer(await cartoes(s) === 1, "o filtro Não interessa não mostra o recusado");
  await s.locator("button.e").click(); await s.getByRole("button", { name: "Não interessa" }).click(); await volta(s);
  quer(await cartoes(s) === n && !await s.getByRole("button", { name: /Não interessa/ }).count(), "desmarcar não trouxe de volta");
  // Dado estragado no navegador é ignorado
  await s.evaluate(() => { const d = JSON.parse(document.getElementById("d").textContent), t = {}; for (const e of d.editais) for (const i of e.itens) t[i.produto] = "abc"; localStorage.setItem("radar-custos-" + d.cliente, JSON.stringify(t)); });
  await s.reload(); await s.locator(".acoes button").first().click();
  quer(!/abc|NaN/.test(await s.locator("main").innerText()) && !(await s.$$eval(".custo input", x => x.map(q => q.value))).includes("abc"), "custo estragado entrou na conta");
  // Com conta: um aparelho vê o que o outro fez
  const conta = { docs: {} }, x = await aparelho(b, erros, conta), y = await aparelho(b, erros, conta);
  await x.locator("button.e").first().click(); await x.getByRole("button", { name: "Não interessa" }).click();
  await y.waitForFunction(n => document.querySelectorAll("button.e").length === n - 1, n);
  await y.locator(".acoes button").first().click(); await y.locator(".custo input").first().fill("3,21"); await y.locator(".custo input").first().blur();
  await x.waitForFunction(() => Object.values(JSON.parse(localStorage.getItem("radar-custos-" + JSON.parse(document.getElementById("d").textContent).cliente) || "{}")).includes(3.21));
  quer(/na sua conta/.test(await y.locator(".onde").textContent()), "não diz que ficou na conta");
  // Conta fora do ar: fica pendente e segue na próxima abertura, sem ser apagado pelo que está na conta
  await volta(x); conta.fora = true;
  await x.locator("button.e").first().click(); await x.getByRole("button", { name: "Vou disputar" }).click(); await x.waitForTimeout(900);
  conta.fora = false; await x.reload();
  await y.waitForFunction(() => Object.values(JSON.parse(localStorage.getItem("radar-marcas-" + JSON.parse(document.getElementById("d").textContent).cliente) || "{}")).includes("sim"));
}
(async () => {
  const b = await chromium.launch(), p = await b.newPage(), erros = [];
  p.setDefaultTimeout(8000);
  p.on("pageerror", e => erros.push(e.message));
  await p.goto("file://" + pagina);
  await p.locator(".acoes button").first().click();
  for (const [produto, valor] of Object.entries(custos)) {
    const campo = p.locator(".it", { has: p.getByRole("heading", { name: produto, exact: true }) }).locator("input");
    if (await campo.count()) await campo.fill(String(valor).replace(".", ","));
  }
  await p.reload(); // os custos continuam depois de recarregar
  await p.goBack().catch(() => {});
  await p.goto("about:blank"); await p.goto("file://" + pagina);
  const tela = await p.$$eval("button.e", es => es.map(e => [e.querySelector(".tag").textContent, e.querySelector("h3").textContent, e.querySelectorAll("p")[1].textContent]));
  const conta = (l, d) => l.filter(x => x === d).length, ds = ["Disputar", "Avaliar", "Descartar"];
  const a = ds.map(d => conta(tela.map(x => x[0]), d)), c = ds.map(d => conta(editais.map(x => x.decisao), d));
  if (String(a) !== String(c)) erros.push(`decisões ${a} na tela, ${c} no Python`);
  for (const e of editais) if (!tela.some(x => x[0] === e.decisao && limpo(x[2]).startsWith(limpo(e.motivo)))) erros.push(`${e.id}: ${e.decisao}, ${e.motivo}`);
  // Uso comum: cada produto tem um campo de custo só, apagar volta ao custo que vale, e os botões dizem para onde vão
  await p.evaluate(() => localStorage.clear()); await p.reload();
  const titulo = () => p.locator("h1").textContent(), inicio = await titulo(), n = await p.locator("button.e").count();
  for (let i = 0; i < n; i++) {
    await p.locator("button.e").nth(i).click();
    const ids = await p.$$eval(".custo input", x => x.map(q => q.id));
    if (new Set(ids).size !== ids.length) erros.push("campo de custo repetido no edital");
    for (const q of await p.locator(".custo input").all()) {
      const antes = await q.inputValue();
      await q.fill(""); await q.blur();
      if (await q.inputValue() !== antes) erros.push("campo vazio com custo valendo");
    }
    const prox = p.locator(".fimpag button", { hasText: "Próximo" });
    if (await prox.count() !== (i < n - 1 ? 1 : 0)) erros.push(`botão Próximo errado no edital ${i + 1}`);
    if (await prox.count()) { const de = await p.url(); await prox.click(); if (p.url() === de) erros.push("Próximo não mudou de edital"); }
    await p.locator(".topo button").click(); await p.waitForFunction(() => document.querySelector("button.e"));
  }
  if (await titulo() !== inicio) erros.push("a lista mudou sem mexer em custo");
  await marcas(b, erros);
  if (analise) {
    await p.goto("file://" + analise);
    const t = await p.locator("body").innerText();
    if (!/O que fazer agora/.test(t) || !/Documentos na data/.test(t)) erros.push("a análise não abriu inteira");
    if (/custo|margem|sugestão/i.test(t)) erros.push("a análise mostra custo, margem ou sugestão");
  }
  await b.close();
  console.log(erros.length ? erros.join("\n") : `ok: ${editais.length} editais`);
  process.exit(erros.length ? 1 : 0);
})();
