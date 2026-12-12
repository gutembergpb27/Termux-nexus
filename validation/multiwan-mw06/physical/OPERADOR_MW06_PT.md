# Nexus V2800 — MW06 "Adaptive Multi-WAN" — Protocolo do operador (piloto físico, experimental)

**Dispositivos:** PC Windows em conexão declarada como fibra (**cliente**) · Motorola Edge 40 Neo com
Android/Termux em conexão declarada como Starlink (**servidor**) · rede overlay Tailscale.

**Objetivo:** comparar, no mesmo enlace real, o **BASELINE** — os **padrões do MW05E SafeClient** (timeout fixo de
10 s, um envio, em `UNKNOWN` resolução por status 20 × 0,5 s) — com o **ADAPTATIVO** (MW06: timeout RFC 6298,
back-off com jitter, ledger no cliente e reconciliação pelo mesmo `task_id`) sob interrupções do enlace do telefone,
e verificar no journal do servidor que nenhuma tarefa foi executada mais de uma vez.

> Laboratório apenas. O servidor é o MW05E tools v3 **inalterado**; nada altera o runtime do Nexus.
> Nunca escreva segredo, IP ou caminho de dispositivo em arquivos, chats ou documentos.

---

## 0. Regras de segurança (valem para todo o protocolo)

1. O servidor escuta **somente** no IP Tailscale do telefone (`run_server.sh` exige faixa Tailscale **e** interface
   `tun*`; o servidor recusa `0.0.0.0`/`::`). Não abra portas no roteador, não use Funnel/Serve.
2. Segredo HMAC **novo** para este experimento; digitado apenas em prompts ocultos; descartado no final.
3. A fibra do Windows **nunca** é cortada; firewall e antivírus **não** são alterados.
4. Os cortes são feitos **somente no lado do telefone** e **somente quando o programa pedir**.
5. Cada execução usa pasta de saída nova; cada experimento usa diretório de estado novo no telefone.

---

## 1. Preparação (Windows)

1. Gere os pacotes (na pasta do projeto):

   ```powershell
   python -I -B tools\mw06_package.py
   ```

   Anote os dois SHA-256 impressos. O comando também faz um autoteste: extrai o pacote Termux numa pasta
   temporária, sobe o servidor extraído em `127.0.0.1` e roda o `smoke_test.py` extraído (deve imprimir `PASS`).
2. Confira que o Tailscale está conectado nos dois aparelhos.
3. Declare o ambiente (opcional, sem IPs): `$env:MW05E_WAN_DECLARATION = "PC fibra; Motorola Wi-Fi Starlink"`.

## 2. Preparação do Termux (uma vez)

```bash
pkg update && pkg install python unzip coreutils iproute2
termux-setup-storage          # aceite a permissão; cria ~/storage/downloads (pasta Download do Android)
```

## 3. Transferência do pacote (com conferência na chegada)

1. Copie `physical\dist\mw06-termux-package.zip` **e** `mw06-termux-package.zip.sha256` para a pasta Download do
   telefone (cabo USB, ou Taildrop: `tailscale file cp <arquivo> <nome-do-motorola>:`, recebido pelo app Tailscale).
2. No Termux:

   ```bash
   mkdir -p ~/mw06 && cd ~/mw06
   cp ~/storage/downloads/mw06-termux-package.zip* .
   sha256sum -c mw06-termux-package.zip.sha256           # OK
   sha256sum mw06-termux-package.zip                     # compare com o hash anotado no passo 1
   unzip -q mw06-termux-package.zip -d pkg
   python -I -B pkg/vendor/mw05e-tools-v3/mw05e_manifest.py verify pkg   # mismatched=[] missing=[] unlisted=[]
   ```

   Qualquer divergência: **pare** e gere/transfira de novo.
3. No Windows, use a pasta do projeto ou confira `mw06-windows-package.zip` (ver `physical/windows/README_WINDOWS_PT.md`).

## 4. Teste de fumaça do servidor no telefone (loopback)

```bash
python -I -B ~/mw06/pkg/physical/termux/smoke_test.py           # deve terminar com: SMOKE PASS
```

Ele sobe o servidor em `127.0.0.1` (estado temporário, segredo descartável nunca exibido), envia sonda, echo e
matrizes e mostra quanto a matriz 150×150 leva **neste telefone**. Se levar menos de ~0,5 s, use `-CrashMatrixN`
maior (≤ 300) no Windows para que a P5 encontre tarefas em voo.

## 5. Segredo novo e impressões digitais

Agora que os dois lados têm as ferramentas, gere o segredo em **um** dos lados (ex.: Windows):

```powershell
python -I -B vendor\mw05e-tools-v3\mw05e_secret.py new
```

O segredo aparece **uma única vez**, junto com o `fingerprint`. Não copie para arquivo, chat ou área de
transferência compartilhada; digite-o manualmente nos prompts ocultos. Para conferir em cada lado:

```bash
python -I -B ~/mw06/pkg/vendor/mw05e-tools-v3/mw05e_secret.py fingerprint     # Termux
```
```powershell
python -I -B vendor\mw05e-tools-v3\mw05e_secret.py fingerprint                 # Windows
```

Os dois fingerprints (16 hex) **têm de ser iguais**. Servidor e cliente também os imprimem ao iniciar.
Segredos de experimentos anteriores (MW03/MW04C/MW05E) **não** podem ser reutilizados.

## 6. Iniciar o servidor (Termux)

```bash
bash ~/mw06/pkg/physical/termux/run_server.sh new        # novo experimento: ~/mw06-runs/exp-<UTC>/
```

- Digite o **IP Tailscale do telefone, copiado do app Tailscale** (não de `ip addr`: `100.64.0.0/10` também é
  CGNAT da operadora/Starlink). O script confere que ele está numa interface `tun*`.
- Digite o segredo no prompt oculto. O servidor imprime `PORT 47006` e o fingerprint.
- Deixe o Termux em primeiro plano (o script ativa `termux-wake-lock` e o libera ao parar).
- Se precisar reiniciar o servidor **no mesmo experimento**: `bash .../run_server.sh resume`.

## 7. Executar o cliente (Windows)

```powershell
powershell -ExecutionPolicy Bypass -File .\physical\windows\run_client.ps1 -K 10 -CutSeconds 30 -CutMethod airplane
```

1. Digite o IP Tailscale do Motorola (do app Tailscale; não é gravado).
2. Digite o segredo no prompt oculto; o cliente **imprime o fingerprint**: tem de ser igual ao do servidor.
3. Digite `AUTORIZO`.
4. **Preflight:** 3 sondas autenticadas. Se nenhuma for verificada, o cliente para (código 3) sem executar nada —
   confira fingerprint, servidor, IP e Tailscale e rode de novo.
5. Fases automáticas: **P0** retrato do caminho Tailscale (status passivo + `tailscale ping`/`netcheck`, que são
   **ativos**) → **P1** telemetria de base (perda e p50 aparecem no console) → **P2** tarefas BASELINE
   (`mw06-<run>-base-…`) → **P3** tarefas ADAPTATIVAS (`mw06-<run>-adap-…`).
6. **P4 — interrupção controlada** (seção 8).
7. **P5 — queda do cliente:** o programa inicia tarefas adaptativas num **processo filho**, mata-o, reabre o ledger e
   chama `reconcile()` com os **mesmos** `task_id`; registra, por tarefa, a primeira classe de status
   (`server_had_task_at_reconcile`: se o servidor já tinha a tarefa **quando a reconciliação consultou**, o que não
   prova o estado no instante exato da queda). Nenhuma ação sua é necessária.
8. **P6** novo retrato do caminho Tailscale, resumo e `SHA256SUMS`.

Ao final o script mostra `evidence\physical-<UTC>` e o zip de transferência com seu SHA-256.

## 8. Procedimento exato de interrupção (P4)

São **dois cortes** do mesmo tipo e duração: um durante o BASELINE e outro durante o ADAPTATIVO. A ordem
(`-P4Order base-first` ou `adap-first`) fica registrada; para comparar de forma justa, repita o experimento com a
ordem invertida em outra execução. Em cada janela as tarefas seguem uma **agenda fixa** (uma a cada `--p4-pace` s,
independente de as anteriores terem terminado). A comparação só é marcada `comparable: true` se os dois cortes
forem observados **e** as duas janelas lançarem o mesmo número de slots sem nenhum descartado; caso contrário, os
números são apenas descritivos. Um corte só é "observado" se as sondas falharem **por rede** durante ele e o
caminho autenticado funcionar antes e depois.

Escolha **um** método e use-o nos dois cortes (fica registrado como `cut_method`, declarado pelo operador):

| Método (`-CutMethod`) | Ação no Motorola | Observação |
|---|---|---|
| `airplane` (recomendado) | Ativar o **modo avião** | **Confira que o ícone do Wi-Fi apagou**: o Android pode manter o Wi-Fi ligado no modo avião (se lembrou dessa escolha). Se continuar aceso, desligue o Wi-Fi também |
| `starlink-wan` | Desconectar o cabo WAN/antena do roteador Starlink (o Wi-Fi local continua) | Corta a internet, não o Wi-Fi |
| `wifi-off` | Desligar só o Wi-Fi (com dados móveis **desligados**) | Garanta que o telefone não caia para 4G/5G |

Para cada corte o programa conduz assim:

1. Mostra `P4 [base|adap] corte i/2` → pressione **ENTER**: sondas e tarefas começam.
2. Após `--pre-cut` s (padrão 15 s) aparece `CORTE AGORA` → **corte o enlace do telefone**, confira o ícone do
   Wi-Fi e pressione ENTER **imediatamente depois** (início declarado, `source: operator_confirmed`).
3. O programa conta `--cut-seconds` (padrão 30 s). **Não restaure antes.**
4. Aparece `RESTAURE AGORA` → **restaure o enlace** e pressione ENTER logo após restaurar.
5. O tráfego continua por `--post-cut` s (padrão 30 s); tarefas em andamento terminam ou são resolvidas.
6. O programa imprime `CUT_OBSERVED` (nenhuma sonda entregue durante o corte declarado) ou `CUT_NOT_OBSERVED`.
   Uma janela `CUT_NOT_OBSERVED` **fica fora da comparação** (o corte não aconteceu de fato no caminho medido);
   anote o motivo provável e, se quiser, repita a execução.

Os limites do apagão são **medidos pelas sondas** (última entrega antes / primeira depois), e cada tarefa é
classificada como antes / sobreposta / depois desse apagão medido.

Não feche o Termux nem pare o servidor durante o P4. Se o Android matar o Termux, anote o horário e reporte —
esse evento **não** é o experimento planejado.

## 9. Levar o ledger ao telefone e verificar (Termux)

1. Pare o servidor (`Ctrl+C`). O `run_verify.sh` **recusa** rodar com o servidor ativo.
2. Copie `evidence\mw06-client-evidence-<UTC>.zip` **e** `.zip.sha256` do Windows para a pasta Download do telefone.
3. No Termux:

   ```bash
   cd ~/mw06 && cp ~/storage/downloads/mw06-client-evidence-*.zip* .
   bash pkg/physical/termux/run_verify.sh mw06-client-evidence-<UTC>.zip
   ```

   O script confere o SHA-256 na chegada e o manifesto do cliente, grava o vínculo com a evidência do cliente
   (`client-binding/`: `.sha256` do zip, `RUN_INFO.json`, sha256 dos ledgers), copia journal e `server-*.jsonl`,
   roda `mw06_verify.py` para os ledgers ADAPTATIVO e BASELINE, grava `SHA256SUMS` e **copia
   `mw06-verify-<UTC>.zip` (+ `.sha256`) para a pasta Download** (a home do Termux não é visível pelo PC).
4. Traga `mw06-verify-<UTC>.zip` + `.sha256` ao Windows e confira (ver README Windows).

Vereditos: `NO_DUPLICATE_EFFECTS_PASS`, `PASS_WITH_DECLARED_REPEATS`, `FAIL`, `INCONCLUSIVE_NO_LEDGER`,
`INCONCLUSIVE_TORN_JOURNAL_TAIL`, `FAIL_CLOSED_MALFORMED_EVIDENCE` (só os dois PASS dão saída 0).
`executed_but_not_confirmed_by_client` conta tarefas concluídas no servidor que o cliente não confirmou.

## 10. Evidências a trazer

| Origem | Item |
|---|---|
| Windows | `evidence\physical-<UTC>\` completa (`client.jsonl`, `child-p5.jsonl`, `client-state\`, `client-state-baseline\`, `RUN_INFO.json`, `SHA256SUMS`) e o zip + `.sha256` |
| Windows | saída de console do `run_client.ps1` (fingerprint, preflight, P1, `CUT_OBSERVED`/`CUT_NOT_OBSERVED`, P5, hash do manifesto) |
| Termux | `Download/mw06-verify-<UTC>.zip` + `.sha256` (journal, `server-*.jsonl`, vereditos, `client-binding/`, `SHA256SUMS`) |
| Termux | saída de terminal do `smoke_test.py` e do `run_verify.sh` (vereditos e hashes; caminhos abreviados com `~`) |
| Operador | declaração: método de corte, se o ícone do Wi-Fi apagou, se Wi-Fi Starlink/Tailscale voltou sozinho, anomalias |

Não traga: segredo, IPs, capturas de tela do app Tailscale com endereços, caminhos completos de dispositivos.

## 11. O que este experimento pode e não pode provar

**Pode sustentar (dentro dos limites definidos):**

- Que, **neste enlace e nesta execução**, o journal do servidor não registra execução duplicada para os `task_id`
  do prefixo da execução (veredito do `mw06_verify.py`: D1/D2/L1/L2), tanto no BASELINE quanto no ADAPTATIVO.
  A preservação dos `task_id` após a queda do cliente (P5) é julgada por esses checks (sem execução órfã nem
  duplicada), não por uma afirmação do cliente.
- Que o cliente adaptativo resolveu as tarefas abertas após a queda consultando o status antes de qualquer
  reenvio, e se o servidor já tinha cada tarefa no momento da reconciliação (`server_had_task_at_reconcile`; não
  prova o estado no instante da queda).
- Uma comparação **descritiva** entre BASELINE e ADAPTATIVO no mesmo enlace, **apenas para cortes observados**:
  classes finais (`CONFIRMED`, `NOT_RECEIVED`, `UNKNOWN_UNRESOLVED`, `UNRESOLVED`…) por tarefa da agenda fixa
  antes / sobreposta / depois do apagão medido, trocas por tarefa, tempo até a resolução, e telemetria (latência,
  variação de RTT, perda, disponibilidade por janelas) antes/durante/depois de cada corte.

**Não pode provar:**

- **Consenso**, eleição, fencing, commit distribuído ou tolerância geral a partições: há **um** servidor.
- **Execução exatamente uma vez certificada**: o verificador checa o journal desta execução; não é prova formal
  nem cobre falhas de disco, relógio ou do próprio servidor fora do que foi exercitado.
- **Características de rede**: "fibra" e "Starlink" são **declaradas pelo operador**, assim como o método e os
  instantes dos cortes (confirmados por ENTER, não medidos no rádio). O apagão é **medido** apenas como visto pelas
  sondas autenticadas na camada de aplicação (resolução = intervalo entre sondas).
- **Direto vs DERP**: o caminho é medido **somente** pelo CLI do Tailscale (`status --json`, `ping`, `netcheck`)
  em P0 e P6; não há classificação por mensagem. `tailscale ping` é ativo e pode ele mesmo provocar a troca para
  caminho direto.
- **Generalização estatística**: poucas tarefas, poucos cortes, uma execução. Diferenças entre comportamentos
  podem refletir a ordem dos cortes ou variação do Starlink; repita com ordem invertida antes de concluir.
- Que o BASELINE represente "o cliente MW05E original" em todos os aspectos: ele usa os **padrões do MW05E
  SafeClient**, sem os blocos e pausas específicos do `mw05e_remote_client.py`.
- Um **dry run loopback** (`--dry-run-loopback`) é emulação local com `mw06_faultproxy`; **não** é evidência física.
