# OficinaTrack

Aplicação web local para organizar uma oficina de bicicletas. Regista clientes, bicicletas, reparações e tarefas numa base SQLite persistente; acompanha prazos e estados; e permite exportar listas ou guardar e restaurar cópias de segurança. A interface e as mensagens estão em português de Portugal.

## Requisitos

- Python 3.10 ou superior.
- Não são necessárias dependências Python externas: o servidor, a base de dados e os testes usam a biblioteca padrão.
- Um navegador moderno.

## Executar

Na pasta do projeto, arranque o servidor:

**Windows**

```powershell
py -3 app.py
```

**Linux ou macOS**

```sh
python3 app.py
```

Abra <http://127.0.0.1:8787>. Mantenha o terminal aberto enquanto utiliza a aplicação; `Ctrl+C` encerra o servidor. Por omissão, a base de dados é criada em `dados/oficinatrack.sqlite3`, relativamente à pasta do projeto. Os dados permanecem guardados entre execuções e os exemplos são inseridos apenas na primeira inicialização.

Opções úteis:

```sh
python app.py --db dados/ensaio.sqlite3   # usar uma base de demonstração separada
python app.py --port 8790                 # escolher outra porta
python app.py --host 127.0.0.1            # manter o serviço acessível apenas neste computador
```

O servidor HTTP incluído destina-se a demonstração local, não a publicação na Internet ou utilização em produção. Não inclui autenticação nem perfis de acesso.

## Percurso rápido de demonstração

1. No painel, consulte atrasos, reparações à espera de peças, bicicletas prontas para levantamento, tarefas pendentes e valor previsto em curso.
2. Em **Clientes**, crie `DEMO-01` / Rita Exemplo. Em **Bicicletas**, associe-lhe `BIC-DEMO`, Marca Escola, Urbana.
3. Crie uma reparação para essa bicicleta, com uma descrição, responsável, prioridade e prazo.
4. Adicione a tarefa **Substituir pastilhas** (quantidade 2, preço unitário 9,00 €) e **Afinar transmissão** (quantidade 1, preço unitário 12,00 €). O valor previsto é 30,00 €.
5. Passe a reparação para **Em reparação**. A tentativa de a marcar como **Pronta** será recusada enquanto houver tarefas por concluir. Conclua ambas, marque-a pronta e, após o levantamento, registe **Entregue**.
6. Experimente combinar texto e filtros, exportar um CSV e descarregar uma cópia SQLite na área **Ajuda e cópias**.

As seis contas de cliente, oito bicicletas, sete reparações e doze tarefas iniciais são dados fictícios. A síntese de referência contém cinco reparações abertas, duas atrasadas, uma à espera de peças, uma pronta para levantamento, cinco tarefas pendentes, 200,00 € em curso e uma taxa de atraso de 40%. Os prazos relativos são calculados quando a base é criada e mudam com o calendário.

## Regras principais

- Uma reparação nova começa em **Recebida**. Os caminhos permitidos são `Recebida → Em reparação / Aguarda peças / Cancelada`, `Em reparação → Aguarda peças / Pronta / Cancelada`, `Aguarda peças → Em reparação / Cancelada` e `Pronta → Em reparação / Entregue`. **Entregue** e **Cancelada** são estados finais.
- Uma bicicleta só pode ter uma reparação aberta; **Pronta** continua aberta até à entrega.
- Para chegar a **Pronta**, a reparação tem de ter pelo menos uma tarefa e todas têm de estar concluídas.
- A entrada não pode ser futura; o prazo não pode anteceder a entrada; o fecho é automático e coerente com a entrada e a conclusão das tarefas.
- A identidade da bicicleta e a data de entrada da reparação são imutáveis. Uma bicicleta com histórico não muda de proprietário. Registos com histórico ou relações não podem ser eliminados.
- As quantidades são inteiras (1–99) e os preços unitários são guardados em cêntimos inteiros (0–1 000 000); os totais são calculados a partir das tarefas.
- O resumo conta como atrasadas apenas as reparações abertas em **Recebida**, **Em reparação** ou **Aguarda peças** cujo prazo já passou. As prontas continuam no denominador da taxa de atraso, mas não são atrasos técnicos.
- As verificações são repetidas no servidor. As escritas são transacionais e SQLite reforça as relações e a regra de uma reparação aberta por bicicleta.

## Cópias e exportações

Cada secção oferece um CSV UTF-8 com BOM, delimitado por ponto e vírgula. **Ajuda e cópias** permite descarregar uma cópia consistente da base SQLite e restaurar uma cópia válida do OficinaTrack. O restauro substitui todos os dados atuais; a interface pede confirmação e o servidor verifica a integridade, a versão e as relações antes de aplicar a cópia. Guarde uma cópia dos dados atuais antes de restaurar.

## Testes

Execute a suíte automática a partir da pasta do projeto:

```sh
python -m unittest discover -s tests -v
```

Os testes cobrem regras de domínio, cronologia, integridade e concorrência, cálculo exato, filtros, resumo, seed, CSV, backup/restauro e os principais percursos HTTP. São usadas bases temporárias; a base de demonstração não é alterada.

## Organização

```text
app.py                  servidor HTTP e API
oficinatrack/db.py      ligações, transações e inicialização
oficinatrack/schema.sql esquema SQLite e restrições
oficinatrack/seed.py    dados fictícios da primeira execução
oficinatrack/service.py validação, operações e regras de negócio
static/                 interface web responsiva
tests/                  testes automáticos de serviço e HTTP
```

O resumo e as restantes listas são servidos pela API local (`/api/resumo`, `/api/clientes`, `/api/bicicletas`, `/api/reparacoes` e `/api/tarefas`). A implementação não gere stock, pagamentos, IVA, faturação, autenticação ou utilização em rede.
