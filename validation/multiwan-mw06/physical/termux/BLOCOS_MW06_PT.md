# MW06 — Blocos consolidados do Termux (piloto físico)

> **SUBSTITUÍDO (2026-12-12):** os blocos B e C abaixo dependem de `ip addr` (netlink), negado pelo Android 15.
> Use `BLOCO_UNICO_PT.txt` + `mw06-phone-run.sh` (enviado pelo orquestrador). O Bloco A continua válido e já foi
> executado. Mantido apenas como registro.

Use junto com `physical\windows\mw06_orquestrador.py`: o orquestrador indica quando rodar cada bloco. Copie cada
bloco **inteiro** para o Termux. Os blocos nunca exibem o segredo nem o IP.

## BLOCO A — preparo, conferência do pacote e smoke test (após o Taildrop do pacote)

```bash
pkg update -y && pkg install -y python unzip coreutils iproute2 findutils
[ -d ~/storage/downloads ] || termux-setup-storage
f(){ find -L ~/storage/downloads -maxdepth 2 -name "$1" -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-; }
mkdir -p ~/mw06 && cd ~/mw06 && cp "$(f 'mw06-termux-package.zip')" mw06-termux-package.zip && cp "$(f 'mw06-termux-package.zip.sha256')" mw06-termux-package.zip.sha256 && sha256sum -c mw06-termux-package.zip.sha256 && rm -rf pkg && unzip -q mw06-termux-package.zip -d pkg && python -I -B pkg/vendor/mw05e-tools-v3/mw05e_manifest.py verify pkg && python -I -B pkg/physical/termux/smoke_test.py && { ip -o -4 addr show 2>/dev/null | awk '$2 ~ /^tun/ {print "interface Tailscale OK:", $2}'; }
```

Esperado: `OK` no sha256sum, `mismatched=[] missing=[] ... unlisted=[]`, `SMOKE PASS` e `interface Tailscale OK`.
(Se `termux-setup-storage` pedir permissão, aceite e rode o bloco de novo.)

## BLOCO B — segredo temporário + servidor (após o orquestrador enviar o segredo)

```bash
cd ~/mw06 && S="$(find -L ~/storage/downloads -maxdepth 2 -name 'mw06-secret*.txt' -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-)" && K="$(head -c 64 "$S")" && find -L ~/storage/downloads -maxdepth 2 -name 'mw06-secret*.txt' -exec rm -f {} + && [ -z "$(find -L ~/storage/downloads -maxdepth 2 -name 'mw06-secret*.txt')" ] && echo "segredo lido e APAGADO da pasta Download" && IP="$(ip -o -4 addr show 2>/dev/null | awk '$2 ~ /^tun/ {split($4,x,"/"); print x[1]; exit}')" && MW05E_SECRET="$K" bash pkg/physical/termux/run_server.sh new "$IP"; unset K S IP
```

- O segredo existe só na memória do servidor (`MW05E_SECRET` vale apenas para esse processo e é removido do
  ambiente pelo servidor na leitura); o arquivo recebido é apagado **antes** de o servidor subir.
- O IP é lido da interface `tun*` (Tailscale) e não é exibido.
- Confira: o fingerprint impresso pelo servidor **igual** ao mostrado no Windows; `PORT 47006`.
- Deixe o Termux aberto, em primeiro plano. Não pare o servidor até o orquestrador pedir.

## BLOCO C — verificação (após Ctrl+C no servidor, quando o orquestrador pedir)

```bash
cd ~/mw06 && Z="$(find -L ~/storage/downloads -maxdepth 2 -name 'mw06-client-evidence-*.zip' -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-)" && cp "$Z" . && cp "$(find -L ~/storage/downloads -maxdepth 2 -name "$(basename "$Z").sha256" | head -1)" . && bash pkg/physical/termux/run_verify.sh "$(basename "$Z")"
```

Ao final, `Download/mw06-verify-<UTC>.zip` e `.sha256` foram criados. No Android: app **Arquivos** → Download →
selecione os dois → **Compartilhar → Tailscale →** o PC Windows. Depois pressione ENTER no orquestrador.

## Se algo falhar
- Servidor caiu ou o Android fechou o Termux: anote o horário. Como o arquivo do segredo já foi apagado, **não**
  há `resume` neste experimento: encerre o orquestrador (Ctrl+C) e comece um experimento novo (ele gera outro
  segredo; use `--skip-package-send`). O evento fica registrado como anomalia, não como resultado.
- `REFUSED ... tun*`: confira se o Tailscale está conectado no telefone.
