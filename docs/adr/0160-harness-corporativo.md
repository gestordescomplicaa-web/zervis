# ADR 0160 — Harness Corporativo: multi-grupo, conectores por setor, execução com aprovação, relatórios e LGPD

Data: 14/12/2026.

## Contexto

Nos ADRs [0105](0105-empresas-e-grupos.md) e [0108](0108-ze-nos-grupos.md), cada empresa tinha um
único grupo de WhatsApp restrito à leitura da vitrine, sem controle de cota de tokens por grupo,
sem acesso controlado a conectores MCP/Apps do cliente, sem relatórios agendados e sem painel de
histórico e encerramento LGPD ([docs/plano-empresas.md](../plano-empresas.md)).

## Decisão

Implementar o **Harness Corporativo** em quatro fatias sobre o núcleo e o painel:

1. **Multi-grupo e cotas por setor (PR #349):** cada empresa mantém `grupos: tuple[GrupoEmpresa, ...]`
   por área (ex.: Financeiro, Design, Estratégia), lista opcional `autorizados`, modos de operação
   (`vitrine`, `leitura_conectores`, `execucao_com_aprovacao`) e contabilidade de tokens/custo em
   SQLite WAL (`zervis/empresas_consumo.py`) com teto diário/mensal por grupo e teto mensal por
   empresa, alertas de 80% e 100% e bloqueio antes de acionar o modelo.
2. **Escopo estrito de Conectores MCP e Apps Composio por setor (PR #350):** `zervis/empresas_harness.py`
   sobe o cérebro sob demanda no núcleo (0 MB ocioso) respeitando o motor/modelo da empresa e o
   Switch Auto ([ADR 0161](0161-paridade-universal-modelos.md)), montando apenas conectores e apps
   ligados à pasta do projeto da empresa (`empresa.pasta`) e filtrados para o setor do grupo. Sem
   pasta configurada, falha fechado sem nunca cair para o escopo pessoal do dono.
3. **Execução com aprovação fail-closed no painel (PR #358):** no modo `execucao_com_aprovacao`,
   leituras livres continuam automáticas, `mcp__apps__app_executar` sai de `livres` e toda escrita
   em MCP ou Composio passa por `prechecar` + `autoaprovar` + aprovação explícita do gestor no
   painel autenticado (`Aprovacoes`), exibida em **Empresas**, no **Sino / Precisa de você** e no
   **Chat do Início**. Defesa em profundidade revalida `autorizados` no núcleo, limita a 3
   aprovações por turno (`MAX_APROVACOES_TURNO`) e nega ao recusar, expirar ou reiniciar.
4. **Relatórios agendados, histórico consolidado e LGPD (PR 4/4):** `zervis/empresas_relatorios.py`
   integra o tipo `relatorio` à fila durável em SQLite (`Jobs`, [ADR 0069](0069-fila-duravel-das-automacoes.md))
   para enviar arquivos `.md`/`.txt` estritamente dentro da vitrine da empresa com chave idempotente
   (`relatorio:<execucao_id>`), sem reenvio cego em reinícios; expõe no painel da empresa os
   agendamentos, envios, conversas, encaminhamentos, exportação JSON completa (portabilidade) e
   apagamento LGPD (agendamentos, SQLite de consumo/alertas, pasta `<dados>/empresas/<id>/` e
   cadastro, sem tocar no repositório Git do projeto nem em outras empresas).

## Consequências

- Um único Zérvis gerencia múltiplas empresas e setores com isolamento imposto em código entre
  clientes, setores e escopo pessoal do gestor.
- Relatórios agendados reutilizam a fila durável existente sem novo daemon nem duplicação de envio.
- O encerramento de contrato de um cliente remove todos os dados operacionais e registros de
  consumo da empresa em uma única ação auditada na Atividade.
