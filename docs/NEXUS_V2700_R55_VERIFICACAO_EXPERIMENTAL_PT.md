# Nexus V2700 — Marco de Verificação Experimental do Recovery R5.5

**Data do relatório:** 29/11/2026
**Classificação:** situação de engenharia experimental; documentação de transcrições locais de auditoria fornecidas pelo responsável
**Escopo:** laboratório Windows separado; **não integrado ao runtime da `main`**
**Estado de lançamento:** não congelado, não certificado e não pronto para produção

## Resumo executivo

O Recovery R5.5 é uma investigação experimental isolada de fencing de autoridade, supervisão de processos, persistência, recuperação e verificação baseada em evidências. Sessões de auditoria do Codex, em modo somente leitura, identificaram o candidato experimental `impl-v4-r10` e examinaram sua relação com os candidatos anteriores. Esta nota comunica o estado e as limitações do trabalho, sem afirmar que o candidato foi lançado ou incorporado ao repositório público.

## Observações relatadas nas transcrições de auditoria local

- **Identidade e integridade do candidato:** a revisão AG01-B relatou correspondência dos manifestos de código históricos de r4–r9 e correspondência do manifesto de código na execução do r10 com 118 arquivos. Trata-se de um resultado relatado a partir de evidências locais, **não** de uma atestação pública reproduzível via GitHub.
- **Correção específica na validação:** a H2.8 e as auditorias descrevem uma mudança nas regras dos controles negativos U7a/U7b, retirando uma permissão inadequada de ignorar a invariante de segurança **I9**. A revisão identificou alterações em `g9harness/evaluate.py` e `g9harness/harness_tests.py` entre r9 e r10.
- **Evidência experimental:** foram examinados relatórios DEV de laboratório para U7a/U7b e verificações sintéticas de regressão. Isso não corresponde à campanha integral de aceitação G9.
- **Conflito normativo:** as revisões DN01/DN02, somente leitura, identificaram um conflito entre **G4, U10b e I10** nos critérios v5 vigentes. Foi proposta, para revisão humana, uma separação prospectiva entre testes de aceitação de segurança e controles negativos diagnósticos; ela **não foi aprovada** e não altera resultados históricos.
- **Risco no avaliador:** a DN02 apontou uma possível falha de precedência de veredictos, na qual uma condição `blocked/refused` poderia ser classificada antes de uma violação de segurança. São necessários testes direcionados e correção antes de habilitar a classificação oficial.

## Gates pendentes e riscos não resolvidos

| Área | Situação neste marco |
|---|---|
| Governança normativa (G4 / U10b / I10) | Decisão e revisão independente pendentes; v5 permanece vigente |
| G8.9 e interferência do observador | Experimento proposto; não executado nessas auditorias de leitura |
| Robustez e proveniência do harness | Incompletas; investigar eventos obrigatórios, evidência causal das injeções e precedência de FAIL |
| Controles negativos U1 / Q3t e DT14 / Q4t | Trabalho de validação ainda necessário |
| Recursos G5/G6 | Restrições de RAM/processos do Windows podem bloquear cenários multiprocessos |
| Campanha integral de aceitação G9 | Não executada para o futuro candidato estabilizado |
| Prontidão para produção | Não demonstrada |

## Fronteira das evidências

Os achados provêm de transcrições de auditoria local e registros do laboratório experimental fornecidos pelo responsável pelo projeto. O candidato r10, os logs brutos e os manifestos completos **não são publicados nesta atualização exclusivamente documental**. Um leitor externo não consegue reproduzir independentemente todos os resultados locais relatados a partir deste repositório. Nenhum caminho privado, identificador de dispositivo, token, credencial, log bruto ou endereço de rede é publicado aqui.

A branch `main` continua sendo a referência para suas capacidades implementadas e seus checks de CI. Este trabalho experimental **não demonstra consenso distribuído, voto persistente, commit por maioria, segurança sob partições ou escritas multinó seguras** para a `main`. Não implica tag de release, alteração de código-fonte, modificação de workflow ou merge.

## Próximas decisões de engenharia

1. Submeter o protocolo prospectivo G4/U10b/I10 a revisão independente e decisão formal, sem reclassificar PASS retroativamente.
2. Caracterizar os efeitos de observação G8.9 antes de depender das alegações de observabilidade do armazenamento.
3. Fortalecer a precedência do avaliador, a proveniência das evidências e os controles negativos obrigatórios em um futuro candidato isolado de estabilização.
4. Executar a campanha DEV completa e, depois de autorização, a avaliação G9 sob um único hash de código identificado, com evidências preservadas e revisão independente de encerramento.

**Princípio de engenharia:** Da implementação às evidências. Das evidências à verificação.