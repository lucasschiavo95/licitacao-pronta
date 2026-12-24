// Compara a sugestão que a tela calcula com os custos digitados com a do Python. Também abre a análise que vai para terceiros.
// Uso: node tests/painel.js painel.html gabarito.json analise.html
const { chromium } = require("playwright");
const [, , pagina, gabarito, analise] = process.argv;
const { custos, editais } = JSON.parse(require("fs").readFileSync(gabarito, "utf8"));
const limpo = s => s.replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim();
(async () => {
  const b = await chromium.launch(), p = await b.newPage(), erros = [];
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
