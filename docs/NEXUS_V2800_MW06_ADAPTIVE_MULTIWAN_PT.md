# Nexus Runtime Platform V2800 — Adaptive Multi-WAN (MW06)

## Relatório técnico (edição do repositório)

**Autor:** Gutemberg Procópio Barbosa · **Projeto:** Nexus Runtime Platform V2800 — Adaptive Multi-WAN ·
**Conclusão experimental:** 12/12/2026 · **Classificação:** pré-lançamento experimental `v2800.0.0-alpha.1` ·
English: [NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_EN.md](NEXUS_V2800_MW06_ADAPTIVE_MULTIWAN_EN.md)

Esta é a edição para o repositório do dossiê técnico final da MW06. Os números e as conclusões não mudaram; só o
cabeçalho, a seção de integridade, as instruções de reprodução e a seção de assinatura foram adaptados ao repositório.
Código, testes e scripts do operador: [`validation/multiwan-mw06/`](../validation/multiwan-mw06/).

> **Escopo e não-alegações.** A MW06 é uma camada experimental do lado cliente, construída sobre o servidor de
> laboratório MW05E v3 e o protocolo da V2700, ambos inalterados. Este dossiê **não** declara: certificação ou
> prontidão para produção; consenso distribuído físico; garantia universal de execução exatamente uma vez; agregação
> simultânea de largura de banda entre enlaces; failover automático entre provedores (cada dispositivo usou um único
> provedor: o Windows na fibra, o celular na Starlink). Cada experimento físico foi executado **uma vez**: os resultados são
> observações documentadas, não estatística. Os resultados inconclusivos e as limitações estão preservados.

## 1. Vínculo de integridade com as evidências

O pacote técnico selado (implementação, testes, documentação de trabalho, revisões e evidências integrais) foi
gerado **antes** do dossiê final, que cita os hashes abaixo. O pacote não contém o dossiê, o que evita referência
circular. O código, os testes e os scripts do operador em
[`validation/multiwan-mw06/`](../validation/multiwan-mw06/) são cópias idênticas, byte a byte, de entradas do pacote;
ver [`PROVENANCE.md`](../validation/multiwan-mw06/PROVENANCE.md).

| Item | SHA-256 |
|---|---|
| NEXUS-V2800-MW06-PACOTE-TECNICO-20261212.zip (1.252.075 bytes; 226 arquivos + SHA256SUMS + LEIA-ME) | `90d71e4b7ca88afeccbb4e4fe8c2e509459b363323e2127367c1eb7e9af69983` |
| MANIFESTO-SHA256-PACOTE-TECNICO.txt (idêntico ao SHA256SUMS interno do pacote) | `6cefcf5ba9c7cf15c0116da2a8279e3723c08d34fa1f93fe8e205e0c2fd653d0` |

Manifestos históricos preservados dentro do pacote:
- `MW06-SHA256SUMS` (original);
- `-UPDATE1` a `-UPDATE4`, com as notas `.NOTE` que registram as divergências documentadas.

**Dossiê consolidado assinado.** O autor informa que o dossiê consolidado da MW06 foi assinado eletronicamente pelo
Gov.br em 12/12/2026, às 11:58:31 (BRT), e aprovado pelo Validador do ITI às 11:59:58 (BRT). O SHA-256 registrado no
relatório do ITI é `7653e69f1affcc8b32416959136cd13e1a157b079d4cb6c9c7b090c6bcded34e`. Uma verificação separada, feita com o ChatGPT,
constatou que o arquivo assinado corresponde a esse hash. O PDF assinado e o relatório do ITI **não** estavam
disponíveis na preparação desta edição; por isso a correspondência não foi reverificada aqui, e nenhum dos dois é
publicado. A assinatura eletrônica atesta autoria e integridade do documento; não é certificação técnica dos resultados.

## 2. Histórico: da V2700 à V2800

| Marco | Conteúdo (conforme documentação publicada ou registrada) |
|---|---|
| V2500 rc1 · V2600 alpha.1 | Linhas anteriores do runtime |
| V2700 rc1 → rc2 | Contratos de arquitetura; validação, coordenação, failover, segurança de quórum e estados degradados |
| **V2700** `v2700.0.0` (base publicada) | Primeiro caminho de execução autorizado por consenso (3 processos, loopback, um host Windows), com fencing por token e worker protegido. **Não** é certificação de produção |
| Multi-WAN 01–03, 04C | Experimentos de conectividade externa (limitados) |
| MW05E | Piloto físico Windows ↔ Android: correlação 66/66 dos ids de tarefas concluídas |
| MW05K-2 | Piloto físico de controles negativos: 20/20 rejeições correlacionadas por requisição |
| **V2800 — MW06** | Camada **Adaptive Multi-WAN** no cliente; validação física fibra ↔ Starlink com interrupções reais (este dossiê) |

A V2700 publicada **não foi alterada**: a MW06 a usa somente para leitura, a partir de uma exportação da tag
`v2700.0.0`.

## 3. Arquitetura Adaptive Multi-WAN

![Arquitetura MW06](../assets/mw06/fig-arquitetura-pt.png)

- **Lado Windows (fibra):** orquestrador → cliente físico (fases P0–P6) → **AdaptiveClient (MW06)** → SafeClient
  MW05E (inalterado) → protocolo V2700 (HMAC, TTL, anti-replay).
- **Lado Android/Termux (Starlink):** script de um bloco → servidor MW05E v3 inalterado, com journal persistente
  (fsync por registro), idempotência por `task_id` vinculada ao hash do payload, `COMPUTE_TASK` e `COMPUTE_STATUS`,
  e TaskWorker da V2700.
- **Transporte:** Tailscale (WireGuard), por caminho direto ou via relay DERP; o servidor escuta somente no endereço
  Tailscale do telefone.
- **Arquivos (pacote, segredo efêmero e evidências):** Taildrop, dentro da mesma rede privada.

### 3.1 Timeout adaptativo
- Estimador RFC 6298 sobre o RTT de rede: SRTT + 4·RTTVAR, **piso 1 s**, teto 10 s.
- Dobra (back-off) a cada timeout.
- Soma uma EWMA do tempo de execução no servidor, por classe de tarefa.
- Só usa amostras de respostas **verificadas e correlacionadas** a uma primeira transmissão.

### 3.2 Persistência das intenções (ledger)
- Cada intenção é gravada **antes** do envio, em JSONL com fsync por registro e trava de escritor único.
- Dano interno faz a abertura **falhar fechada**. Uma cauda truncada é cortada e preservada em `.torn`.
- Registros: `intent`, `attempt`, `retry_auth` e `outcome`.

### 3.3 Máquina de estados e reconciliação automática

![Máquina de estados](../assets/mw06/fig-maquina-estados-pt.png)

- **Não enviado** (recusa, timeout de conexão): back-off e reenvio do **mesmo** `task_id`.
- **UNKNOWN / PENDING:** **somente** consulta de status, nunca reenvio cego.
- **NOT_RECEIVED:** reenvio do mesmo `task_id`. A idempotência do servidor absorve um original atrasado.
- **INTERRUPTED:** terminal. O retry opcional ficou **desligado** em todas as execuções físicas.
- **`task_id` já conhecido:** respondido pelo ledger se terminal, retomado por status se aberto.

### 3.4 Recuperação após encerramento abrupto do cliente
`reconcile()` reabre o ledger e retoma todas as intenções abertas com os **identificadores originais**, consultando o
status antes de qualquer reenvio.

### 3.5 Linha de base (baseline)
Padrões do **MW05E SafeClient**: timeout fixo de 10 s, um envio, resolução de UNKNOWN por status (20 × 0,5 s), sem
ledger. O baseline é registrado em um ledger apenas para verificação, sem alterar seu comportamento.

## 4. Testes unitários e experimentos emulados

**Testes unitários:** 76/76 aprovados (execução de registro de 12/12/2026, Python 3.14.6), e novamente 76/76 na
estrutura deste repositório, na preparação do candidato à publicação. Os testes da máquina de estados usam um cliente simulado: são testes **de
lógica**, não evidência de rede.

**Emulação local (rodada final r4):** servidor MW05E real e TCP real em 127.0.0.1, com falhas emuladas por um proxy.
**Não é evidência física.**

![Emulação](../assets/mw06/fig-emulacao-pt.png)

| Cenário (r4) | Baseline | Adaptativo |
|---|---|---|
| S1 limpo (20) · S2 resposta perdida após execução (10) | 20 · 10 (cache) | 20 · 10 (cache) |
| S3 reset de conexão (10) · S4 apagão de 5 s por tarefa (10) | **0 · 0** | **10 · 10** |
| S5 pico de 1,5 s (10) | 10 | 10 (cache, após timeout precoce) |
| S6 queda do processo cliente (5 em voo) | **5 intenções perdidas pelo cliente** (1 delas chegou a executar no servidor, sem resultado conhecido pelo cliente) | **5/5 reconciliadas**, ids preservados |
| S7 reinício do servidor com tarefa em execução | INTERRUPTED, sem reexecução | INTERRUPTED, sem reexecução |
| Intenções sem resultado final / duplicatas | 25/71 · 0 | **0/71 · 0** |

## 5. Comunicação física Starlink–fibra

**Ambiente (declarado pelo operador):**
- Windows na fibra óptica;
- Motorola Edge 40 Neo com Android 15/Termux, só na Starlink, com os dados móveis desligados;
- Tailscale entre os dois.

**Procedimento:**
- **Windows:** um comando no PowerShell automatiza integridade, transferência, segredo efêmero, espera autenticada,
  coleta e verificação.
- **Android:** um único bloco no Termux.
- **Sem netlink:** o Android 15 nega netlink. O endereço Tailscale vem do Windows numa configuração autenticada por
  HMAC e é verificado por **bind probe**, checagem registrada como **mais fraca** que a listagem de interfaces.

![Latência](../assets/mw06/fig-latencia-pt.png)

| Execução | Sondas | Perda | p50 | p95 | Caminho Tailscale |
|---|---|---|---|---|---|
| Fase 1 (12/12 03:42 UTC) | 30 | 0 % | 181,6 ms | 577,5 ms | 9 respostas **diretas**, 0 DERP |
| Fase 2 (12/12 04:30 UTC) | 30 | 0 % | 175,4 ms | 1165,8 ms | P0: 3 **DERP** (`sao`) → P6: 5 **diretas** |

O caminho direto/DERP variou entre execuções. A cauda de latência não foi atribuída (falta instrumentação).

## 6. Fase física 1 — sem interrupções (APROVADA)
- Baseline **10/10**; adaptativo **10/10**, com 1 recuperada do journal **sem reexecução** após um timeout adaptativo
  provocado por um pico de latência.
- Duplicatas 0, órfãs 0, executadas sem confirmação 0.
- `NO_DUPLICATE_EFFECTS_PASS` no telefone e na reverificação independente no Windows.

## 7. Fase física 2 — interrupções por modo avião e queda do cliente

### 7.1 Resultado formal: inconclusivo (preservado)
As duas janelas de corte (P4) foram classificadas **CUT_NOT_OBSERVED**, e a comparação formal ficou
**inconclusiva**. O critério **não** foi alterado e as janelas **não** foram reclassificadas.

### 7.2 Diagnóstico das janelas inconclusivas

![Linha do tempo P4](../assets/mw06/fig-linha-do-tempo-p4-pt.png)

| | Baseline | Adaptativo |
|---|---|---|
| Enlace caiu (1ª falha de sonda) | −7,0 s antes do ENTER de corte | −5,9 s |
| Programa pede a restauração | +30,0 s | +30,0 s |
| Enlace voltou (1ª entrega) | ≈ +38 s | ≈ +39 s |
| ENTER "restaurado" (fim da janela declarada) | +40,2 s | +40,5 s |
| Sondas entregues dentro da janela | **3** | **2** |

**Causa:** o protocolo pedia o ENTER **depois** da restauração. O Wi-Fi religou e esse ENTER veio cerca de 2 s depois,
então entregas legítimas ocorreram dentro da janela declarada. A contagem por início de sonda estava correta: nenhuma
sonda iniciada antes do corte foi contada dentro.

### 7.3 Observações descritivas (sem valor de comparação formal)
- Tarefas sobrepostas ao apagão medido (~46 s): baseline **2/15** (13 desistiram e **nunca foram executadas**);
  adaptativo **16/16**.
- Totais: baseline 41/54; adaptativo 54/54.
- **P5, queda abrupta do cliente** (matriz 200×200): 2/2 reconciliadas com os ids originais, uma execução por tarefa
  no journal.
- 0 duplicatas, 0 órfãs, 0 executadas sem confirmação.

## 8. Validação complementar P4 (APROVADA, relatada separadamente)

**O que mudou** (só o protocolo de medição, decidido **antes** da execução a partir do diagnóstico da seção 7.2):
- Wi-Fi do Motorola **desligado explicitamente**;
- fim do corte declarado com o Wi-Fi **ainda desligado**, seguido de 10 s de margem.

**O que não mudou:**
- o critério `CUT_OBSERVED`, **idêntico byte a byte**;
- P0–P3, P5 e P6 não foram repetidas.

| | Baseline | Adaptativo |
|---|---|---|
| Corte | **CUT_OBSERVED** (7 sondas, 0 entregues) | **CUT_OBSERVED** (7 sondas, 0 entregues) |
| Agenda (1 tarefa a cada 3 s) | 42 slots, 0 descartados | 42 slots, 0 descartados → `comparable: true` (critério da ferramenta; não equivale a equivalência estatística dos apagões) |
| Apagão medido (limites externos) | 71,0 s | 55,9 s |
| Tarefas sobrepostas ao apagão | **2/24** (22 desistiram e **nunca foram executadas**) | **19/19** |
| Total | 20/42 | **42/42** |
| Duplicatas / órfãs / sem confirmação | 0 / 0 / 0 | 0 / 0 / 0 |

Ressalva: o Wi-Fi do baseline levou 23,2 s para religar após a instrução, e o do adaptativo 7,6 s. Os apagões
foram, portanto, **desiguais**.

## 9. Tempos de recuperação (extraídos dos registros originais)

**Definição:** tempo entre a **primeira sonda entregue** após o apagão e a confirmação de cada tarefa sobreposta a ele.

![Recuperação](../assets/mw06/fig-recuperacao-p4c-pt.png)

| Execução | Baseline | Adaptativo |
|---|---|---|
| P4 complementar (cortes observados) | 3,3–4,2 s (só as 2 sobreviventes) | **0,0–4,1 s; p50 1,6 s** (19 tarefas) |
| Fase 2 (descritivo, cortes não observados) | 0,6–1,5 s (2 sobreviventes) | 0,4–6,6 s; p50 1,3 s (**12 das 16** sobrepostas; as outras 4 foram confirmadas antes da primeira sonda entregue) |

## 10. Comparação consolidada

![Totais físicos](../assets/mw06/fig-totais-fisicos-pt.png)

| Execução física | Baseline | Adaptativo |
|---|---|---|
| Fase 1 | 10/10 | 10/10 |
| Fase 2 | 41/54 | 54/54 |
| P4 complementar | 20/42 | 42/42 |
| **Total** | **71/106** | **106/106** |
| Execuções duplicadas (todas as fases) | 0 | 0 |

As 35 tarefas não confirmadas do baseline **não foram executadas** no servidor: foram perdidas, não duplicadas.

## 11. Cadeia de custódia das evidências
1. **Execução e coleta:** cada execução física gera a evidência do cliente (JSONL, ledgers, `RUN_INFO.json`,
   `SHA256SUMS`), empacotada com `.sha256` e enviada ao telefone.
2. **Verificação no telefone:** confere o SHA-256 na chegada e o manifesto do cliente. Registra o vínculo
   (`client-binding`: hash do zip do cliente, `RUN_INFO`, hashes dos ledgers, `BIND_CHECK.txt`), copia o journal do
   servidor, roda `mw06_verify` e grava o próprio manifesto.
3. **Retorno ao Windows:** o zip de verificação volta ao Windows, onde são conferidos seu hash e o vínculo com o zip
   do cliente **desta** execução.
4. **Reverificação independente:** o Windows reverifica sobre o journal exportado. Os vereditos foram idênticos em
   todas as fases.
5. **Segredo e privacidade:**
   - segredo HMAC novo por execução, nunca exibido; arquivos temporários apagados (Windows: 0; telefone: 0, conferido
     pelo operador);
   - nas evidências: só impressões digitais de 16 hex e **nenhum** endereço Tailscale real.
6. **Pacote e manifesto:** consolidados com SHA-256 (seção 1).

## 12. Revisões independentes (Codex e auditoria)

| Frente | Resultado |
|---|---|
| Núcleo r1 | 7 achados (3 altos, 3 médios, 1 baixo): corrigidos |
| Núcleo r2 | 1 corrigido, 6 parciais e 1 alto novo (escopo do verificador): corrigidos |
| Auditoria independente do experimento físico (agente de IA) | READY_WITH_FIXES: 3 altos, 6 médios, 8 baixos, todos tratados |
| Experimento físico r3 → r4 (direcionada) | NOT_READY (risco de evidência enganosa) → corrigido → **READY** |
| Correção netlink r1–r3 | Fixação de pares, freshness, sinais, laços NUL: corrigidos; r3 sem achado alto novo |
| Últimas correções netlink (r4) | Veredito **NOT_READY** (achados individuais PARCIAIS; risco de concorrência condicional) → correção de concorrência |
| Correção de concorrência r1 → r2 | 1 alto (guarda da Fase 2 sem ler vereditos) → corrigido → **READY** |
| P4 complementar | **READY**: correção legítima do protocolo de medição, relatada separadamente |
| Auditoria final da documentação (Codex e agente de IA) | Codex **ACCURATE** após 4 correções numéricas; auditoria dos documentos finais por agente de IA: correções de apresentação e de transparência, nenhum erro numérico |

Resíduos aceitos e documentados:
- **Fencing de retry autorizado:** o servidor congelado não consegue cercar um retry autorizado atrasado; a opção
  ficou desligada em todas as execuções físicas.
- **Limpeza com mtime idêntico entre execuções:** não bloqueante, com um orquestrador por vez (trava no Windows).

## 13. Limitações técnicas e experimentais
- Uma execução por fase; nenhuma estatística ou intervalo de confiança.
- Ambiente de rede e cortes declarados e executados manualmente pelo operador.
- Apagões desiguais na P4 complementar (71,0 s × 55,9 s).
- A P4 complementar usou um protocolo de fim de corte diferente do da Fase 2 (corrigido e declarado antes da
  execução). As janelas da Fase 2 continuam inconclusivas.
- Cauda de latência não atribuída; caminho direto/DERP instável entre execuções.
- Checagem do endereço por bind probe, mais fraca sem netlink.
- O baseline é o padrão do SafeClient, não o cliente remoto MW05E completo.
- Resíduos aceitos: ver a seção 12.
- **Fora do escopo:** prontidão para produção; consenso distribuído físico; garantia universal exactly-once;
  agregação simultânea de largura de banda; failover automático entre provedores.

## 14. Instruções de reprodução

**Ambiente:** Windows 11 com Python 3.14 e Tailscale; Android com Termux, Python 3.14 e armazenamento autorizado;
mesma tailnet. Rode os comandos a partir de `validation/multiwan-mw06/`.

1. **Exporte a V2700 somente para leitura.** As ferramentas a esperam em `base/v2700`, que é ignorado pelo git:
   `mkdir -p base/v2700 && git -C ../.. archive v2700.0.0 | tar -x -C base/v2700`.
2. **Testes:** `python -B -m unittest tests.test_mw06_unit tests.test_mw06_review_fixes` (76 testes).
3. **Emulação local** (somente loopback; **não** é evidência física):
   `python -B tools/mw06_local_compare.py --out evidence/<novo> --outage 5`.
4. **Gerar os pacotes de campo:** `python -I -B tools/mw06_package.py` (autoteste incluso).
5. **Preparar o Termux** (uma vez): instale as dependências, transfira o pacote e rode o teste de fumaça. Ver
   `physical/OPERADOR_MW06_PT.md`, seções 2 a 4.
6. **Fase 1:** `python -I -B physical/windows/mw06_orquestrador.py --fase 1 --skip-package-send`, mais o bloco único
   do Termux (`physical/termux/BLOCO_UNICO_PT.txt`, hash fixado).
7. **P4 complementar:** `... --fase 2 --somente-p4 --skip-package-send --cut-method wifi-off --cut-seconds 30
   --post-cut 60`, com o mesmo bloco; protocolo de corte conforme a seção 8.
8. **Verificação:** automática. Independente: `python -I -B tools/mw06_verify.py --journal <journal>
   --ledger <ledger> --prefix <prefixo>`.

O procedimento físico exige dois dispositivos em provedores diferentes na mesma tailnet e um operador que execute os
cortes. Ele nunca abre porta pública: o servidor escuta apenas no endereço Tailscale do celular.
