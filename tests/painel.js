// Compara a sugestão que a tela calcula com os custos digitados com a do Python. Também abre a análise que vai para terceiros.
// Uso: node tests/painel.js painel.html gabarito.json analise.html
const { chromium } = require("playwright");
const [, , pagina, gabarito, analise] = process.argv;
const { custos, editais } = JSON.parse(require("fs").readFileSync(gabarito, "utf8"));
const limpo = s => s.replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim();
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
