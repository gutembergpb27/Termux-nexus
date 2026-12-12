# MW06 — lado Windows (PC na fibra) — LAB ONLY

Cliente do piloto físico MW06: `tools/mw06_physical_client.py`, executado por `physical/windows/run_client.ps1`.
Protocolo completo do operador: `physical/OPERADOR_MW06_PT.md`.

## Conteúdo do pacote

| Caminho | Papel |
|---|---|
| `tools/mw06_physical_client.py` | driver das fases P0–P6 (BASELINE = padrões do MW05E SafeClient) |
| `tools/mw06_adaptive.py`, `mw06_telemetry.py`, `mw06_faultproxy.py`, `mw06_verify.py` | camada adaptativa, telemetria, proxy de falhas (só dry run), verificador |
| `vendor/mw05e-tools-v3/*.py` | ferramentas MW05E v3 congeladas (SafeClient, segredo, manifesto) |
| `base/v2700/nexus_protocol.py`, `nexus_transport.py` | os dois módulos do V2700 que o cliente importa |
| `physical/windows/run_client.ps1` | execução física (pede o IP, prompt oculto do segredo, empacota a evidência) |
| `physical/windows/zip_evidence.py` | gera o zip da evidência com nomes compatíveis com Linux |

## Conferência do pacote

```powershell
Get-FileHash -Algorithm SHA256 .\mw06-windows-package.zip     # compare com o .sha256 e com o hash impresso
Expand-Archive .\mw06-windows-package.zip -DestinationPath .\mw06-win
python -I -B .\mw06-win\vendor\mw05e-tools-v3\mw05e_manifest.py verify .\mw06-win
```

## Execução física

```powershell
cd .\mw06-win
powershell -ExecutionPolicy Bypass -File .\physical\windows\run_client.ps1
# exemplo com parâmetros (extras do cliente numa ÚNICA string: arrays não sobrevivem a -File):
powershell -ExecutionPolicy Bypass -File .\physical\windows\run_client.ps1 -K 20 -CutSeconds 45 -CutMethod airplane -P4Order base-first -Extra "--probe-interval 0.5"
```

- Pede o **IP Tailscale do Motorola, lido no app Tailscale** (só aceita `100.64.0.0/10` ou `fd7a:115c:a1e0::/48`);
  o IP **não** é gravado em arquivo algum (a evidência registra apenas `target: remote`).
- O segredo é pedido pelo Python em **prompt oculto**; se `MW05E_SECRET` existir na sessão, o script o remove.
  O cliente **imprime a impressão digital** logo após a leitura: compare com a do servidor.
- **Preflight de autenticação:** 3 sondas de status. Sem nenhuma resposta assinada e correlacionada, o cliente aborta
  com código 3 **antes** de qualquer tarefa (segredo errado, servidor parado, IP/porta errados, Tailscale caído).
- Pede a digitação de `AUTORIZO` (equivale a `--authorized-remote-run`).
- Ao fim da P1 imprime perda e latência p50/p95. Ao fim de cada janela P4 imprime `CUT_OBSERVED` ou
  `CUT_NOT_OBSERVED` (corte não visto pelas sondas: janela **excluída** da comparação).
- Na fase P4 o programa pede que **você** corte o enlace **do telefone** duas vezes. O script **nunca** mexe na
  rede, no firewall ou no antivírus do Windows.
- Saída: `evidence\physical-<UTC>\` (nova) e, para transferência, `evidence\mw06-client-evidence-<UTC>.zip` +
  `.zip.sha256`. Fases puláveis: `-Extra "--skip-p0 --skip-p6"` etc.

## Dry run local (emulação, não é evidência física)

Com um servidor MW05E local em `127.0.0.1` (mesmo segredo nos dois processos):

```powershell
python -I -B tools\mw06_physical_client.py --dry-run-loopback --host 127.0.0.1 --port <PORTA> --out evidence\dryrun-<UTC> --k 4 --cut-seconds 4 --pre-cut 2 --post-cut 4
```

As interrupções de P4 viram *outages* do `mw06_faultproxy` e a evidência é rotulada
`LOOPBACK_EMULATION_NOT_PHYSICAL`.

## Verificação no Windows (opcional, depois de trazer `mw06-verify-<UTC>.zip` do telefone)

1. `Get-FileHash -Algorithm SHA256 .\mw06-verify-<UTC>.zip` e compare com o `.sha256`; extraia o zip.
2. `python -I -B vendor\mw05e-tools-v3\mw05e_manifest.py verify <pasta extraída>`
3. Compare `client-binding\ledgers.sha256` com `Get-FileHash` dos ledgers locais (vínculo com esta execução).
4. Rode o verificador também no PC:

```powershell
$run = Get-Content evidence\physical-<UTC>\RUN_INFO.json | ConvertFrom-Json
python -I -B tools\mw06_verify.py --journal <pasta extraída>\server\journal.jsonl --ledger evidence\physical-<UTC>\client-state\ledger.jsonl --prefix $run.task_id_prefixes.adap
python -I -B tools\mw06_verify.py --journal <pasta extraída>\server\journal.jsonl --ledger evidence\physical-<UTC>\client-state-baseline\ledger.jsonl --prefix $run.task_id_prefixes.base
```
