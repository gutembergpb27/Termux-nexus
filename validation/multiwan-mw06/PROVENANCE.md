# MW06 — provenance of the published files / proveniência dos arquivos publicados

**EN.** Every file below is a byte-identical copy of an audited, sealed artifact. Nothing was edited for publication. The sealed technical package is the one cited by the signed MW06 dossier.

**PT.** Cada arquivo abaixo é uma cópia idêntica, byte a byte, de um artefato auditado e selado. Nada foi editado para a publicação. O pacote técnico selado é o citado pelo dossiê MW06 assinado.

| Sealed source / Fonte selada | SHA-256 |
|---|---|
| `NEXUS-V2800-MW06-PACOTE-TECNICO-20261212.zip` (not in the repository / fora do repositório) | `90d71e4b7ca88afeccbb4e4fe8c2e509459b363323e2127367c1eb7e9af69983` |
| Its manifest / seu manifesto (`SHA256SUMS` = `MANIFESTO-SHA256-PACOTE-TECNICO.txt`) | `6cefcf5ba9c7cf15c0116da2a8279e3723c08d34fa1f93fe8e205e0c2fd653d0` |
| Final documentation manifest / manifesto da documentação final (`SHA256SUMS-DOCUMENTACAO.txt`) | `09c554964fb0cf252f48502c8b6ef69c9d180a5646d502145d50d56cc93b61f6` |

## 1. Code, tests and operator scripts / código, testes e scripts do operador

Path relative to `validation/multiwan-mw06/`; identical to the entry with the same path in the sealed package manifest. / Caminho relativo a `validation/multiwan-mw06/`; idêntico à entrada de mesmo caminho no manifesto do pacote selado.

| File / Arquivo | SHA-256 |
|---|---|
| `tools/mw06_adaptive.py` | `c489a5874114f41209f8a7136881696d08d2f081378b0790310286e64281333e` |
| `tools/mw06_faultproxy.py` | `ef1ca47f069b7ad647beb035d00cf5d03a0bb1fe3985f33e1cc9fe312cc5a418` |
| `tools/mw06_local_compare.py` | `d18c15279c3f1ffd1cd0bf9b3eebb9f09a260b6ba9a76ebc2c1ed0e660daa460` |
| `tools/mw06_package.py` | `89300d3f69950e1fcbcad6fe8a9272cafbd39e0d09880d8a75a0f02118d4bf3e` |
| `tools/mw06_physical_client.py` | `1bd858da5dabfe1c3ce282d09d15a85d226890f236ff18f9852f3b0c3cdab4aa` |
| `tools/mw06_telemetry.py` | `51b9c6b346ef4fa7515eae1590700c85f675b6aee4be1a3d1a6de172989541c4` |
| `tools/mw06_verify.py` | `dc67c7bfd7461c568fbb7ce2237def4870f4412d3708409c0203a04c51fef781` |
| `vendor/mw05e-tools-v3/mw05e_client_lib.py` | `bc2f3ddde41b0f0daf8065ad09295690ceea05cefa8b00f161fbaadfacd2cade` |
| `vendor/mw05e-tools-v3/mw05e_common.py` | `0ac12c1c2a2b2c4ab319d82775bada6776c25bc96b4f37f6932b654c804dc25b` |
| `vendor/mw05e-tools-v3/mw05e_local_validation.py` | `0fce272ecbcbb3d43bf57e66004367a24caff9f5cbe202173ef8fc7243ae1d15` |
| `vendor/mw05e-tools-v3/mw05e_manifest.py` | `7b7a00e404460d17228009ca3ba9e9d76fea8bd67f1c6940e3316cc60619cf8d` |
| `vendor/mw05e-tools-v3/mw05e_remote_client.py` | `57cf29701ae4f9ceb9bb19e6d71319f973b8e5fb5d92a8c4c4de57f73d715d2f` |
| `vendor/mw05e-tools-v3/mw05e_secret.py` | `0f4bb70eaf4fdae8f355ef5cff43d0105860e621c265fbf139418fb8d7019f00` |
| `vendor/mw05e-tools-v3/mw05e_server.py` | `d4ffe56bf4abf425d4cfef0fbec9d345e63b1a76cf3547ba5e94564386c70e61` |
| `tests/test_mw06_review_fixes.py` | `3370d09499274eb78c01ae8926199d4df38003f5c30d4429299f90570c26dccd` |
| `tests/test_mw06_unit.py` | `3c32d178f9f89615c901a001ce8e651eca4799b95fc905586b6ad46449473b56` |
| `physical/OPERADOR_MW06_PT.md` | `dce4584cc167b6e09f68590bff8c09f7b4feb9090f3bc1b687c93e6480fcedb8` |
| `physical/termux/BLOCOS_MW06_PT.md` | `7823946dfad2de71fce3c82cf32e12bc1a2fda49da0e8f30a36c6f72b52bb977` |
| `physical/termux/BLOCO_UNICO_PT.fase1.txt` | `8c0628c8b21bb1a1c4a176cd097d5e2543aafc77f8136d1cd470a8a502327a29` |
| `physical/termux/BLOCO_UNICO_PT.txt` | `061f82dc0a0496c58231c30f25594bd18ee2c1b7c95efeb30ee297fdeea7cfa2` |
| `physical/termux/README_TERMUX_PT.md` | `7d7e268ebdacf4151d59b34bb52fa0c11db9f4ab007e33764db83265b7bca759` |
| `physical/termux/mw06-phone-run.sh` | `9c5217836fabbb5e829d2569f44c85787882b51b5a69d5940a6a25c98f2bf6e4` |
| `physical/termux/mw06-phone-run.v1.sh` | `b304656afca43d67a478ae873034b15693de1f80b97c9d911c1e6033e3be99f7` |
| `physical/termux/run_server.sh` | `da715a157a4b1c869246d9712a45092dbfce799ef84255b71c9e1fc1cd3fac86` |
| `physical/termux/run_verify.sh` | `74bd1c47792db273ffd8302ff6004f823898b126a85df14535504367d70400f4` |
| `physical/termux/smoke_test.py` | `9a98d87929a2e067f86428c8d08c9244462847647abef17c9742973ddab36565` |
| `physical/windows/README_WINDOWS_PT.md` | `2a0a8f9d48c1bbc2cd566180efa88ba653ffeacf8431ea38560e76b940c052c9` |
| `physical/windows/mw06_orquestrador.fase1.py` | `12410fe5d2abe1cba219039f096a45b5069b02dcf1dc5dc66a55fb4e883c7420` |
| `physical/windows/mw06_orquestrador.fase2.py` | `bb918e6600a20c213f7587831b9adbafcc03f1b8a51342ecfce30249f59571ad` |
| `physical/windows/mw06_orquestrador.py` | `cfb43e87a0cb4fafb6e7d3e9b9fbbf42a2346f620bbf6eb8f74c14c33b042446` |
| `physical/windows/mw06_orquestrador.v1.py` | `874219b34ab48b0b6095556571650bd513322bbd8c289ab191498944e4bdaa9b` |
| `physical/windows/run_client.ps1` | `6e7329ba98aabac6d9bff0c16290dd14b0ec14c87b1ec3abaa2b03f23fb8b060` |
| `physical/windows/zip_evidence.py` | `08114b10ce8e810b243e945aa422ecf7b610b530dd1c3743ab861fabef25cafd` |

Historical script versions are kept because they are the ones actually executed: `mw06-phone-run.v1.sh` and `mw06_orquestrador.fase1.py` (Phase 1), `mw06_orquestrador.fase2.py` (Phase 2), `mw06_orquestrador.v1.py` (first version); the current files ran the complementary P4. / As versões históricas dos scripts foram mantidas porque são as que de fato rodaram: Fase 1, Fase 2 e primeira versão; os arquivos atuais rodaram a P4 complementar.

Not included / Não incluídos: `base/v2700` (use `git archive v2700.0.0`), raw evidence (in the release asset), working documents and review logs of the sealed package. / `base/v2700` (use `git archive v2700.0.0`), evidências brutas (no asset da release), documentos de trabalho e logs de revisão do pacote selado.

## 2. Figures and figure data / figuras e dados das figuras

Generated from the raw evidence for the final dossier; identical to the entry in the final documentation manifest. / Gerados a partir das evidências brutas para o dossiê final; idênticos à entrada no manifesto da documentação final.

| Repository path / Caminho no repositório | Documentation entry / Entrada da documentação | SHA-256 |
|---|---|---|
| `assets/mw06/fig-arquitetura-en.png` | `figuras/fig-arquitetura-en.png` | `fa070717b81e967987602654400b1967c7494757dc4ae5847018f0839d1c2bf3` |
| `assets/mw06/fig-arquitetura-pt.png` | `figuras/fig-arquitetura-pt.png` | `e87e72ae3818766425b831c944e5ad62711a49586c76997f7515ec0147b0b658` |
| `assets/mw06/fig-emulacao-en.png` | `figuras/fig-emulacao-en.png` | `364fe6a04265957b8e631fde550ac79332d9562003b2279084ddab366d0e5683` |
| `assets/mw06/fig-emulacao-pt.png` | `figuras/fig-emulacao-pt.png` | `36f64bdd850b4033129c2cc8ed12bcdbf82cea53d21cfcada4881380cc6d733f` |
| `assets/mw06/fig-latencia-en.png` | `figuras/fig-latencia-en.png` | `e7b024ae3a71851eab2d5318ed8c0f5b613a045d3569dc62882b0218b70e0255` |
| `assets/mw06/fig-latencia-pt.png` | `figuras/fig-latencia-pt.png` | `826126d877a3c5d39bde64a3c9e8843c09d5fe5176529399d543ed8320fef85a` |
| `assets/mw06/fig-linha-do-tempo-p4-en.png` | `figuras/fig-linha-do-tempo-p4-en.png` | `64a6339e33b0018d1f4237375dd0bfbb9466ff2a645280fcaf5cbe69ff509cfb` |
| `assets/mw06/fig-linha-do-tempo-p4-pt.png` | `figuras/fig-linha-do-tempo-p4-pt.png` | `34a63b7a659255b16d584b56ad17fa2bc4383500c1fd432ae81b1f04d89c3552` |
| `assets/mw06/fig-maquina-estados-en.png` | `figuras/fig-maquina-estados-en.png` | `6dc174b8c46df381e0b4746bcf0dbec859c6a95e47e2ef38ad080e558b7cffc5` |
| `assets/mw06/fig-maquina-estados-pt.png` | `figuras/fig-maquina-estados-pt.png` | `69956ff3abd3cf53c4eb3c58cc4ad50c8cf67e3a9fef3e7239fdf9c9ac11f7bc` |
| `assets/mw06/fig-recuperacao-p4c-en.png` | `figuras/fig-recuperacao-p4c-en.png` | `95a2f91461a12e26bb62946657321052ed734204f96b9b91342993f5afb347b5` |
| `assets/mw06/fig-recuperacao-p4c-pt.png` | `figuras/fig-recuperacao-p4c-pt.png` | `dcaafb4cdfae92d63e3faa3370435afaa6d2e07d3023fc0f268dc0b300884653` |
| `assets/mw06/fig-totais-fisicos-en.png` | `figuras/fig-totais-fisicos-en.png` | `1b12b20fbfb41b4da0cbc7e4c1e1159d144e2777b7b2a5fe132e46e418b49c6d` |
| `assets/mw06/fig-totais-fisicos-pt.png` | `figuras/fig-totais-fisicos-pt.png` | `f0376b1131e348c385ac634fcbaea7c1b3dd95b507cc92d9db1e05753da8f814` |
| `validation/multiwan-mw06/results/mw06-figure-data.json` | `figuras/dados-figuras.json` | `28621d4c16ed973668bd34392d9a410d542e77b1578293e4e18ebce8a387d81d` |
