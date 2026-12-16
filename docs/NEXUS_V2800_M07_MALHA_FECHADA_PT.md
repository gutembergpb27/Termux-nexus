# Nexus Runtime Platform V2800 — M07 malha fechada física

**Conclusão experimental:** 16/12/2026 · **Referência:** V2700.0.0 · **Classificação:** experimental, laboratório separado; somente documentação.

English: [M07 — physical closed mesh](NEXUS_V2800_M07_CLOSED_MESH_EN.md)

> Esta edição para o repositório resume o dossiê consolidado M07 v1.1 assinado pelo autor. Descreve um piloto físico isolado, não novas capacidades do runtime público, nova release ou certificação de produção. As evidências brutas e os adaptadores do laboratório não estão incluídos. Os números são reportados pelo verificador e pelo dossiê do laboratório; esta atualização documental não repete os testes físicos.

## 1. Escopo e arquitetura

A M07 amplia as campanhas de malha fechada M01–M06-B, antes conduzidas em um único dispositivo, para dois dispositivos físicos e duas redes de acesso. É uma campanha distinta da MW06 Adaptive Multi-WAN.

| Componente | Local e função |
|---|---|
| N1, N2 | Windows: dois membros de consenso; custódia de identidade protegida por DPAPI |
| N3 | Android/Termux: terceiro membro de consenso; custódia em arquivo no sandbox do aplicativo (0600) |
| Executor | Android/Termux: verifica provas de quorum, executa tarefas sintéticas e registra resultados duráveis |
| Controlador | Windows: propõe concessões e permissões por tarefa, despacha e reconcilia resultados |

O operador declarou Windows conectado à fibra terrestre e Android ao Wi-Fi Starlink (dados móveis desligados). Ambos utilizaram rede privada sobreposta Tailscale; o USB serviu para transferência de arquivos/evidências, não para o tráfego de consenso. Os dispositivos estavam no mesmo local físico. O motor de referência permaneceu inalterado segundo as verificações de preservação do laboratório.

O manifesto fixo de três membros vincula identidades criptográficas. As sessões da aplicação utilizam troca de chaves X25519 autenticada por Ed25519 e ChaCha20-Poly1305; as permissões exigem assinaturas Ed25519 de dois membros distintos. A permissão vincula hash do payload da tarefa, titular, token da concessão e nonce. A transação local SQLite vincula consumo da permissão, efeito e conclusão. O maior índice de concessão adotado pelo executor atua como token de fencing.

## 2. Resultado físico

| Indicador | Resultado reportado |
|---|---|
| Verificador original de aceitação | 10/10, PHYSICAL, uma execução válida |
| Dispositivos físicos / membros de consenso | 2 / 3 |
| Log confirmado comum | 7 entradas, commit index final 7 |
| Autoridade certificada | 2 concessões e 4 permissões; 8 verificações válidas de 6 certificados distintos |
| Computação no Android | 4 tarefas sintéticas concluídas; 4/4 resultados assinados verificados |
| Registros duráveis | 4 permissões, 4 efeitos, 4 conclusões; 0 identificadores de efeito duplicados |
| Replay e recuperação | 3 respostas de replay durável; resposta perdida reconciliada após reinício do controlador |
| Sessões cifradas aceitas por N3 | 410; 0 eventos de rejeição por texto claro reportados |
| Corte físico controlado | 3 sondas consecutivas sem resposta; 147,1 s entre mensagens de N3 observadas ao redor do corte |
| Perda de quorum | Nova permissão recusada após isolamento de N3 e parada de N2 |
| Recuperação | Tarefa pendente reconciliada; nova concessão token 6 alcançou N3; nenhuma intenção aberta ao término |
| Encerramento | Os quatro processos experimentais encerraram normalmente |

Dois controles negativos físicos (permissão minoritária e tentativa sem quorum) e quatro controles de reverificação de certificados foram rejeitados. As verificações locais e emuladas são separadas e não entram na contagem de critérios físicos.

A primeira inicialização física foi abortada porque o telefone venceu a eleição antes dos membros Windows iniciarem seus temporizadores. A ordem de inicialização do orquestrador Windows foi corrigida e a segunda execução física foi concluída. As duas tentativas foram preservadas; o verificador de execução incompleta tem uma limitação de robustez documentada.

## 3. Limitações estruturais

- Dois membros residem no mesmo Windows. Três processos **não** proporcionam três domínios físicos independentes de falha. Durante a interrupção do telefone, o par Windows ainda podia certificar uma permissão, mas o executor remoto estava inacessível.
- Uma permissão já certificada pode ser consumida enquanto a concessão continuar vigente no executor. Perder quorum na rede não revoga automaticamente uma permissão anterior. Uma tarefa pendente durante o corte foi reconciliada antes da adoção da nova concessão.
- A atomicidade é local ao SQLite; a confirmação de consenso e o efeito externo não formam uma única transação distribuída. Não se demonstrou execução universal exatamente uma vez nem segurança para efeitos externos arbitrários.
- Sem PreVote; a elevação de termo de um membro reintegrado causou aproximadamente 8,6 segundos sem líder. A custódia de identidade móvel é em software, não em hardware.
- Uma execução válida, tarefas sintéticas, corte controlado, mesmo local; não foram estabelecidas estatísticas, failover entre provedores, prontidão para produção, resistência a ataques ativos ou tolerância a falhas entre três membros hospedados de forma independente.
- Avaliação técnica externa independente continua pendente. O laboratório M07 não está integrado ao runtime legado da main.

## 4. Formalização e integridade das evidências

O pacote original de evidências, mantido sob custódia privada, é identificado no dossiê consolidado pelo SHA-256:

- Pacote original de evidências M07: `ff4fdffa53a0bb6757765bc38b8f2fa7c83c0e36e597a0ed727c4662dab77c94`
- Dossiê consolidado v1.1 assinado pelo autor: `c93f23d88eedc9ca44f1037a60ede375f362de053dc3741f9fcc1f9c02950b14`

O autor assinou o PDF consolidado pelo Gov.br em 16/12/2026. O relatório de conformidade offline fornecido registrou aprovação da assinatura e do caminho de certificação. Uma verificação local confirmou a validade criptográfica da assinatura e que o hash do PDF assinado corresponde ao relatório; os bytes do PDF pré-assinatura foram preservados. A cadeia de certificação não foi novamente validada online de forma independente. A assinatura autentica o dossiê, não este Markdown derivado nem os resultados como certificados independentemente.

O PDF assinado, o relatório de conformidade, as evidências brutas, as chaves, os metadados locais de infraestrutura e endereços privados permanecem fora do repositório público. Os bytes do pacote de evidências não foram reprocessados na preparação desta documentação; seu identificador provém do dossiê assinado. Materiais de avaliação poderão ser considerados para acesso controlado mediante acordo com o autor.

## 5. Próximo marco

Definir e congelar critérios de aceitação para uma PoC de três dispositivos físicos em domínios independentes de falha, custódia em hardware quando disponível, recuperação mensurável e evidência verificável independentemente. É uma proposta, não uma campanha concluída. Preservar sem alterações a release pública de referência V2700 e a pré-release MW06.
