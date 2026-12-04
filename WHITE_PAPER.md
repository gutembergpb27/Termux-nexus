> [!CAUTION]
> **Historical document (v500/v600 period), revised on 2026-12-04.** The methodology and the measured results are preserved. Statements that current evidence does not support (industrial fault tolerance, determinism, mission-critical suitability, presence-based "consensus") were qualified inline. The original wording remains in the Git history. The measurements describe one experimental environment; they are not general system guarantees. For the current state, capabilities and limitations see the [project README](README.md) and the [documentation index](docs/README.md).
>
> **Documento histórico (período v500/v600), revisado em 2026-12-04.** A metodologia e os resultados medidos foram preservados. Afirmações que as evidências atuais não sustentam (tolerância industrial a falhas, determinismo, adequação a missão crítica, "consenso" baseado em presença) foram qualificadas no próprio texto. O texto original permanece no histórico do Git. As medições descrevem um ambiente experimental; não são garantias gerais do sistema. Para o estado atual, as capacidades e as limitações, veja o [README do projeto](README.pt-BR.md) e o [índice da documentação](docs/README.pt-BR.md).

# Nexus Runtime: Um Framework de Alta Resiliência e Tolerância a Falhas para Computação na Borda em Ambientes Mobile Restritos

**Autor:** Gutemberg P. B.  
**Versão Documentada:** v600 (Baseline)  
**Data:** Julho de 2026  

---

## 📄 Resumo (Abstract)
Este artigo apresenta o Nexus Runtime, uma engine de execução leve voltada para computação na borda (Edge Computing) projetada especificamente para mitigar a volatilidade de processos e a escassez de recursos em sistemas operacionais móveis baseados em Kernel Linux (Android via Termux). Através de uma arquitetura de supervisão ativa e isolamento de processos, o Nexus reiniciou, no experimento descrito, workers derrubados por sinais críticos do sistema (`SIGKILL`) com um tempo médio de recuperação (MFTR) medido de $9.81\text{ ms}$, com latência de cauda ($p99$) de $18.50\text{ ms}$ nessa amostra. Esses valores são medições de um único ambiente Termux, não garantias gerais nem propriedades determinísticas do sistema.

## 1. Introdução
A computação na borda descentralizou o processamento de dados, movendo pipelines analíticos e bancos de dados locais para dispositivos IoT e smartphones. No entanto, o ambiente de execução nesses dispositivos é inerentemente hostil. Sistemas operacionais móveis priorizam agressivamente a interface do usuário, utilizando mecanismos como o *Low Memory Killer* (LMK) do Android para encerrar subprocessos de background sem aviso prévio.

A perda inesperada desses processos resulta em corrupção de memória volatizada, interrupção de fluxos de telemetria e degradação da confiabilidade de sistemas embarcados. As soluções tradicionais de mercado, como orquestradores de containers robustos (ex: Kubernetes/K3s), impõem um *overhead* proibitivo de CPU e RAM para hardwares restritos.

O **Nexus Runtime** é proposto como uma alternativa minimalista, implementando o padrão de supervisão baseada em atores (*Erlang-style supervision trees*) de forma nativa em Python, com o objetivo de reiniciar rapidamente processos derrubados com baixo consumo de hardware. Garantias de tempo real e medições de consumo de recursos não fazem parte da evidência deste documento.

## 2. Arquitetura do Sistema e Modelo de Atores
O Nexus Runtime rejeita o modelo tradicional de concorrência baseado em threads compartilhadas devido ao bloqueio global do interpretador (GIL - *Global Interpreter Lock*), que pode introduzir latências imprevisíveis em loops de monitoramento de alta frequência. Em vez disso, o framework adota uma arquitetura inspirada em sistemas Erlang, operando via isolamento estrito de memória através do módulo `multiprocessing`.

O ecossistema é dividido em duas entidades principais:

1. **Watcher Master (Supervisor):** Um processo de ciclo de vida persistente que atua como a raiz da árvore de decisão. Ele mantém um dicionário em memória associando identificadores lógicos de tarefas aos seus respectivos PIDs (*Process Identifiers*) ativos. O Supervisor opera em um loop de polling não bloqueante, avaliando a integridade dos nós filhos por meio de chamadas de sistema operacionais de baixo nível (`os.kill(pid, 0)`).
2. **Workers (Atores de Execução):** Subprocessos independentes com espaço de endereçamento de memória isolado. Eles comunicam falhas de forma passiva ou são monitorados ativamente pelo Supervisor.

Quando o Kernel do sistema operacional dispara um sinal de terminação forçada (`SIGKILL` ou `SIGSEGV`) contra um Worker, o espaço de memória daquele processo é desalocado. O Supervisor intercepta a ausência do processo no ciclo de polling subsequente, avalia a política de tolerância a falhas configurada (ex: *One-For-One*) e instancia imediatamente um novo Worker clone, atualizando a tabela de roteamento interno sem interromper os demais componentes da malha.
### 2.1. Persistência Imutável com Encadeamento Criptográfico (v700)
Para mitigar a perda de estado decorrente de crashes totais do nó de execução (ex: interrupção de energia ou ação do *Low Memory Killer* do Kernel), o Nexus integra uma engine de *Write-Ahead Logging* (WAL) com provas de integridade baseadas em hashing SHA-256. 

Cada transação de ciclo de vida (`WORKER_SPAWN`, `WORKER_CRASH`) gera um bloco serializado contendo o hash do bloco imediatamente anterior (`prev_hash`). A escrita é realizada em modo *append-only* e sincronizada fisicamente no armazenamento através da chamada de sistema `os.fsync()`. Na recuperação após uma queda, o parser reconstrói a árvore de processos e verifica a cadeia, de modo que modificações ou corrupções em blocos encadeados são detectadas como quebra da cadeia. Isso é detecção de adulteração, não segurança absoluta: quem controla o arquivo e o código pode reescrever a cadeia inteira, e a durabilidade sob queda de energia ou falha de mídia não foi testada.

### 2.2. Orquestração em Malha e Detecção de Presença por Heartbeat (v800 / v900)
A topologia evolui de um modelo monolítico para uma arquitetura de rede em malha (*Distributed Mesh*). Os nós comunicam-se de forma assíncrona utilizando sockets TCP/IP e threads dedicadas não bloqueantes. 

Para reduzir falsos positivos induzidos por oscilações na camada de transporte (flutuações de Wi-Fi ou perda de pacotes), o Nexus implementa um protocolo adaptativo de *Heartbeats*. Os nós secundários transmitem sinais periódicos de presença (`HEARTBEAT_PING`). O nó supervisor avalia a vivacidade das entidades através de uma janela de timeout de $3.0\text{ s}$. O failover ou a re-instanciação de componentes distribuídos só é disparada após a exaustão sequencial desta janela.

Três mecanismos diferentes devem ser distinguidos:
- **Heartbeat** (o que esta versão implementa): detecção de falhas por ausência de sinal, avaliada por um supervisor. Um timeout não distingue com certeza um nó parado de um nó lento ou isolado pela rede.
- **Eleição de líder**: escolha de um coordenador entre os nós, com regras para evitar dois líderes simultâneos. Não é descrita nesta versão.
- **Consenso formal** (por exemplo, Raft ou Paxos): acordo por maioria sobre uma sequência ordenada de decisões, com garantias de segurança sob partições. **Não** é implementado nesta versão.

O mecanismo de heartbeat descrito acima, portanto, **não** constitui consenso descentralizado sobre o estado da infraestrutura.



## 3. Metodologia Experimental
Para validar empiricamente a resiliência do Nexus Runtime sob estresse severo em hardware restrito, foi desenvolvido um injetor de falhas programático (`collect_benchmarks.py`). O protocolo experimental consiste em:

1. Inicializar o ecossistema Nexus com workers ativos simulando pipelines de processamento contínuo na borda.
2. Disparar injeções assíncronas de caos, enviando sinais estritos de terminação em intervalos randômicos.
3. Capturar o delta de tempo ($\Delta t$) entre a interceptação da falha pelo Supervisor e o restabelecimento completo do ciclo de execução do Worker clone, registrando as latências de mitigação diretamente em um arquivo de telemetria estruturado (`benchmarks_edge.csv`).

## 4. Resultados e Análise de Desempenho
Os testes experimentais conduzidos em um ambiente real restrito (Android Kernel baseado em Linux através do emulador Termux) geraram uma matriz estável de logs de telemetria. Os dados consolidados através do subsistema matemático de auditoria do Nexus revelaram as seguintes métricas de confiabilidade:

* **Tempo Médio de Recuperação (MFTR):** $9.81\text{ ms}$
* **Latência Mínima de Interceptação:** $4.25\text{ ms}$
* **Jitter de Resposta (Desvio Padrão):** $\approx 5.30\text{ ms}$
* **Latência de Cauda p95 (Percentil 95):** $18.50\text{ ms}$
* **Latência de Cauda p99 (Worst-Case Scenario):** $18.50\text{ ms}$

### 📊 Análise de Resiliência de Cauda (Tail Latency)
Nesta amostra, $p95$ e $p99$ coincidiram em $18.50\text{ ms}$. Isso indica uma cauda limitada **nas execuções registradas**, mas não demonstra comportamento determinístico: o tamanho da amostra não permite estimar com precisão percentis extremos, e outra carga, outro dispositivo ou outra versão do Android podem produzir caudas maiores. Em sistemas operacionais móveis, falhas de cauda geralmente ocorrem por contenção de I/O ou atrasos no agendamento do Kernel (*scheduler context switch*).

A hipótese do autor é que isolar o espaço de endereçamento através do modelo de subprocessos e utilizar chamadas POSIX nativas para checagem de integridade reduz o impacto do *overhead* do interpretador Python na cauda da distribuição. Essa hipótese não foi isolada experimentalmente, e o impacto de cenários imprevisíveis não é eliminado.

## 5. Conclusão e Trabalhos Futuros
O Nexus Runtime v600 demonstrou, em um ambiente experimental Termux, a reinicialização de workers derrubados por `SIGKILL` com tempo médio medido abaixo de 10 ms, sem virtualização complexa (Docker/Kubernetes). Esse resultado é uma medição experimental de supervisão local de processos. Ele **não** demonstra tolerância a falhas de nível industrial, recuperação determinística, segurança absoluta nem adequação a sistemas de missão crítica, que exigiriam avaliação independente, modelos de falha mais amplos e testes em ambientes de produção.

Os próximos capítulos de evolução do ecossistema expandirão as fronteiras do Nexus em direção às seguintes frentes de engenharia:
1. **v700 (Camada de Persistência WAL):** Implementação de um log de transações persistente (*Write-Ahead Logging*) baseado em arquivo ou SQLite embarcado para recuperação de estado *stateful* pós-queda total de energia do dispositivo.
2. **v800 (Orquestração Distribuída):** Extensão do modelo de atores para suporte a clusters de rede mesh locais, permitindo que um Watcher Master em um dispositivo mitigue a queda de workers em outro nó físico na mesma rede local.
