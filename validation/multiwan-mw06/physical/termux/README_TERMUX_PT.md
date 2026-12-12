# MW06 — lado Termux (Motorola Edge 40 Neo, Starlink) — LAB ONLY

Este pacote roda o **servidor MW05E tools v3 sem nenhuma alteração** (`vendor/mw05e-tools-v3/mw05e_server.py`)
sobre o **conjunto mínimo** de arquivos do V2700 que ele importa (`base/v2700/...`, caminhos relativos
preservados), mais o verificador `tools/mw06_verify.py`. Nada aqui altera o runtime do Nexus.

Protocolo completo do operador: `physical/OPERADOR_MW06_PT.md`.

## Conteúdo

| Caminho | Papel |
|---|---|
| `vendor/mw05e-tools-v3/*.py` | ferramentas MW05E v3 congeladas (servidor, segredo, manifesto) |
| `base/v2700/...` | somente os módulos do V2700 que o servidor importa (lista derivada por importação real) |
| `tools/mw06_verify.py` | verificador de efeitos duplicados (journal × ledger) |
| `physical/termux/smoke_test.py` | teste de fumaça do servidor em `127.0.0.1` no próprio telefone |
| `physical/termux/run_server.sh` | inicia o servidor com `--bind <IP Tailscale>` (`new` / `resume`) |
| `physical/termux/run_verify.sh` | verifica o journal contra o ledger copiado do Windows |
| `SHA256SUMS` | manifesto do pacote (conferido com `mw05e_manifest.py verify`) |

## Pré-requisitos (uma vez)

```bash
pkg update && pkg install python unzip coreutils iproute2   # nenhuma biblioteca de terceiros é necessária
termux-setup-storage        # aceite a permissão: cria ~/storage/downloads (pasta Download do Android)
```

`iproute2` fornece `ip`, usado para confirmar que o endereço de bind está numa interface `tun*` (VPN do Tailscale).

## 1. Chegada do pacote (conferência SHA-256)

Copie `mw06-termux-package.zip` **e** `mw06-termux-package.zip.sha256` para a pasta Download do telefone.

```bash
mkdir -p ~/mw06 && cd ~/mw06
cp ~/storage/downloads/mw06-termux-package.zip* .
sha256sum -c mw06-termux-package.zip.sha256          # deve imprimir: OK
# compare também o hash impresso com o hash que o Windows mostrou (mw06_package.py)
unzip -q mw06-termux-package.zip -d pkg
python -I -B pkg/vendor/mw05e-tools-v3/mw05e_manifest.py verify pkg   # listed=N mismatched=[] ... unlisted=[]
```

Sempre use `python -I -B` dentro de `pkg/`: `-B` impede a criação de `__pycache__`, que faria o manifesto acusar
arquivos não listados.

## 2. Teste de fumaça (loopback, no telefone)

```bash
python -I -B ~/mw06/pkg/physical/termux/smoke_test.py          # deve terminar com: SMOKE PASS
```

Sobe o servidor extraído em `127.0.0.1` com estado temporário e um segredo descartável (nunca exibido), envia uma
sonda, um echo e duas multiplicações de matriz e mede o tempo da matriz 150×150 neste telefone. Nada é exposto na
rede; o servidor é encerrado e o estado temporário apagado.

## 3. Iniciar o servidor

```bash
bash ~/mw06/pkg/physical/termux/run_server.sh new          # 1º início de um NOVO experimento
bash ~/mw06/pkg/physical/termux/run_server.sh resume       # reinício DENTRO do mesmo experimento
```

- O IP pedido é o **IP Tailscale deste telefone, lido somente no app Tailscale** (não use `ip addr` para escolher:
  `100.64.0.0/10` também é a faixa CGNAT de operadoras/Starlink).
- O script recusa endereço fora de `100.64.0.0/10` / `fd7a:115c:a1e0::/48` **e** endereço que não esteja numa
  interface `tun*`; o servidor recusa `0.0.0.0`/`::`. **Nada é exposto publicamente.**
- O segredo HMAC é digitado no **prompt oculto** do servidor. Confira a impressão digital com a do Windows.
- `new` cria `~/mw06-runs/exp-<UTC>/` (estado + evidências deste experimento) e grava o caminho em
  `~/mw06-runs/CURRENT`; `resume` reutiliza esse diretório. Cada início grava um arquivo **novo**
  `evidence/server-<UTC>.jsonl`. Para escolher o diretório: `MW06_RUNROOT=... bash run_server.sh new`.
- `termux-wake-lock` é ativado durante a execução e liberado quando o servidor para.
- Para parar: `Ctrl+C`.

## 4. Verificação no telefone (após a execução)

1. Pare o servidor (`Ctrl+C`). O script de verificação **recusa** rodar com o servidor ativo.
2. Copie do Windows `mw06-client-evidence-<UTC>.zip` **e** `.zip.sha256` para a pasta Download.
3. Rode:

```bash
cd ~/mw06
cp ~/storage/downloads/mw06-client-evidence-*.zip* .
bash pkg/physical/termux/run_verify.sh mw06-client-evidence-<UTC>.zip
```

O script: (0) confere que o servidor parou; (1) `sha256sum -c` do zip recebido; (2) `mw05e_manifest.py verify`
da evidência do cliente; (3) grava em `client-binding/` o `.sha256` do zip, o `RUN_INFO.json`, o `SHA256SUMS` do
cliente e os sha256 dos dois ledgers (vínculo verificação ↔ evidência); (4) copia o journal e os
`server-*.jsonl` do experimento; (5) roda `mw06_verify.py` para o ledger ADAPTATIVO e o BASELINE (prefixos de
`RUN_INFO.json`); (6) grava `SHA256SUMS`; (7) copia `mw06-verify-<UTC>.zip` (+ `.sha256`) para a pasta Download,
de onde o PC consegue buscá-lo.

Vereditos possíveis: `NO_DUPLICATE_EFFECTS_PASS`, `PASS_WITH_DECLARED_REPEATS`, `FAIL`,
`INCONCLUSIVE_NO_LEDGER`, `INCONCLUSIVE_TORN_JOURNAL_TAIL`, `FAIL_CLOSED_MALFORMED_EVIDENCE`. Saída 0 somente para
os dois PASS. Observe também `executed_but_not_confirmed_by_client` (tarefas que o servidor concluiu mas o cliente
não confirmou — esperado no BASELINE após cortes).

## 5. O que levar de volta ao Windows

- `Download/mw06-verify-<UTC>.zip` + `.zip.sha256` (journal, `server-*.jsonl`, vereditos, `client-binding/`, `SHA256SUMS`)
- a saída de terminal do `run_verify.sh` e do `smoke_test.py` (texto/foto); os caminhos aparecem abreviados com `~`

Nunca copie o segredo, nunca anote IPs nos arquivos de evidência.
