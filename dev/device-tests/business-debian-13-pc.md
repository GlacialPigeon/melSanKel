# Test na napravi: poslovna različica, pravi računalnik z Debianom 13

Navodila za chat: `dev/plan/handoff-business.md`. Rezultate vpisuje Claude iz izpisov, ki jih pošlje lastnik.

| Polje | Vrednost |
|---|---|
| Datum | |
| Sistem | Debian 13 (trixie), zapiši, ali ima namizje |
| Naprava | zapiši procesor, pomnilnik, diske in omrežno kartico |
| Veja | `feat/business` |
| Izbire (predlog) | lastna domena v Cloudflare, dostop prek Cloudflare, vse poslovne storitve, ntfy in Telegram, kopije na drug disk in na Sambo |
| **Rezultat** | |

Zakaj ta kombinacija: najbližje strežniku pri stranki. Tu je mogoče preveriti prave diske, temperaturo in izpad elektrike, česar VM ne pokaže.

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| A1 | Zagon UEFI, `lsblk -f`, časovni pas | zapisano, na diskih ni ničesar, kar bi še potreboval | |
| A2 | `bash install.sh snapshot` | posnetek je shranjen | |
| B1 | Izbira diska za podatke, če jih je več | pokaže prave diske in opozori, če bi bila kopija na istem disku kot podatki | |
| B2 | Naslov strežnika (ifupdown brez namizja, NetworkManager z namizjem) | seja SSH se vrne na izbranem naslovu | |
| B3 | Korak 5 in 8: žetona in izbira storitev | certifikat velja, predor je povezan | |
| B4 | `sudo mlsk selftest`, `mlsk status`, `cat ~/melSanKel-changes.txt` | 0 failed, poročilo je razumljivo | |
| B5 | `sudo mlsk watch` | zdravje diska (SATA ali NVMe) je prebrano, ne preskočeno; temperatura procesorja je prava | |
| B6 | Telefon na mobilnih podatkih | izbrane storitve se odprejo, druge ne | |
| C1 | Računalnik z Windows prek `mlsk computer add IME`, prva kopija prek pravega omrežja | uspe, zapiši hitrost | |
| C2 | Izpad elektrike med delom (kabel ven) | storitve delajo, sporočilo pove vzrok, `sudo mlsk backup verify` je cel | |
| C3 | Ena nočna kopija po urniku | sporočila ni, ker je uspela; `mlsk status` pokaže nov čas | |
| D1 | Datoteka, PDF, kopija, čist sistem in `bash install.sh restore` s Sambe | `RESTORE COMPLETE`, 0 failed, vse je kot prej, tudi dostop od zunaj | |
| D2 | `bash install.sh uninstall`, `bash install.sh reset`, `bash install.sh snapshot diff` | razlik ni | |

## Najdeno in popravljeno

| # | Kaj | Popravek |
|---|---|---|
