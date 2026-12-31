# Licitação pronta

Encontra licitações abertas no PNCP que combinam com o que uma empresa vende, compara os preços, lê o edital e confere os documentos. Usa só dados públicos, sem senha.

![Painel com os editais abertos, a sugestão, o motivo e o prazo de cada um](docs/painel.png)

## Comece aqui

Precisa de Python 3.10 ou mais novo. Baixe o projeto e, na pasta dele, instale:

```bash
pip install -r requirements.txt
```

Gere o primeiro painel com a empresa de exemplo. Leva alguns minutos:

```bash
python -m radar atualizar
```

Abra no navegador o arquivo que aparece no fim, `saida/exemplo/painel.html`. A qualquer momento, este comando mostra a situação e o próximo passo:

```bash
python -m radar
```

O LibreOffice é opcional. Com ele instalado, a ferramenta também lê editais em Word antigo (`.doc`).

## O painel

- **Lista:** um cartão por edital, separados por semana, com a data da sessão, o valor e uma etiqueta: **Cabe no seu preço**, **Parece caber**, **Falta o custo**, **Sem preço teto**, **Conferir**, **Não vale a pena** ou **Sem tempo**. Prazo de perguntas que acaba hoje ou amanhã aparece por extenso. No computador, o edital abre ao lado da lista. Se faltar algum custo, o painel começa por ele. No terminal e no aviso do GitHub, a mesma sugestão aparece como Disputar, Avaliar ou Descartar.
- **Edital:** quatro abas. **Passos** diz o que fazer, em ordem, com o botão de cada passo e o prazo. Marque o que já fez (**Já li**, **Já cadastrei**); custos e documentos se marcam sozinhos. A aba também guarda suas anotações. **Preço** compara o teto, o mercado, o seu custo e o menor lance que ainda deixa a margem mínima, antes de impostos e frete. Avisa quando o teto parece ser o preço da caixa e, se o edital disser, abaixo de que valor o órgão pode pedir prova de que o preço é possível. **Exigências** traz o que o edital pede, com trecho e página. **Documentos** mostra o que está pronto para aquela sessão. Dali também dá para pôr a sessão na agenda do Google e copiar um resumo, que não leva custo nem margem.
- **Custos:** cada produto mostra até quanto vale a pena pagar por ele, pelo teto e pelo preço do mercado. Digite quanto a empresa paga por unidade, ou o preço da caixa e quantas unidades vêm nela. O painel salva sozinho e a sugestão muda na hora. Sem o custo, o painel usa as vendas anteriores da empresa para apontar os editais que **parecem caber**.
- **Documentos:** marque uma vez o que a empresa já tem e até quando vale. O painel avisa, em cada edital, o que vence antes da sessão.

Em cada edital, marque **Vou disputar** ou **Não interessa**. O primeiro vai para o começo da lista, com o próximo passo à vista; o segundo sai dela e fica em um filtro próprio, de onde pode voltar. Depois da sessão, o edital marcado continua no painel por 60 dias: diga se ganhou e ele mostra o que vem em seguida. Tudo o que você digita ou marca fica no navegador daquele aparelho. A rotina diária e o aviso do GitHub não veem esses dados: para eles, ponha custos e documentos na ficha.

Os dias que faltam são recalculados quando o painel é aberto. Os editais, só quando ele é atualizado.

## Cadastrar um cliente

Crie a ficha em Excel e mande para a empresa preencher as células amarelas:

```bash
python -m radar ficha saida/ficha.xlsx
```

Com a ficha de volta, cadastre. Se algo estiver errado, a ferramenta lista tudo de uma vez, com aba e linha:

```bash
python -m radar cadastrar saida/ficha.xlsx
```

O resultado mostra quantos itens abertos cada produto encontra, com um exemplo. Quando acha pouco, mostra o que ficou de fora: se for produto da empresa, copie as palavras dele para "Como aparece nos editais". Também avisa se um custo parece ser o da caixa, e não o de uma unidade.

Para mudar custos, produtos ou validades de quem já está cadastrado, gere a ficha preenchida, altere e cadastre de novo. A versão anterior fica em um arquivo `.bak`:

```bash
python -m radar ficha --cliente acme
```

```bash
python -m radar cadastrar saida/ficha-acme.xlsx --atualizar
```

### Ajustar à mão

A ficha gera um arquivo em `clientes/`. Para mexer direto nele, ou criar um sem a ficha, copie `clientes/exemplo.json` para `clientes/nome-do-cliente.json`, apague a linha `"ficticio": true` e troque os dados.

| Campo | O que é |
|---|---|
| `porte` | `ME/EPP` ou `Demais`. Itens reservados a pequenas empresas saem da lista quando é `Demais`. |
| `ufs` | Estados onde a empresa entrega, como `["RJ", "ES"]`. |
| `margem_minima` | Quanto precisa sobrar entre o custo e o teto para pagar imposto, frete e lucro. `0.25` é 25%. |
| `termos_objeto` | Palavras que filtram o histórico de preços. Sem elas, o histórico busca tudo e demora muito mais. |
| `produtos` → `termos` | Todas as palavras de um termo precisam aparecer no item, e a primeira logo no começo. `10 ml` também acha "capacidade: 10", e `nº 16` também acha "nr 16" e "calibre: 16". |
| `produtos` → `excluir` | Palavras inteiras que descartam o item. Termine com `*` para aceitar qualquer final. |
| `produtos` → `medidas` | Só aceita itens com medida até 10% diferente. |
| `produtos` → `custo` | Custo de **uma unidade** (uma luva, não a caixa). Use `null` se não souber. |
| `empresa` | Razão social, CNPJ, contatos e quem assina. Só vão para a proposta. |
| `documentos` | Tipo e validade (`AAAA-MM-DD`). Sem `validade`, conta como em dia. |

## Usar

Com um só cliente cadastrado, não precisa dizer o nome dele. Com mais de um, escreva o nome depois do comando: `python -m radar atualizar acme`.

Na primeira vez, traga os preços já homologados. Leva alguns minutos:

```bash
python -m radar historico
```

Todo dia, busque os editais e gere o painel:

```bash
python -m radar atualizar
```

Para gerar a análise e a planilha de lance de um edital, use o número que aparece no painel ou o link da página dele no PNCP:

```bash
python -m radar analise https://pncp.gov.br/app/editais/28606630000123/2026/135
```

Achou no edital algo que a empresa precisa saber antes? Acrescente `--nota "A luva precisa ter 25 cm"`, quantas vezes quiser. As notas saem em destaque no começo da análise. Para mandar a alguém, abra a análise e salve em PDF pelo navegador.

Na `lance.xlsx`, preencha as células amarelas: impostos, frete, custo, lance, marca e registro na Anvisa. Rodar a análise de novo não apaga o que foi preenchido; a versão nova sai como `lance-novo.xlsx`. Depois, gere a minuta da proposta em Word:

```bash
python -m radar proposta 28606630000123-1-000135/2026
```

Só entram os itens com lance. Lance acima do teto interrompe a geração; abaixo do mínimo da empresa ou de 50% do teto, gera um aviso. O que falta preencher ou conferir fica em amarelo no Word. **Se o edital trouxer um modelo de proposta, use o modelo dele.**

Se a internet ou o PNCP falhar, rode de novo: só o que faltou é buscado. `--limite 60` interrompe depois de 60 segundos e guarda o que já veio.

### Quando ainda não há custo nem documentos

- Em cada produto, `vendeu_por` guarda a última venda pública da empresa, por unidade: `{"preco": 1.10, "data": "2026-10-14", "municipio": "Resende"}`. Sem o custo, a ferramenta compara o teto com esse preço e sugere sempre "Avaliar".
- Sem o campo `documentos`, eles aparecem como "não informado", e não como falta.
- `aviso` é um texto livre que aparece no topo do painel e da análise.

## Rodar todo dia

A rotina em `.github/workflows/radar.yml` roda no GitHub todos os dias por volta das 6h13 e das 11h43 (Brasília). A segunda vez cobre as quedas do PNCP. Ela:

1. atualiza todos os clientes da pasta `clientes/`; o de exemplo só entra se for o único;
2. abre uma *issue* com os editais novos, os que mudaram e os prazos que estão acabando. Sem novidade, não abre nada;
3. guarda o painel, as análises e as planilhas por 14 dias, em **Actions**, na execução do dia, no arquivo `radar`.

**Antes do primeiro cliente real, torne o repositório privado** e apague as linhas de `clientes/` do `.gitignore`. Em repositório público, avisos e arquivos ficam visíveis para todos: a rotina roda só com o cliente de exemplo e para se achar um cliente real.

Para rodar na hora, abra **Actions**, escolha **Radar diário** e clique em **Run workflow**. No computador, use `python -m radar diaria`; o resumo fica em `saida/resumo.md`.

O GitHub pode atrasar a execução em algumas horas. Se ela falhar, ele avisa por e-mail.

## Como a sugestão é feita

- **Disputar:** ao menos um item tem teto que cobre o custo mais a margem mínima, e faltam 3 dias úteis ou mais.
- **Avaliar:** falta o custo, o orçamento é sigiloso, a embalagem não está clara, o teto passa de 5 vezes o custo, outros venceram abaixo do custo da empresa ou há pouco prazo.
- **Descartar:** nenhum item cobre a margem mínima ou não há dia útil livre antes da sessão.

O painel também avisa quando o mesmo órgão já tentou comprar o produto e ninguém venceu, e quanto o teto mudou.

## O que ela não faz

- Não entende o edital: localiza cláusulas por palavras e mostra o trecho. "Não localizado" não quer dizer "não exige". **Uma pessoa precisa ler o edital antes de recomendar a disputa.** Em dezembro de 2026, numa conferência com 8 editais que ela nunca tinha lido, acertou cerca de 95% das 72 leituras; amostra e garantia são as que mais confundem.
- Não lê PDF digitalizado como imagem; avisa quais são.
- Usa a descrição do PNCP, que às vezes diverge do termo de referência. Confira medida e gramatura.
- Conta feriados nacionais, não os municipais nem recessos.
- Escreve a minuta da proposta, mas não assina, não envia nem dá lance.

## Privacidade

A pasta `clientes/` guarda custos. Só o cliente de exemplo vai para o repositório, até você torná-lo privado e liberar os outros no `.gitignore`. O painel também mostra a margem de cada item, então é para uso interno. A `analise.html` sai sem custo nem margem e pode ser repassada; a `lance.xlsx` contém o custo.

## Testes

```bash
pip install pytest
python -m pytest -q
```

Um dos testes abre o painel em um navegador e confere se a sugestão calculada na tela é igual à do programa. Ele precisa de Node com Playwright; sem isso, é pulado.
