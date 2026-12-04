> [!CAUTION]
> **Historical document (v500/v600 period), revised on 2026-12-04.** Statements that current evidence does not support were rewritten as historical records or hypotheses, and an accidental duplicate copy of the content was removed. The original wording remains in the Git history. This is **not** a production or critical-infrastructure readiness statement. For the current state, capabilities and limitations see the [project README](README.md) and the [documentation index](docs/README.md).
>
> **Documento histórico (período v500/v600), revisado em 2026-12-04.** Afirmações que as evidências atuais não sustentam foram reescritas como registros históricos ou hipóteses, e uma cópia duplicada acidental do conteúdo foi removida. O texto original permanece no histórico do Git. **Não** é declaração de prontidão para produção nem para infraestrutura crítica. Para o estado atual, as capacidades e as limitações, veja o [README do projeto](README.pt-BR.md) e o [índice da documentação](docs/README.pt-BR.md).

# Dashboard Executivo – Nexus Runtime v500 (registro histórico)

## 1. Status operacional registrado no experimento v500
Valores de uma execução experimental do supervisor local v500 em ambiente Termux. Não foram reproduzidos nesta revisão e não se aplicam ao runtime distribuído V2700.
- Sistema: em execução durante o experimento
- Blocos em Cache/DB: 5.302
- Tempo Médio de Resposta: 7,49 ms
- Latência Crítica (P95): 12,62 ms
- Latência Extrema (P99): 13,82 ms
- Disponibilidade: **não medida**. A cifra de 99,99% publicada anteriormente não tem medição de disponibilidade que a sustente e foi retirada.

## 2. Resultados do experimento de caos (v500)
- Execuções sob caos: 100 ciclos consecutivos
- Resultado registrado: 100% dos blocos recuperados nesses 100 ciclos. Isso **não** é uma garantia geral de recuperação nem de "zero data loss": não houve teste de queda de energia, falha de mídia ou outros modos de falha.
- Eventos registrados: 5.240 transações com encadeamento criptográfico
- Latência média de recuperação: 9,75 ms
- P95: 13,55 ms | P99: 29,06 ms
- Documento assinado digitalmente (ICP-Brasil / gov.br) como **registro de autoria**, não como auditoria oficial ou certificação independente (ver [DOSSIE_TECNICO_C20.md](DOSSIE_TECNICO_C20.md)).

## 3. Protocolos de validação (v500)
- Sandbox de Engenharia de Caos: ingestão contínua a 125 Hz, interrupção abrupta via SIGKILL, reconstrução forense do log.
- Protocolo de Resiliência Estocástica: POP com critérios de conformidade (100% dos blocos recuperados no experimento).
- Manifesto Técnico de Conformidade: autodeclaração do autor de conformidade com o próprio protocolo, assinada digitalmente; não é avaliação de terceiros.

## 4. Narrativa institucional
- Publicações técnicas em rede profissional.
- Engajamento observado pelo autor: mais de 50% das impressões vindas de fora da rede. Isso não demonstra demanda comercial.
- Posicionamento pretendido: infraestrutura soberana para Edge AI.

## 5. Hipóteses comerciais (não validadas)
- Protótipo reproduzível pelo procedimento descrito; sem reprodução independente registrada.
- Valuation de R$ 5 milhões: hipótese do autor, sem avaliação financeira independente.
- R$ 10M+ em contratos: hipótese, sem contrato ou cliente registrado.
- Retorno de 3x em 5 anos: projeção não validada.

## 🚀 Conclusão
O Nexus Runtime v500 foi um **protótipo experimental** com telemetria e protocolos de teste documentados pelo autor. Ele **não** está pronto para ser apresentado como infraestrutura crítica de Edge AI, e as hipóteses comerciais acima não estão validadas.
