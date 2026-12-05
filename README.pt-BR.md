<p align="center"><img src="assets/brand/nexus-v2700-banner.svg" alt="Nexus Runtime Platform V2700 — Da visão à engenharia. Da engenharia à evidência." width="100%"></p>

<p align="center"><a href="README.md">English</a> · <strong>Português (Brasil)</strong></p>

<p align="center">
  <a href="https://github.com/gutembergpb27/Termux-nexus/actions/workflows/ci.yml"><img src="https://github.com/gutembergpb27/Termux-nexus/actions/workflows/ci.yml/badge.svg" alt="Nexus Runtime CI"></a>
  <a href="https://github.com/gutembergpb27/Termux-nexus/releases"><img src="https://img.shields.io/github/v/release/gutembergpb27/Termux-nexus?include_prereleases&label=release" alt="Release (incluindo pré-releases)"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/gutembergpb27/Termux-nexus" alt="Licença"></a>
  <img src="https://img.shields.io/badge/python-3.14%20%7C%20CI-3776ab" alt="Python 3.14 na CI">
  <a href="https://github.com/gutembergpb27/Termux-nexus/actions/runs/45092228724"><img src="https://img.shields.io/badge/tests-1103%20passed%20%C2%B7%201%20xfailed%20%40%20d783a86-16a34a" alt="Testes: 1103 aprovados, 1 xfailed em d783a86"></a>
</p>

<p align="center">
  <a href="#visão-geral">Visão geral</a> ·
  <a href="#status-em-resumo">Status</a> ·
  <a href="#capacidades-e-limitações">Capacidades</a> ·
  <a href="#arquitetura">Arquitetura</a> ·
  <a href="#linha-do-tempo-dos-marcos">Linha do tempo</a> ·
  <a href="#validação-e-evidências">Evidências</a> ·
  <a href="#instalação-uso-e-testes">Início rápido</a> ·
  <a href="#documentação-e-próximos-objetivos">Documentação</a>
</p>

---

## Visão geral

Nexus Runtime Platform é um **runtime distribuído experimental** para pesquisa
e validação de infraestrutura computacional resiliente. Ele combina
gerenciamento do ciclo de vida do runtime, mensagens de computação e liveness
autenticadas por HMAC (o caminho de sincronização legado, sem autenticação,
está desativado), persistência encadeada por hash, um pipeline de tarefas de
computação, diagnóstico e observabilidade em uma base de código Python
modular.

O projeto segue uma ideia: **From vision to engineering. From engineering
to evidence.** (*Da visão à engenharia. Da engenharia à evidência.*) Ele é
desenvolvido com **evidência em primeiro lugar**. Uma capacidade só é descrita
como implementada quando código, testes e evidências registradas a sustentam,
e toda lacuna conhecida é declarada explicitamente.

---

<!-- NEXUS_R55_MILESTONE_BEGIN -->
## Recovery R5.5 — marco de verificação experimental (29/11/2026)

**Da implementação às evidências. Das evidências à verificação.**

Revisões independentes em modo somente leitura de um **laboratório Windows separado** examinaram o candidato experimental r10, a integridade de código registrada e correções específicas U7/I9 no harness de validação. As DN01/DN02 também documentaram um conflito de critérios de aceitação G4/U10b/I10 e um possível problema de precedência de veredictos que exigem investigação. São **achados experimentais locais fornecidos pelo responsável**, não novas capacidades da `main` nem uma certificação de segurança em produção.

A implementação r10 e as evidências brutas **não fazem parte desta atualização pública**. Permanecem pendentes a aprovação normativa formal, G8.9, controles obrigatórios e a campanha G9 completa. Consulte o [relatório de verificação experimental](docs/NEXUS_V2700_R55_VERIFICACAO_EXPERIMENTAL_PT.md) e a [versão em inglês](docs/NEXUS_V2700_R55_EXPERIMENTAL_VERIFICATION_EN.md).

---
<!-- NEXUS_R55_MILESTONE_END -->
## Status em resumo

Estado da `main` em `d783a86` (23/11/2026).

| Área | Estado atual |
|---|---|
| Natureza | Runtime experimental de pesquisa. **Não é software de produção.** |
| Consenso | **Nenhum.** Não há termo de eleição, voto, fencing de líder nem commit por maioria. |
| Modo de cluster | **Fail-closed por padrão** (W08-B, PR #104). Escritas locais exigem `NEXUS_CLUSTER_MODE=single` explícito. Sem modo de cluster, escritas, sincronização entre nós e promoção ficam bloqueadas. O modo distribuído nunca escreve, e uma configuração inválida impede a inicialização. Veja o [guia de migração](docs/NEXUS_V2700_W08B_CLUSTER_MODE_MIGRATION.md). |
| CI na `main` | **1.103 aprovados, 1 xfailed** nos três checks obrigatórios ([execução 45092228724](https://github.com/gutembergpb27/Termux-nexus/actions/runs/45092228724)). |
| Releases | Versão final de referência [`v2700.0.0`](https://github.com/gutembergpb27/Termux-nexus/releases/tag/v2700.0.0), com **escopo operacional delimitado**: um host Windows, somente loopback. Encerra a linha V2700 (`rc1`, `rc2`) e acrescenta o caminho de execução autorizado por consenso; veja as [notas de release](RELEASE_NOTES_v2700.0.0.md). As evidências publicadas sustentam os contratos e cenários documentados; não constituem certificação de prontidão para produção. |
| Laboratórios entre dispositivos | Experimentos Multi-WAN entre Windows e Android estão em andamento. São **experimentais e ficam fora do runtime da `main`**; veja [Validação e evidências](#validação-e-evidências). |

---

## Capacidades e limitações

### ✅ Implementado na `main`

| Capacidade | Observações |
|---|---|
| Log de acréscimos encadeado por hash | Checkpoint e âncora externa opcional |
| Envelopes de mensagem HMAC | TTL e proteção contra replay; um único segredo compartilhado por todo o cluster |
| Modo de cluster fail-closed (QS-C01 + W08-B) | Escritas locais apenas com `NEXUS_CLUSTER_MODE=single` explícito. A sincronização legada está desativada em todos os modos. Sem configuração, escritas, sincronização e promoção ficam bloqueadas, e uma configuração inválida impede a inicialização. Ainda não revalidado fisicamente |
| Sonda autenticada de liveness do MASTER | `MASTER_PROBE` / `MASTER_PROBE_ACK`. Ainda não revalidada fisicamente |
| Pipeline de tarefas de computação | Fila de tarefas, worker e registro de conclusões |
| CLI | `version`, `doctor`, `status`, `peers`, `cluster` |
| Endpoints HTTP do runtime | `/liveness`, `/readiness`, `/health`, `/status`, `/cluster`, `/metrics` |

### 🧪 Experimental (no repositório, não integrado ao runtime)

| Componente | Status |
|---|---|
| Harness de validação S1–S5 | Ferramental de validação, ver [`validation/s1-s5-harness`](validation/s1-s5-harness/README.md) |
| Protótipo de hub de rendezvous endurecido | Não integrado ao runtime, ver [`validation/hub-hardening`](validation/hub-hardening/README.md) |
| Dispatcher de computação distribuída / executor de transporte | Não integrado ao runtime em execução |
| Gerenciador de cluster / replicador em memória | `nexus/cluster/`, apenas em memória |

### ⛔ Ainda não demonstrado

| Propriedade | Status |
|---|---|
| Consenso distribuído | Ausente |
| Termo de eleição e voto persistentes | Ausente |
| Fencing de líder | Ausente |
| Commit por maioria | Ausente |
| Segurança sob partição | Não demonstrada |
| Execução exatamente uma vez | Não demonstrada |
| Identidade criptográfica por nó / TLS | Ausente |
| Durabilidade dos dados na troca de líder | Não demonstrada |
| Replicação segura para N > 1 | Não demonstrada. Escritas distribuídas bloqueadas em todos os modos |

### Limitações conhecidas

Os detalhes estão em [PROJECT_STATE](docs/PROJECT_STATE.md) e na
[auditoria de segurança de consenso W08-A](docs/NEXUS_V2700_W08A_CONSENSUS_SAFETY_AUDIT.md).

- **Sem consenso distribuído.** Não há termo de eleição, voto, fencing de
  líder nem commit por maioria.
- **O quórum é uma contagem visível no hub.** A promoção conta os peers
  listados pelo `GET /peers` não autenticado do hub de rendezvous. Não é um
  voto.
- **MASTER duplo é possível** sob uma partição assimétrica, em que todos os nós
  alcançam o hub, mas um follower não alcança o master. Ele é resolvido depois
  pelo id em ordem lexicográfica.
- **O modo `single` é uma declaração do operador, não um mecanismo de
  segurança.** O runtime não consegue provar que não existe outro nó: a lista
  de peers do hub não é autenticada e uma lista vazia não prova nada. Usar
  `single` em mais de um nó cria escritores independentes e divergentes. (A
  PR #104 removeu o padrão inseguro anterior `NEXUS_CLUSTER_SIZE=1`.)
- **A rotação de log perde histórico.** Cada rotação apaga o arquivo
  rotacionado anteriormente.
- **Os Eixos 10/11 são anteriores ao QS-C01.** Veja o aviso em
  [Validação e evidências](#validação-e-evidências).
- **O endurecimento de rede está incompleto.** O servidor TCP do núcleo não tem
  timeouts no lado do accept. O painel web não é autenticado e faz bind em
  `0.0.0.0`.

---

## Arquitetura

O diagrama mostra os componentes na `main` e como eles se conectam. Ligações
contínuas estão integradas ao runtime. Ligações tracejadas são componentes
experimentais que existem no repositório, mas **não** estão integrados ao
runtime em execução.

```mermaid
flowchart TB
    subgraph OPS["Lado do operador"]
        CLI["CLI nexus"]
        CLIENT["RuntimeClient / NexusClient"]
    end

    subgraph NODE["Nó de runtime · NexusDistributedCore"]
        WEB["Painel web HTTP · /liveness /readiness /health /status /cluster /metrics"]
        POLL["Loop de polling"]
        TCP["Servidor TCP · HMAC para COMPUTE_TASK e MASTER_PROBE · sincronização legada recusada"]
        INTAKE["Recepção e despacho de mensagens"]
        GATE{"Gate de modo de cluster · single explícito e nenhum outro nó visível ?"}
        BLOCKED["Sincronização distribuída e escritas recusadas · fail-closed"]
        subgraph STORE["Persistência"]
            LOG["Log de acréscimos encadeado por hash"]
            CKPT["Checkpoint"]
            ANCHOR["Âncora externa · opcional"]
        end
        subgraph COMPUTE["Computação"]
            QUEUE["Fila de tarefas"]
            WORKER["Worker de tarefas"]
            DONE["Registro de conclusões"]
        end
    end

    HUB["Hub de rendezvous · nexus_rendezvous.py · POST /register /heartbeat · GET /peers"]
    PEER["Peer MASTER anunciado"]

    CLI --> CLIENT
    CLIENT -->|"HTTP GET"| WEB
    CLI -->|"GET /peers"| HUB
    POLL -->|"registro e heartbeat"| HUB
    HUB -->|"lista de peers · apenas descoberta"| POLL
    POLL -->|"MASTER_PROBE / MASTER_PROBE_ACK · HMAC"| PEER
    TCP --> INTAKE
    INTAKE --> GATE
    GATE -->|"sim · NEXUS_CLUSTER_MODE=single"| LOG
    GATE -->|"não · sem configuração ou distribuído"| BLOCKED
    LOG --> CKPT
    CKPT -.-> ANCHOR
    INTAKE --> QUEUE
    QUEUE --> WORKER
    WORKER --> DONE

    subgraph EXP["Experimental · não integrado ao runtime"]
        HHUB["Protótipo de hub endurecido · validation/hub-hardening"]
        DISP["Dispatcher de computação e executor de transporte"]
        CMGR["Gerenciador de cluster e replicador em memória · nexus/cluster"]
        HARN["Harness de validação S1–S5"]
    end

    HHUB -.->|"substituto proposto"| HUB
    DISP -.->|"não integrado"| QUEUE
    CMGR -.->|"não integrado"| NODE
    HARN -.->|"observa"| NODE

    classDef core fill:#111827,stroke:#3B82F6,color:#E5E7EB
    classDef gate fill:#0B1220,stroke:#22D3EE,color:#E5E7EB
    classDef stop fill:#0B1220,stroke:#94A3B8,color:#94A3B8,stroke-dasharray:4 3
    classDef exp fill:#0B1220,stroke:#06B6D4,color:#94A3B8,stroke-dasharray:5 4
    class WEB,POLL,TCP,INTAKE,LOG,CKPT,QUEUE,WORKER,DONE,HUB,CLI,CLIENT core
    class GATE gate
    class BLOCKED,ANCHOR stop
    class HHUB,DISP,CMGR,HARN exp
```

**Como a verificação de vida (liveness) e a promoção do MASTER funcionam hoje, e por que isso não é consenso:**

```mermaid
flowchart TB
    F["Loop de polling do follower"] --> D["Descobre o MASTER anunciado via GET /peers do hub"]
    D --> P{"MASTER_PROBE autenticado foi confirmado?"}
    P -->|"sim"| R["Atualiza o timestamp de liveness do MASTER"]
    P -->|"não, até o timeout"| Q{"Este nó é o candidato de maior id e a contagem de peers visíveis no hub atinge a maioria configurada?"}
    Q -->|"sim"| M["Promove a MASTER · sem termo, sem voto, sem fencing"]
    Q -->|"não"| W["Permanece FOLLOWER"]
    M --> C["MASTER duplo resolvido depois pelo id de nó em ordem lexicográfica"]

    classDef warn fill:#0B1220,stroke:#94A3B8,color:#E5E7EB,stroke-dasharray:4 3
    class M,C warn
```

O anúncio no hub é tratado como descoberta, não como prova de liveness. O
"quórum" usado para a promoção é uma contagem de peers na resposta
**não autenticada** de `GET /peers` do hub, não um voto.

<p align="center"><img src="assets/brand/nexus-evidence-pipeline.svg" alt="Pipeline de evidências: Visão → Engenharia → Evidência" width="100%"></p>

---

## Linha do tempo dos marcos

### Releases e integrações na `main`

Marcos selecionados a partir das tags do repositório e dos pull requests integrados.

| Data | Marco |
|---|---|
| 2026-07-07 | `v1900` |
| 2026-07-08 | `v1950`, `v2000`, `v2100-catchup`, `v2100-failover` |
| 2026-07-11 | `runtime-v1-beta`, `runtime-v1.1-rc1` |
| 2026-07-16 | `v2300-alpha1` |
| 2026-07-19 | `v2300.0.0a1` |
| 2026-07-23 | `v2400.0.0` |
| 2026-07-25 | `v2500.0.0-rc1` |
| 2026-07-29 | `v2500.0.0-rc2` … `rc4`, `v2500.0.0` ("Latest" atual do GitHub) |
| 2026-08-19 | `v2600.0.0-alpha.1` |
| 2026-08-28 | `v2700.0.0-rc1` |
| 2026-08-31 | `nirt-01-external-candidate` |
| 2026-09-02 | `nirt-02-audited-integration` |
| 2026-09-17 | `v2700.0.0-rc2` (pré-release) |
| 2026-11-04 | PR #101: gate fail-closed QS-C01 e sonda de liveness do MASTER |
| 2026-11-04 | PR #102: harness de validação W05–W07 e endurecimento experimental do hub |
| 2026-11-05 | PR #103: auditoria de segurança de consenso W08-A e status pós-RC2 (documentação) |
| 2026-11-05 | PR #104: modo de cluster fail-closed explícito W08-B |
| 2026-11-05 | PR #105: apresentação bilíngue e identidade visual W09 |
| 2026-11-05 | PR #106: documentação complementar da W08-B |
| 2026-11-05 | PR #107: correção W11 do hub, que descarta corpos de requisição não lidos antes de fechar POSTs rejeitados |
| 2026-11-23 | PR #108: documentação Multi-WAN 01–03 entre dispositivos |

As PRs #101 a #108 estão na `main` e não têm tag. Os relatórios Multi-WAN 04C/05E (PR #109, #110) são integrados junto com esta reorganização da documentação.

Foco das versões, conforme registrado no roadmap original:

- versões iniciais: experimentos de persistência e runtime;
- v2200: nós distribuídos e hub de rendezvous;
- v2300: CLI operacional e diagnóstico;
- v2400: integração do runtime e observabilidade;
- v2500 RC1: arquitetura unificada de runtime e cluster;
- v2600 Alpha 1: ciclo de vida de computação, estado durável e recuperação na inicialização;
- v2700 RC1: execução durável, coordenação, prontidão e endurecimento do transporte.

### Marcos experimentais (laboratórios, fora do runtime da `main`)

| Data | Marco | Status |
|---|---|---|
| 2026-11-22 | Multi-WAN 01–03: mensagens autenticadas, Windows ↔ Android | Documentado na `main`, com errata ([PT](docs/NEXUS_V2700_MULTIWAN_01_03_PT.md#8-errata-23112026)) |
| 2026-11-22 | Multi-WAN 04C: computação remota autenticada | Documentado ([PT](docs/NEXUS_V2700_MULTIWAN_04C_PT.md) · [EN](docs/NEXUS_V2700_MULTIWAN_04C_EN.md)); números do lado Android provêm de transcrição do operador |
| 2026-11-23 | Multi-WAN 05E: piloto físico de computação remota | Documentado ([PT](docs/NEXUS_V2700_MULTIWAN_05E_PT.md) · [EN](docs/NEXUS_V2700_MULTIWAN_05E_EN.md)) |
| 2026-11-23 | MW05F, MW05G, MW05J: auditoria privada das evidências | [Relatório consolidado](docs/NEXUS_V2700_MULTIWAN_05_SERIES_PT.md) |
| 2026-11-23 | MW05K-2: controles negativos locais com transporte simulado | [Relatório consolidado](docs/NEXUS_V2700_MULTIWAN_05_SERIES_PT.md) |
| 2026-11-23 | MW05K-2: piloto físico Windows–Motorola dos controles negativos | Executado; aprovado dentro dos limites experimentais definidos ([PT](docs/NEXUS_V2700_MULTIWAN_05K2_PHYSICAL_PT.md) · [EN](docs/NEXUS_V2700_MULTIWAN_05K2_PHYSICAL_EN.md)) |

---

## Validação e evidências

As evidências estão agrupadas conforme o quanto dizem sobre a `main` atual.

### 1 · Integração contínua na `main` (atual)

Workflow **"Nexus Runtime CI"** ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)),
execução [45092228724](https://github.com/gutembergpb27/Termux-nexus/actions/runs/45092228724)
na `main` no commit `d783a86`: **sucesso**. Os três jobs são checks
obrigatórios no ruleset `main-protection-v2700`.

| Check obrigatório | Resultado |
|---|---|
| `test-and-build` (`tests/`) | 926 aprovados, 1 xfailed |
| `W05/W06 S1-S5 harness tests` | 107 aprovados (90 + 17) |
| `W07 experimental hub hardening tests` | 70 aprovados |
| **Total** | **1.103 aprovados, 1 xfailed** |

> [!NOTE]
> A CI roda apenas em `windows-latest` com Python 3.14. O `pyproject.toml`
> declara `requires-python >= 3.10`, mas outras versões e Linux não são
> exercitados na CI. A única falha esperada é `tests/test_integrity.py:411`
> (o rollback coordenado de log e checkpoint requer uma âncora externa). Ela
> não tem relação com consenso. A contagem W07 passou de 60 para 70 com a
> correção de drenagem W11 (PR #107).

**Número histórico:** a linha de base de certificação V2700 RC2 concluiu a
suíte de regressão do repositório com `810 passed, 1 xfailed`. As evidências
de resiliência abaixo são mantidas separadamente da contagem de regressão.

### 2 · Evidências físicas de resiliência registradas (anteriores ao QS-C01)

A V2700 inclui uma campanha estatística controlada de perda do MASTER em três
nós (Eixo 11). Sua população contém **29 amostras físicas (run011–run039)**:
**29 válidas, 29 convergidas, 0 observações de split-brain operacional e 29
promoções do NODE-C** sob o contrato de experimento documentado.

| Métrica T0 -> T4 | Resultado |
| --- | ---: |
| Média | 31492.270 ms |
| Mediana | 31491.374 ms |
| p95 | 31584.133 ms |
| p99 | 31607.337 ms |
| Mínimo | 31367.022 ms |
| Máximo | 31614.804 ms |

`run010` é preservado como incompleto e não é contado como amostra física.
Nenhum `run040` foi criado.

> [!WARNING]
> Os resultados dos Eixos 10/11 foram medidos **antes** da mudança fail-closed
> QS-C01 e da verificação de liveness `MASTER_PROBE` (PR #101). "0 observações
> de split-brain operacional" é uma observação em um cenário controlado, **não
> uma propriedade de segurança**. Esses resultados se aplicam apenas ao contrato
> de experimento documentado. Não constituem certificação de produção, uma
> alegação universal de tolerância a falhas nem uma comparação de desempenho com
> etcd, Consul, implementações de Raft ou outros sistemas distribuídos.

Metodologia e reprodutibilidade:
[Estudo de caso de resiliência](docs/NEXUS_V2700_RESILIENCE_CASE_STUDY.md) ·
[Eixo 11 — Resiliência estatística](docs/validation/NEXUS-V2700-AXIS-11-STATISTICAL-RESILIENCE.md) ·
[Eixo 10 — Temporização de quórum](docs/validation/NEXUS-V2700-AXIS-10-QUORUM-TIMING.md) ·
[Validação Windows + Android](docs/windows_android_validation.md).

### 3 · Laboratórios Multi-WAN entre dispositivos (experimental)

Estes experimentos conectam um computador Windows e um dispositivo Android via
Tailscale, em conexões declaradas pelo operador como fibra e Starlink. Eles usam
ferramentas de laboratório isoladas e, em alguns marcos, componentes existentes
do Nexus, mas **não** executam o
runtime distribuído e não exercitam escritas distribuídas.

| Marco | Resultado principal | Classe de evidência | Relatório |
|---|---|---|---|
| Multi-WAN 01–03 | MW03: 5/5 mensagens autenticadas aceitas; 2/2 controles negativos rejeitados por dispositivo; RTT mediano de 153,998 ms. A execução publicada é a 4ª tentativa; 3 tentativas anteriores falharam (ver errata) | Publicado; arquivos do laboratório reverificados por auditoria posterior | [PT](docs/NEXUS_V2700_MULTIWAN_01_03_PT.md) · [EN](docs/NEXUS_V2700_MULTIWAN_01_03_EN.md) |
| Multi-WAN 04C | Computação remota autenticada: 4/4 resultados e 2/2 controles negativos (cliente); RTT mediano de 165,659 ms (n=4) | Reportado pelo operador. Lado Android: **transcrição do operador**, sem log bruto do aparelho | [PT](docs/NEXUS_V2700_MULTIWAN_04C_PT.md) · [EN](docs/NEXUS_V2700_MULTIWAN_04C_EN.md) |
| Multi-WAN 05E | Piloto físico de computação remota; 66 IDs de tarefas concluídas correlacionados entre dispositivos | Lado cliente reverificado de forma independente; coincidência no servidor reportada pelo operador | [PT](docs/NEXUS_V2700_MULTIWAN_05E_PT.md) · [EN](docs/NEXUS_V2700_MULTIWAN_05E_EN.md) · [relatório da série](docs/NEXUS_V2700_MULTIWAN_05_SERIES_PT.md) |
| MW05F · MW05G · MW05J | 65/65 hashes de saídas retidas recalculados; 55 saídas `echo` vinculadas às entradas; 5/5 produtos matriciais e 5/5 somas recalculados; 1 saída não retida reconstruída; 20 rejeições históricas de autenticação | Reportado pelo operador | [Relatório da série](docs/NEXUS_V2700_MULTIWAN_05_SERIES_PT.md) |
| MW05K-2 | 20/20 controles negativos locais aprovados; 0 chamadas ao executor observadas | Reportado pelo operador, **local, transporte simulado** | [Relatório da série](docs/NEXUS_V2700_MULTIWAN_05_SERIES_PT.md) |
| Piloto físico MW05K-2 | 20/20 requisições inválidas (10 assinaturas inválidas, 5 replays, 5 expiradas) associadas uma a uma a rejeições do servidor; 0 respostas; 0 tarefas negativas submetidas ou concluídas | Reportado pelo verificador; lado cliente reconferido de forma independente. Executado e aprovado **dentro dos limites experimentais definidos** | [PT](docs/NEXUS_V2700_MULTIWAN_05K2_PHYSICAL_PT.md) · [EN](docs/NEXUS_V2700_MULTIWAN_05K2_PHYSICAL_EN.md) |

> [!IMPORTANT]
> Os resultados Multi-WAN mostram comunicação, autenticação e correlação de
> computação experimentais entre dispositivos. A correlação individual de
> rejeições aparece somente no piloto físico do MW05K-2; as 20 rejeições
> históricas do MW05E continuam associadas apenas por contagem. Eles **não** mostram consenso
> distribuído, execução exatamente uma vez certificada, tolerância universal a
> partições nem prontidão para produção.

---

## Instalação, uso e testes

Estes passos instalam o pacote e executam a suíte de testes localmente. Eles
**não** descrevem uma implantação multinó.

### Requisitos

- Python 3.14 (a única versão validada na CI; o `pyproject.toml` declara `>= 3.10`)
- Git
- PowerShell, Bash ou Termux

### Clonar e instalar

```bash
git clone https://github.com/gutembergpb27/Termux-nexus.git
cd Termux-nexus
```

Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

Linux ou Termux:

```bash
python -m venv .venv
source .venv/bin/activate
```

Instalação para desenvolvimento. O pacote não tem dependências de runtime; o
`pytest` é instalado separadamente, como na CI:

```bash
python -m pip install --upgrade pip pytest
python -m pip install -e .
```

### Validar a instalação

```bash
python -m pytest -q
nexus version
nexus doctor
```

### Notas de segurança

- Não exponha o hub de rendezvous (porta 8500), o painel web nem a porta TCP do
  núcleo além de uma rede confiável. O painel web não é autenticado e os
  servidores fazem bind em `0.0.0.0`.
- `NEXUS_SECRET_KEY` deve ser definida para o runtime e mantida privada. É um
  único segredo compartilhado por todo o cluster.
- Não execute implantações multinó esperando escritas replicadas seguras. Não
  há consenso, e as escritas distribuídas são bloqueadas em todos os modos.
- Sem `NEXUS_CLUSTER_MODE`, o nó inicia em fail-closed: sem escritas, sem
  sincronização entre nós, sem promoção. Defina `NEXUS_CLUSTER_MODE=single`
  somente em um nó que esteja realmente sozinho e leia antes o
  [guia de migração](docs/NEXUS_V2700_W08B_CLUSTER_MODE_MIGRATION.md).

### Interface de linha de comando

```text
usage: nexus [-h] {version,status,peers,cluster,doctor} ...

Nexus Runtime Platform CLI
```

| Comando | Finalidade | Alvo padrão |
|---|---|---|
| `nexus version` | Exibe a versão instalada da plataforma | — |
| `nexus doctor` | Diagnostica o ambiente local ou um runtime remoto | local; `--url` opcional |
| `nexus status` | Consulta o estado de um nó Nexus | `http://127.0.0.1:8081/status` |
| `nexus peers` | Lista os peers registrados no hub | `http://127.0.0.1:8500/peers` |
| `nexus cluster` | Exibe o resumo do cluster | `http://127.0.0.1:8081/cluster` |

```powershell
nexus version                                   # Nexus Runtime Platform v2700.0.0
nexus doctor                                    # local diagnostics
nexus doctor --url http://127.0.0.1:8081/status # remote runtime diagnostics
nexus doctor --json                             # JSON output (also: status, cluster, peers)
nexus doctor --url http://127.0.0.1:8081/status --watch --interval 2 --clear
```

O `nexus doctor` informa as versões da CLI e do Python, o sistema operacional, o
executável Python e as permissões do diretório de trabalho. Quando uma URL de
runtime é fornecida, informa também a conectividade com o runtime, a saúde, a
integridade do armazenamento e a liderança e a composição do cluster.

### Endpoints do runtime

Painel web servido por cada nó de runtime (`web_panel.py`, HTTP `GET`, JSON):

| Endpoint | Finalidade |
|---|---|
| `/liveness` | Liveness do processo e id do nó |
| `/readiness` | Relatório de prontidão (`503` quando não está pronto) |
| `/health` | Saúde do runtime e da integridade do armazenamento (`503` quando não saudável) |
| `/status` | Identidade do nó, papel, portas e resumo da persistência |
| `/cluster` | Líder, followers e composição de peers conforme vistos pelo nó |
| `/metrics` | Papel, altura do log, hash da ponta e um campo `term` (sempre `0`; não existe termo de eleição) |

Hub de rendezvous (`nexus_rendezvous.py`, porta 8500):

| Endpoint | Finalidade |
|---|---|
| `POST /register` | Registro de peer autenticado por HMAC |
| `POST /heartbeat` | Heartbeat de peer autenticado por HMAC |
| `GET /peers` | Lista de peers ativos: **não autenticada**, apenas descoberta |

```powershell
nexus status  --url http://127.0.0.1:8081/status
nexus cluster --url http://127.0.0.1:8081/cluster
nexus peers   --url http://127.0.0.1:8500/peers
```

### Estrutura do pacote

```text
nexus/                      # installable package (CLI entry: nexus = nexus.cli:main)
├── cli.py · client.py · exceptions.py · __main__.py
├── runtime_client.py · runtime_lifecycle.py · runtime_observability.py
├── commands/               # version, doctor, status, peers, cluster
├── cluster/                # manager, orchestrator, replicator (in-memory, experimental)
├── compute/                # task queue/worker/completion, scheduler, dispatcher,
│                           # transport executor, capabilities, retry, metrics, ...
└── runtime/                # config, engine, state, events, health, readiness,
                            # diagnostics, cluster, logger, metrics, telemetry, tracing

nexus_distributed_core.py   # NexusDistributedCore: polling loop, TCP server, QS-C01, MASTER_PROBE
nexus_protocol.py           # HMAC envelopes, TTL, replay cache
nexus_transport.py          # node-to-node transport
nexus_rendezvous.py         # rendezvous hub (discovery)
persistence.py              # hash-chained log and checkpoint
web_panel.py                # runtime HTTP endpoints
tests/                      # regression suite (test-and-build)
validation/                 # S1–S5 harness, hub hardening and physical campaign evidence
docs/                       # technical documentation (index: docs/README.pt-BR.md)
```

---

## Documentação e próximos objetivos

### Documentação

A lista completa e categorizada está no **[índice da documentação](docs/README.pt-BR.md)**.
Ele separa o estado atual da `main`, as evidências de validação, os
laboratórios experimentais e os registros históricos.

| Comece por | Finalidade |
|---|---|
| [Project State](docs/PROJECT_STATE.md) | Estado atual detalhado e histórico de integração |
| [Auditoria de segurança de consenso W08-A](docs/NEXUS_V2700_W08A_CONSENSUS_SAFETY_AUDIT.md) | Achados sobre autoridade, quórum e fencing (F1–F10, INV-01..INV-07) |
| [Migração do modo de cluster W08-B](docs/NEXUS_V2700_W08B_CLUSTER_MODE_MIGRATION.md) | Comportamento de `NEXUS_CLUSTER_MODE` e limites do `single` |
| [Security Trust Boundary](docs/NEXUS_V2700_SECURITY_TRUST_BOUNDARY.md) | Fronteiras de segurança e de confiança |
| [Série Multi-WAN 05](docs/NEXUS_V2700_MULTIWAN_05_SERIES_PT.md) | Relatório consolidado MW05E–MW05K-2 |
| [Piloto físico MW05K-2](docs/NEXUS_V2700_MULTIWAN_05K2_PHYSICAL_PT.md) | Correlação por requisição de 20 requisições rejeitadas, Windows ↔ Motorola |
| [Notas de release V2700.0.0](RELEASE_NOTES_v2700.0.0.md) | Versão final de referência, escopo operacional delimitado |
| [Notas de release V2700 RC2](RELEASE_NOTES_v2700.0.0-rc2.md) | Registro da release candidate |

**Roteiro de avaliação externa:**

1. [Executive Technical Brief](docs/NEXUS_V2700_EXECUTIVE_TECHNICAL_BRIEF.md): arquitetura, capacidades, fronteiras e mapa de evidências. Foi escrito antes das PRs #101 e #104.
2. [Resilience Case Study](docs/NEXUS_V2700_RESILIENCE_CASE_STUDY.md): cenário controlado de perda do MASTER em três nós.
3. [Technical Positioning](docs/NEXUS_V2700_TECHNICAL_POSITIONING.md): comparação neutra de escopo com tecnologias consolidadas de sistemas distribuídos.
4. [External Resilience Demonstration](docs/NEXUS_V2700_EXTERNAL_RESILIENCE_DEMO.md): camada de navegação sobre as evidências de resiliência.
5. [Axis 11 Statistical Resilience](docs/validation/NEXUS-V2700-AXIS-11-STATISTICAL-RESILIENCE.md): registro estatístico e metodologia.
6. [Limitações conhecidas](#limitações-conhecidas): leia antes de tirar conclusões.

### Roadmap

Sequência W08-B, em ordem, sem datas prometidas. **As escritas distribuídas
permanecem bloqueadas até que os invariantes correspondentes sejam
demonstrados.**

- [x] Modo de cluster fail-closed explícito (`NEXUS_CLUSTER_MODE=single|distributed`), PR #104
- [ ] Persistência de log sem perda de histórico
- [ ] Quarentena de cópias obsoletas do runtime
- [ ] Timeouts TCP e correções de concorrência
- [ ] Higiene de testes e CI em Linux
- [ ] Termo de eleição e voto persistentes
- [ ] Máquina de estados de autoridade pura e simulador determinístico de partições
- [ ] Termo nos blocos de log e rejeição de líder obsoleto
- [ ] Mensagens assinadas entre nós; hub apenas para descoberta
- [ ] Integração experimental atrás de uma flag desativada por padrão

Laboratório Multi-WAN:

- [x] Piloto físico Windows–Motorola dos controles negativos do MW05K-2 ([relatório](docs/NEXUS_V2700_MULTIWAN_05K2_PHYSICAL_PT.md))
- [ ] Identificadores por requisição nos registros de rejeição do servidor, para correlacionar um a um os controles negativos (por enquanto, apenas como hash de rastro pré-autenticação na cópia isolada do laboratório MW05K-2)
- [ ] Resumos de auditoria publicáveis, com lista de hashes, para que os números reportados pelo operador possam ser verificados de forma independente

Além da W08-B (sem cronograma): TLS e identidade por nó (a autenticação de
envelopes por HMAC já existe), testes multinó e de falhas de rede ampliados,
releases empacotadas, validação em outros sistemas operacionais e critérios
formais de prontidão para produção.

---

## Princípios do projeto

1. Evidência antes de alegações.
2. Limitações técnicas explícitas.
3. Validação reproduzível.
4. Arquitetura modular.
5. Observabilidade do runtime.
6. Gerenciamento de estado com consciência de integridade.
7. Evolução incremental com histórico preservado.

## Contribuição

Issues e pull requests são bem-vindos pelo GitHub. Alterações na `main` passam
por pull requests, e os três checks de CI acima precisam passar.
Veja [CONTRIBUTING.md](CONTRIBUTING.md).

## Licença

Distribuído sob a [Licença MIT](LICENSE).

## Criador

Criado e mantido por **Gutemberg Procópio Barbosa** ([@gutembergpb27](https://github.com/gutembergpb27)).

---

<p align="center"><img src="assets/brand/nexus-mark.svg" alt="Marca Nexus" width="64"></p>
<p align="center"><strong>Nexus Runtime Platform</strong><br><em>From vision to engineering. From engineering to evidence.</em><br>Da visão à engenharia. Da engenharia à evidência.</p>
<p align="center"><a href="README.md">English</a> · <strong>Português (Brasil)</strong></p>
