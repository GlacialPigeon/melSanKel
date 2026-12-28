# Test na napravi: poslovna različica, pravi računalnik z Ubuntujem 26.04

Navodila za chat: `dev/plan/handoff-business.md`. Rezultate vpisuje Claude iz izpisov, ki jih pošlje lastnik.

| Polje | Vrednost |
|---|---|
| Datum | |
| Sistem | Ubuntu 26.04 LTS, predlog: z namizjem |
| Naprava | zapiši procesor, pomnilnik, diske in omrežno kartico |
| Veja | `feat/business` |
| Izbire (predlog) | lastna domena v Cloudflare, dostop prek Tailscale, vse poslovne storitve, ntfy in Telegram, kopije lokalno in na Sambo |
| **Rezultat** | |

Zakaj ta kombinacija: lastna domena s Tailscale se drugje ne testira, sistem z namizjem pa sploh še ni bil preizkušen (točka 8.7 starega načrta).

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| A1 | `lsblk -f`, časovni pas, SSH vklopljen | zapisano, na diskih ni ničesar, kar bi še potreboval | |
| A2 | `bash install.sh snapshot` | posnetek je shranjen | |
| B1 | Naslov strežnika prek NetworkManager | seja SSH se vrne na izbranem naslovu, omrežje v nastavitvah namizja dela | |
| B2 | Korak 5: žeton, zapisa za domeno | certifikat velja | |
| B3 | Korak 8: Tailscale | prijava in pot do strežnika sta potrjeni | |
| B4 | `sudo mlsk watch` | opozori, da gre računalnik lahko spat; po ukazu, ki ga predlaga, opozorilo izgine | |
| B5 | `sudo mlsk selftest`, `mlsk status`, `cat ~/melSanKel-changes.txt` | 0 failed, poročilo je razumljivo | |
| B6 | Računalnik eno uro pri miru brez prijave | storitve so ves čas dosegljive | |
| B7 | Telefon s Tailscale, brez WiFi | Vaultwarden se odpre | |
| C1 | Datoteka, PDF, kopija, čist sistem in `bash install.sh restore` s Sambe | `RESTORE COMPLETE`, 0 failed, vse je kot prej | |
| C2 | `bash install.sh uninstall`, `bash install.sh reset`, `bash install.sh snapshot diff` | razlik ni, omrežje in spanje sta taka kot prej | |

## Najdeno in popravljeno

| # | Kaj | Popravek |
|---|---|---|
