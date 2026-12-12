# Nexus Runtime Platform v2800.0.0-alpha.1: MW06 Adaptive Multi-WAN (experimental pre-release)

> **Experimental pre-release.** `v2700.0.0` remains the GitHub "Latest" release and the reference for the runtime.
> **Laboratory code, outside the runtime:** nothing in `nexus/`, the CLI or the wheel changed, and the V2700
> implementation, contracts and safety mechanisms are untouched. The package version in `pyproject.toml` stays
> `2700.0.0`, because MW06 is not part of the installable package.
> **Not a production certification.** Each physical experiment was executed once; there are no statistics.

## What is new

MW06 is a client-side layer that keeps authenticated compute tasks consistent across real link interruptions between
a Windows PC on optical fiber and an Android phone (Termux) on Starlink, over Tailscale. It runs on top of the
unchanged MW05E v3 laboratory server and the unchanged V2700 protocol (HMAC envelopes, TTL, anti-replay).

| Mechanism | What it does |
|---|---|
| Adaptive timeout | RFC 6298 estimator over the network RTT (floor 1 s, cap 10 s), back-off, per-class execution EWMA |
| Intent ledger | Each intent is written with fsync **before** sending; opening fails closed on internal damage |
| Reconciliation | UNKNOWN/PENDING are resolved by status, never by a blind resend; the same `task_id` is reused, and server idempotency absorbs a delayed original |
| Crash recovery | `reconcile()` resumes the open intents with their original identifiers |
| Verification | `mw06_verify` checks the server journal against the client ledger, on the phone and again on Windows |

**Files** (all additive):
- `validation/multiwan-mw06/`: code, frozen MW05E v3 tools, 76 tests, operator scripts, `PROVENANCE.md`;
- `docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_EN.md` and `_PT.md`;
- `assets/mw06/`: figures;
- additive rows in both READMEs (plus the MW06 link appended to the existing reports line) and two lines in `.gitattributes`, so the sealed bytes are kept as they are.

## Results (recorded, one execution per phase)

| Execution | Baseline (MW05E SafeClient) | Adaptive (MW06) |
|---|---|---|
| Unit tests | | **76/76** |
| Local emulation r4 (loopback, emulated faults; not physical evidence): intents with a final result | 46/71 | **71/71** |
| ↳ of which confirmed (the other one is `INTERRUPTED` by the server restart in S7, on both sides) | 45/71 | 70/71 |
| Physical Phase 1 (no cuts): 20/20 tasks | 10/10 | 10/10 |
| Physical Phase 2 (formal comparison **inconclusive**: both cuts classified `CUT_NOT_OBSERVED`) | 41/54 | 54/54 |
| Complementary P4: 2 cuts observed, `comparable: true` | 20/42 | **42/42** |
| Tasks overlapping the outage (complementary P4) | 2/24 | **19/19** |
| Duplicate executions (all phases) | 0 | 0 |

- **Abrupt client termination:** 2/2 intents reconciled with their original identifiers (physical Phase 2, P5);
  5/5 in the emulation.
- **Windows–Android cross-check:** every physical phase was verified on the phone and re-verified independently on
  Windows, with identical verdicts. That Windows result was recorded in the working reports, not stored as a file; for
  this release `mw06_verify` was re-run on the published journals and ledgers, and all 6 verdicts (3 runs × 2 modes)
  matched the phone's field by field.
- The 35 baseline tasks that were not confirmed **were not executed** on the server: they were lost, not duplicated.
- `comparable: true` is the tool's criterion; the two outages were unequal (71.0 s and 55.9 s), so it is not a
  statistical equivalence.

## Integrity

| Item | SHA-256 |
|---|---|
| Sealed MW06 technical package `NEXUS-V2800-MW06-PACOTE-TECNICO-20261212.zip` (not attached) | `90d71e4b7ca88afeccbb4e4fe8c2e509459b363323e2127367c1eb7e9af69983` |
| Its manifest | `6cefcf5ba9c7cf15c0116da2a8279e3723c08d34fa1f93fe8e205e0c2fd653d0` |
| Public package `NEXUS-V2800-MW06-PUBLIC-v2800.0.0-alpha.1.zip` (asset) | `75213c2fcf8a3d7f0a4d20fe53c057fc81fd415719ec724dc1aca424d59a93b3` |
| Its manifest (`SHA256SUMS` inside the zip) | `43f1c7169ce902ff7855392c954fedbd4eb0b7ac7f28f5c67c4a81f762f698ed` |

The `SHA256SUMS` inside each evidence run also lists empty lock files (`client.lock`, `writer.lock`; the hash of an empty file) that were never part of the sealed package; verify them with `sha256sum -c --ignore-missing`.

**Withheld for privacy:** the three phone-side server start records store `git status --porcelain` of the phone's Termux home directory (file and directory names only). They, and the three verification zips that contain them, are not in the public package; they remain unchanged in the sealed package, and the package's `LEIA-ME-README.md` lists their sealed SHA-256. The server journals, verdicts and client bindings of every physical run are included.

The author reports that the consolidated MW06 dossier was electronically signed through Gov.br on 12 December 2026 at
11:58:31 BRT and approved by the ITI validator at 11:59:58 BRT, with SHA-256
`7653e69f1affcc8b32416959136cd13e1a157b079d4cb6c9c7b090c6bcded34e` recorded in the ITI report. A separate check
performed with ChatGPT found the signed file to match that hash; the signed PDF and the ITI report were not available
when this release was prepared, so that match was not re-checked here. Neither is published. The signature attests
authorship and document integrity, not a technical certification.

## Compatibility

Reproduced locally on the candidate (Windows 11, Python 3.14.6), with the same commands as `ci.yml`:

| Job | Result |
|---|---|
| `test-and-build` | compileall OK (no new warning); imports OK; **926 passed, 1 xfailed**; build OK; MW06 not in the wheel |
| W05/W06 S1–S5 harness | **107/107** (90 unit + 17 orchestration) |
| W07 hub hardening | **70/70** |
| MW06 (in the repository layout) | **76/76** |

1,103 passed and 1 xfailed in total, the same counts as CI on `main`. `consensus-lab` is not triggered, because none of
its paths change.

## Not claimed

Production readiness or certification; physical distributed consensus; a universal exactly-once guarantee; bandwidth
aggregation; automatic failover between providers (each device used a single provider).

## Limitations

- One execution per phase; no confidence intervals.
- Network environment and cuts were declared and performed manually by the operator.
- Phase 2 stays inconclusive, and its criterion was not changed. The complementary P4 used a corrected end-of-cut
  protocol, declared before the run.
- Unequal outages in the complementary P4; latency tail not attributed; the direct/DERP path varied between runs.
- The address check uses a bind probe, which is weaker without netlink (Android 15).
- The baseline is the SafeClient default, not the complete MW05E remote client.
- Accepted residual: the frozen server cannot fence a delayed authorized retry; that option was off in every physical run.

## Quick start

```bash
cd validation/multiwan-mw06
mkdir -p base/v2700 && git -C ../.. archive v2700.0.0 | tar -x -C base/v2700
python -B -m unittest tests.test_mw06_unit tests.test_mw06_review_fixes
```

Full report: [EN](https://github.com/gutembergpb27/Termux-nexus/blob/v2800.0.0-alpha.1/docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_EN.md) · [PT](https://github.com/gutembergpb27/Termux-nexus/blob/v2800.0.0-alpha.1/docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_PT.md).

---

## Português

# Nexus Runtime Platform v2800.0.0-alpha.1: MW06 Adaptive Multi-WAN (pré-release experimental)

> **Pré-release experimental.** A `v2700.0.0` continua sendo a versão "Latest" no GitHub e a referência do runtime.
> **Código de laboratório, fora do runtime:** nada mudou em `nexus/`, na CLI ou na wheel. A implementação da V2700,
> seus contratos e mecanismos de segurança não foram alterados. A versão do pacote em `pyproject.toml` continua
> `2700.0.0`, porque a MW06 não faz parte do pacote instalável.
> **Não é certificação de produção.** Cada experimento físico foi executado uma vez; não há estatística.

## O que há de novo

A MW06 é uma camada do lado cliente que mantém consistentes tarefas computacionais autenticadas durante interrupções
reais de enlace entre um PC Windows na fibra óptica e um celular Android (Termux) na Starlink, via Tailscale. Ela roda
sobre o servidor de laboratório MW05E v3 e o protocolo da V2700 (envelopes HMAC, TTL, anti-replay), ambos inalterados.

| Mecanismo | O que faz |
|---|---|
| Timeout adaptativo | Estimador RFC 6298 sobre o RTT de rede (piso 1 s, teto 10 s), back-off, EWMA de execução por classe |
| Ledger de intenções | Cada intenção é gravada com fsync **antes** do envio; a abertura falha fechada se houver dano interno |
| Reconciliação | UNKNOWN/PENDING são resolvidos por status, nunca por reenvio às cegas; o mesmo `task_id` é reutilizado, e a idempotência do servidor absorve um original atrasado |
| Recuperação após queda | `reconcile()` retoma as intenções abertas com os identificadores originais |
| Verificação | `mw06_verify` confronta o journal do servidor com o ledger do cliente, no celular e novamente no Windows |

**Arquivos** (todos aditivos):
- `validation/multiwan-mw06/`: código, ferramentas MW05E v3 congeladas, 76 testes, scripts do operador, `PROVENANCE.md`;
- `docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_EN.md` e `_PT.md`;
- `assets/mw06/`: figuras;
- linhas acrescentadas nos dois READMEs (mais o link da MW06 ao fim da linha de relatórios existente) e duas linhas no `.gitattributes`, para manter os bytes selados.

## Resultados (registrados, uma execução por fase)

| Execução | Baseline (MW05E SafeClient) | Adaptativo (MW06) |
|---|---|---|
| Testes unitários | | **76/76** |
| Emulação local r4 (loopback, falhas emuladas; não é evidência física): intenções com resultado final | 46/71 | **71/71** |
| ↳ das quais confirmadas (a outra é `INTERRUPTED` pelo reinício do servidor no S7, dos dois lados) | 45/71 | 70/71 |
| Fase física 1 (sem cortes): 20/20 tarefas | 10/10 | 10/10 |
| Fase física 2 (comparação formal **inconclusiva**: os dois cortes classificados `CUT_NOT_OBSERVED`) | 41/54 | 54/54 |
| P4 complementar: 2 cortes observados, `comparable: true` | 20/42 | **42/42** |
| Tarefas sobrepostas ao apagão (P4 complementar) | 2/24 | **19/19** |
| Execuções duplicadas (todas as fases) | 0 | 0 |

- **Encerramento abrupto do cliente:** 2/2 intenções reconciliadas com os identificadores originais (Fase física 2,
  P5); 5/5 na emulação.
- **Verificação cruzada Windows–Android:** cada fase física foi verificada no celular e reverificada de forma
  independente no Windows, com vereditos idênticos. Esse resultado do Windows ficou registrado nos relatórios de
  trabalho, não em arquivo próprio; para esta versão, o `mw06_verify` foi executado de novo sobre os journals e
  ledgers publicados, e os 6 vereditos (3 execuções × 2 modos) coincidiram campo a campo com os do celular.
- As 35 tarefas do baseline não confirmadas **não foram executadas** no servidor: foram perdidas, não duplicadas.
- `comparable: true` é o critério da ferramenta; os dois apagões foram desiguais (71,0 s e 55,9 s), portanto não se
  trata de equivalência estatística.

## Integridade

| Item | SHA-256 |
|---|---|
| Pacote técnico selado da MW06 `NEXUS-V2800-MW06-PACOTE-TECNICO-20261212.zip` (não anexado) | `90d71e4b7ca88afeccbb4e4fe8c2e509459b363323e2127367c1eb7e9af69983` |
| Seu manifesto | `6cefcf5ba9c7cf15c0116da2a8279e3723c08d34fa1f93fe8e205e0c2fd653d0` |
| Pacote público `NEXUS-V2800-MW06-PUBLIC-v2800.0.0-alpha.1.zip` (asset) | `75213c2fcf8a3d7f0a4d20fe53c057fc81fd415719ec724dc1aca424d59a93b3` |
| Seu manifesto (`SHA256SUMS` dentro do zip) | `43f1c7169ce902ff7855392c954fedbd4eb0b7ac7f28f5c67c4a81f762f698ed` |

O `SHA256SUMS` de cada execução de evidência também lista arquivos de trava vazios (`client.lock`, `writer.lock`; o hash de um arquivo vazio) que nunca fizeram parte do pacote selado; verifique com `sha256sum -c --ignore-missing`.

**Retidos por privacidade:** os três registros de início do servidor no celular guardam `git status --porcelain` do diretório home do Termux (apenas nomes de arquivos e pastas). Eles e os três zips de verificação que os contêm não estão no pacote público; continuam inalterados no pacote selado, e o `LEIA-ME-README.md` do pacote lista seus SHA-256 selados. Os journals do servidor, os vereditos e os vínculos com o cliente de cada execução física estão incluídos.

O autor informa que o dossiê consolidado da MW06 foi assinado eletronicamente pelo Gov.br em 12/12/2026, às 11:58:31
(BRT), e aprovado pelo Validador do ITI às 11:59:58 (BRT), com o SHA-256
`7653e69f1affcc8b32416959136cd13e1a157b079d4cb6c9c7b090c6bcded34e` registrado no relatório do ITI. Uma verificação
separada, feita com o ChatGPT, constatou que o arquivo assinado corresponde a esse hash; o PDF assinado e o relatório
do ITI não estavam disponíveis na preparação desta versão, por isso a correspondência não foi reverificada aqui.
Nenhum dos dois é publicado. A assinatura atesta autoria e integridade do documento, não certificação técnica.

## Compatibilidade

Reproduzida localmente sobre o candidato (Windows 11, Python 3.14.6), com os mesmos comandos do `ci.yml`:

| Job | Resultado |
|---|---|
| `test-and-build` | compileall OK (nenhum aviso novo); importações OK; **926 aprovados, 1 xfailed**; build OK; MW06 fora da wheel |
| W05/W06 S1–S5 harness | **107/107** (90 unitários + 17 de orquestração) |
| W07 hub hardening | **70/70** |
| MW06 (na estrutura do repositório) | **76/76** |

Total de 1.103 aprovados e 1 xfailed, as mesmas contagens da CI na `main`. O `consensus-lab` não é acionado, porque
nenhum dos seus caminhos muda.

## O que não é declarado

Prontidão ou certificação para produção; consenso distribuído físico; garantia universal de execução exatamente uma
vez; agregação de largura de banda; failover automático entre provedores (cada dispositivo usou um único provedor).

## Limitações

- Uma execução por fase; nenhum intervalo de confiança.
- Ambiente de rede e cortes declarados e executados manualmente pelo operador.
- A Fase 2 continua inconclusiva, e seu critério não foi alterado. A P4 complementar usou um protocolo de fim de corte
  corrigido, declarado antes da execução.
- Apagões desiguais na P4 complementar; cauda de latência não atribuída; caminho direto/DERP variável entre execuções.
- A checagem do endereço usa bind probe, mais fraca sem netlink (Android 15).
- O baseline é o padrão do SafeClient, não o cliente remoto MW05E completo.
- Resíduo aceito: o servidor congelado não consegue cercar um retry autorizado atrasado; essa opção ficou desligada em
  todas as execuções físicas.

## Início rápido

```bash
cd validation/multiwan-mw06
mkdir -p base/v2700 && git -C ../.. archive v2700.0.0 | tar -x -C base/v2700
python -B -m unittest tests.test_mw06_unit tests.test_mw06_review_fixes
```

Relatório completo: [PT](https://github.com/gutembergpb27/Termux-nexus/blob/v2800.0.0-alpha.1/docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_PT.md) · [EN](https://github.com/gutembergpb27/Termux-nexus/blob/v2800.0.0-alpha.1/docs/NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_EN.md).
