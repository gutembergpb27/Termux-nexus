# MW06 — Laboratório Adaptive Multi-WAN (experimental)

English: [README.md](README.md) · Relatório: [PT](../../docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_PT.md) ·
[EN](../../docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_EN.md) · Proveniência: [PROVENANCE.md](PROVENANCE.md)

> **Código de laboratório, fora do runtime do Nexus.** Nada daqui é importado por `nexus/`, pela CLI ou pela wheel.
> A implementação da V2700, seus contratos e mecanismos de segurança não foram alterados. A MW06 **não** oferece
> prontidão para produção, consenso distribuído físico, garantia universal de execução exatamente uma vez, agregação
> de largura de banda nem failover automático entre provedores.

A MW06 é uma camada do lado cliente que mantém consistentes tarefas computacionais autenticadas durante interrupções
reais de enlace entre um PC Windows na fibra óptica e um celular Android (Termux) na Starlink, via Tailscale. Ela é
construída sobre o servidor de laboratório MW05E v3 e o protocolo da V2700, ambos inalterados.

## Conteúdo

| Caminho | Conteúdo |
|---|---|
| `tools/mw06_adaptive.py` | AdaptiveClient: timeout RFC 6298 (piso 1 s, teto 10 s), back-off com jitter, ledger de intenções fail-closed, reconciliação começando pelo status |
| `tools/mw06_telemetry.py` | RTT, perda e disponibilidade; classificação do caminho Tailscale (direto/DERP) |
| `tools/mw06_verify.py` | Verificador de efeitos duplicados sobre o journal do servidor e o ledger do cliente |
| `tools/mw06_faultproxy.py`, `tools/mw06_local_compare.py` | Proxy de falhas em loopback e a emulação baseline × adaptativo (não é evidência física) |
| `tools/mw06_physical_client.py`, `tools/mw06_package.py` | Driver do piloto físico (lado Windows) e gerador dos pacotes de campo |
| `vendor/mw05e-tools-v3/` | Servidor e ferramentas cliente MW05E v3 congelados, usados sem alteração |
| `tests/` | 76 testes unitários e de regressão |
| `physical/` | Scripts do operador para Windows e Termux, incluindo as versões históricas que foram executadas |
| `results/mw06-figure-data.json` | Dados das figuras publicadas, extraídos das evidências brutas |

## Rodar os testes

```bash
cd validation/multiwan-mw06
mkdir -p base/v2700 && git -C ../.. archive v2700.0.0 | tar -x -C base/v2700   # exportação da V2700 somente leitura (ignorada pelo git)
python -B -m unittest tests.test_mw06_unit tests.test_mw06_review_fixes         # 76 testes
```

Os testes da máquina de estados usam um cliente simulado: são testes de lógica, não evidência de rede. Eles não rodam
no job padrão de `pytest` do repositório (`testpaths = ["tests"]`).

## Resultados registrados (uma execução por fase)

| Execução | Baseline (MW05E SafeClient) | Adaptativo (MW06) |
|---|---|---|
| Emulação local r4 (loopback, falhas emuladas): intenções com resultado final (confirmadas: 45 × 70; 1 `INTERRUPTED` de cada lado, S7) | 46/71 | **71/71** |
| Fase física 1 (sem cortes) | 10/10 | 10/10 |
| Fase física 2 (cortes **não observados**: comparação formal **inconclusiva**) | 41/54 | 54/54 |
| P4 complementar (2 cortes observados, `comparable: true`) | 20/42 | **42/42** |
| Tarefas sobrepostas ao apagão (P4 complementar) | 2/24 | **19/19** |
| Execuções duplicadas | 0 | 0 |

Encerramento abrupto do cliente: 2/2 intenções físicas (5/5 emuladas) reconciliadas com os identificadores
originais. Cada fase foi verificada no celular e reverificada de forma independente no Windows. Os apagões da P4
complementar foram desiguais (71,0 s e 55,9 s), o resultado da Fase 2 continua inconclusivo e não há estatística. Ver
o relatório para todas as limitações.
