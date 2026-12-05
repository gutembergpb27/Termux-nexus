# Nexus Runtime Platform v2700.0.0: final reference release (limited operational scope)

> **Final release of the V2700 line**, closing `v2700.0.0-rc1` and `v2700.0.0-rc2`.
> **Operational scope:** one Windows host, loopback (127.0.0.1) only, Python 3.14.
> **Not a production certification:** there has been no external audit and no independent reproduction.
> License: MIT, including the six original consensus engine modules (see `NOTICE.md` in the asset).

## What is new since v2700.0.0-rc2

These changes are **purely additive**: no existing module changed, and no existing module imports the new ones. This release adds the first integrated **consensus-authorized execution path**:

| Capability | Evidence |
|---|---|
| Majority consensus between 3 independent processes over loopback TCP. Raft-style engine with two commit-safety fixes | Leader elected; grant committed on every node |
| Execution authority certified by quorum: `EXECUTION_GRANT` committed by majority and signed with Ed25519 by the nodes | Grant signed by NO-A, NO-B and NO-C; certificate verified |
| Operational fencing by token | A stale token is rejected after a newer grant (`FenceRejected: unknown, stale or revoked token`). The handler does not run and nothing is written |
| Protected worker | `data_transform square [2,3,5]` → `[4,9,25]`, run exactly once. Effect and completion are written atomically |
| Fail-closed recovery | Leader hard-killed and all nodes restarted. The unproven commit index is limited, and replaying the task does not re-run it. A new grant in a higher term executes `[7,11]` → `[49,121]` |
| Authenticated peers | Pairwise HMAC, durable anti-replay, Ed25519-signed cluster manifest |
| Clean shutdown | Processes exited, ports closed, no key material on disk |

**Code:**
- 11 modules in `nexus/compute/`;
- integration tests, the original engine and its installer in `validation/consensus-lab/`;
- a new regression workflow, `.github/workflows/consensus-lab.yml`.

## Validation (2026-12-04, Windows 11, Python 3.14.6, cryptography 51.0.0)

| Run | Result |
|---|---|
| Integrated flow A–H (startup, election, grant, execution, confirmation, persistence, recovery, shutdown) | **PASS 7/7**, in 3 runs: two in the lab and one from the relocated package |
| 40 integration tests from the public asset | **40 passed**, 0 failed |
| 40 integration tests from the repository layout (`validation/consensus-lab/tests`) | **40 passed**, 0 failed |
| Asset integrity | `MANIFEST.sha256`: 208/208, checked in the directory and in the extracted zip |

These runs are functional demonstrations. They do not support any claim about reliability rates.

## Stability, maturity, security, rights, certification

| Dimension | Status |
|---|---|
| Functional stability | **Demonstrated within the stated scope** |
| Technology maturity | Laboratory-validated reference implementation; the entry point is the scripted reference flow, not a workload service |
| Operational security | Suitable for **a single trusted host only**. The channel is authenticated but not encrypted, and the launcher holds all node keys. **Do not expose it to a network** |
| Distribution rights | MIT. The holder declared rights over the six engine modules on 2026-12-04 |
| Production certification | **None** |

## Out of scope (future requirements R1–R16)

- Multiple machines and real networks or partitions.
- Channel encryption and independent per-node key custody.
- Worker (`holder`) authentication.
- Fencing of external side effects; exactly-once beyond the effects database.
- Automatic token revocation on silent quorum loss; offline rollback protection.
- Task replication (only the grant goes through consensus) and a distributed sink.
- A configurable engine path (it is fixed at `C:\Nexus-v31-auditoria`).
- Byzantine faults, membership changes, formal proof, physical durability and performance.

## Assets

| File | SHA-256 |
|---|---|
| `Nexus-V2700.0.0-reference.zip` (378 392 bytes) | `eaedf2ac2ba859dfb802657cc172229d7a8c5735f8e9d03eac05d53ac57ee0df` |
| `Nexus-V2700.0.0-reference.sha256` | `c1d5d672df5751ac54a0482c142ff5c6e14ff649199f1ec1ef4f81558e87f30a` |

Internal manifest: `MANIFEST.sha256` = `a0072f096f0ee2e51d82ee071f1bd241c2f93aa7a78bb4b74078619a4983c1b4`.

The zip contains:
- the code, the 40 tests and the original engine;
- the one-command runner (`bin\executar.ps1`);
- the technical evidence and the documentation (`README.md` in English; `LEIAME.md` and the reports in Portuguese).

Private agent-session logs were excluded; see `PACOTE_PUBLICO.md`.

## Quick start (Windows, PowerShell, Python 3.14)

```powershell
Expand-Archive Nexus-V2700.0.0-reference.zip .
cd Nexus-V2700.0.0-reference
py -3.14 bin\verify_manifest.py
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe bin\install_engine.py
.\bin\executar.ps1          # exit code 0 = PASS
```

---

## Português

# Nexus Runtime Platform v2700.0.0: versão final de referência (escopo operacional delimitado)

> **Versão final da linha V2700**, que encerra `v2700.0.0-rc1` e `v2700.0.0-rc2`.
> **Escopo operacional:** um host Windows, somente loopback (127.0.0.1), Python 3.14.
> **Não é certificação de produção:** não houve auditoria externa nem reprodução independente.
> Licença: MIT, incluindo os seis módulos originais do motor de consenso (veja `NOTICE.md` no asset).

## O que há de novo desde a v2700.0.0-rc2

As mudanças são **puramente aditivas**: nenhum módulo existente foi alterado, e nenhum deles importa os novos. Esta versão acrescenta o primeiro **caminho integrado de execução autorizada por consenso**:

| Capacidade | Evidência |
|---|---|
| Consenso por maioria entre 3 processos independentes, por TCP em loopback. Motor no estilo Raft, com duas correções de segurança de commit | Líder eleito; grant confirmado em todos os nós |
| Autoridade de execução certificada por quorum: `EXECUTION_GRANT` confirmado por maioria e assinado com Ed25519 pelos nós | Grant assinado por NO-A, NO-B e NO-C; certificado verificado |
| Fencing operacional por token | Token antigo recusado após um grant mais novo (`FenceRejected: unknown, stale or revoked token`). O handler não executa e nada é gravado |
| Worker protegido | `data_transform square [2,3,5]` → `[4,9,25]`, executado exatamente uma vez. Efeito e conclusão gravados atomicamente |
| Recuperação fail-closed | Líder morto à força e todos os nós reiniciados. O commit não comprovado é limitado, e o replay não reexecuta a tarefa. Um novo grant num termo maior executa `[7,11]` → `[49,121]` |
| Pares autenticados | HMAC por par, anti-replay durável e manifesto do cluster assinado com Ed25519 |
| Encerramento correto | Processos encerrados, portas fechadas, nenhuma chave em disco |

**Código:**
- 11 módulos em `nexus/compute/`;
- testes integrados, motor original e instalador em `validation/consensus-lab/`;
- novo workflow de regressão, `.github/workflows/consensus-lab.yml`.

## Validação (2026-12-04, Windows 11, Python 3.14.6, cryptography 51.0.0)

| Execução | Resultado |
|---|---|
| Fluxo integrado A–H (inicialização, eleição, grant, execução, confirmação, persistência, recuperação, encerramento) | **PASS 7/7**, em 3 execuções: duas no laboratório e uma a partir do pacote relocado |
| 40 testes integrados a partir do asset público | **40 aprovados**, 0 falhas |
| 40 testes integrados no layout do repositório (`validation/consensus-lab/tests`) | **40 aprovados**, 0 falhas |
| Integridade do asset | `MANIFEST.sha256`: 208/208, conferido no diretório e no zip extraído |

Essas execuções são demonstrações funcionais. Não sustentam nenhuma afirmação sobre taxas de confiabilidade.

## Estabilidade, maturidade, segurança, direitos e certificação

| Dimensão | Situação |
|---|---|
| Estabilidade funcional | **Demonstrada dentro do escopo declarado** |
| Maturidade tecnológica | Implementação de referência validada em laboratório. A entrada é o fluxo de referência roteirizado, não um serviço para cargas de trabalho |
| Segurança operacional | Adequada **somente para um host confiável**. O canal é autenticado, mas não cifrado, e o lançador detém as chaves dos nós. **Não expor em rede** |
| Direitos de distribuição | MIT. O titular declarou os direitos sobre os seis módulos do motor em 2026-12-04 |
| Certificação de produção | **Nenhuma** |

## Fora do escopo (requisitos futuros R1 a R16)

- Várias máquinas e rede ou partições reais.
- Cifra do canal e custódia independente de chaves por nó.
- Autenticação do worker (`holder`).
- Fencing de efeitos externos; exatamente-uma-vez além do banco de efeitos.
- Revogação automática de token por perda silenciosa de quorum; proteção contra rollback offline.
- Replicação da tarefa (só o grant passa pelo consenso) e sink distribuído.
- Caminho configurável do motor (hoje é fixo em `C:\Nexus-v31-auditoria`).
- Falhas bizantinas, mudança de membros, prova formal, durabilidade física e desempenho.

## Arquivos

| Arquivo | SHA-256 |
|---|---|
| `Nexus-V2700.0.0-reference.zip` (378 392 bytes) | `eaedf2ac2ba859dfb802657cc172229d7a8c5735f8e9d03eac05d53ac57ee0df` |
| `Nexus-V2700.0.0-reference.sha256` | `c1d5d672df5751ac54a0482c142ff5c6e14ff649199f1ec1ef4f81558e87f30a` |

Manifesto interno: `MANIFEST.sha256` = `a0072f096f0ee2e51d82ee071f1bd241c2f93aa7a78bb4b74078619a4983c1b4`.

O zip contém:
- o código, os 40 testes e o motor original;
- o executor de um comando (`bin\executar.ps1`);
- as evidências técnicas e a documentação (`LEIAME.md` e relatórios em português; `README.md` em inglês).

Os logs privados de sessões de agentes foram excluídos; veja `PACOTE_PUBLICO.md`.

## Início rápido (Windows, PowerShell, Python 3.14)

```powershell
Expand-Archive Nexus-V2700.0.0-reference.zip .
cd Nexus-V2700.0.0-reference
py -3.14 bin\verify_manifest.py
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe bin\install_engine.py
.\bin\executar.ps1          # código 0 = PASS
```
