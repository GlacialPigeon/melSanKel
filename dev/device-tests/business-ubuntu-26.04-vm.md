# Test na napravi: poslovna različica, Ubuntu Server 26.04 VM

Navodila za chat: `dev/plan/handoff-business.md`. Rezultate vpisuje Claude iz izpisov, ki jih pošlje lastnik.

| Polje | Vrednost |
|---|---|
| Datum | |
| Sistem | Ubuntu Server 26.04 LTS brez namizja |
| Naprava | VM v Hyper-V, External switch, 4 jedra, 8 GB stalnega pomnilnika, diski kot pri Debian VM |
| Veja | `feat/business` |
| Izbire (predlog) | brez domene, samo to omrežje; nič od zunaj; vse poslovne storitve; ntfy in Telegram; kopije na `/mnt/server-backup` in na Sambo |
| **Rezultat** | |

Zakaj ta kombinacija: na Ubuntuju `systemd-resolved` že uporablja vrata 53 na 127.0.0.x, omrežje ureja netplan. Lokalni način pa edini potrebuje lastno potrdilo na napravah. Ta test nadomesti 3. krog na Debian VM.

DNS strežnika dobi samo preizkusni računalnik z Windows, na koncu gre nazaj na samodejno.

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| A1 | Časovni pas `Europe/Ljubljana` pred namestitvijo | ure v sporočilih so prave (Ubuntu Server ima privzeto UTC) | |
| A2 | `bash install.sh snapshot`, nato Checkpoint `pred namestitvijo` | posnetek je shranjen | |
| B1 | Naslov strežnika prek netplan | seja SSH se vrne na izbranem naslovu | |
| B2 | Korak 5: DNS na računalniku z Windows | `nslookup vault.office.home.arpa` pokaže naslov VM | |
| B3 | Korak 5: potrdilo na računalniku z Windows | `https://vault.office.home.arpa` se odpre brez opozorila | |
| B4 | Potrdilo na telefonu v domačem WiFi | Vaultwarden in Nextcloud se odpreta v brskalniku in v aplikaciji | |
| B5 | `sudo mlsk selftest`, `mlsk status`, `cat ~/melSanKel-changes.txt` | 0 failed, poročilo je razumljivo | |
| C1 | Datoteka v Nextcloud, PDF v Paperless, `sudo mlsk backup now` | obe kopiji sta preverjeni | |
| C2 | Checkpoint, nato `bash install.sh restore` s Sambe | `RESTORE COMPLETE`, 0 failed | |
| C3 | Datoteka, PDF, gesla in potrdilo | vse je kot prej, računalnik in telefon ne potrebujeta novega potrdila | |
| D1 | Ponovni zagon in izklop VM (`Stop-VM -TurnOff`) | storitve delajo, sporočilo pove vzrok | |
| D2 | `bash install.sh uninstall`, `bash install.sh reset`, `bash install.sh snapshot diff` | razlik ni, netplan je tak kot prej | |

## Najdeno in popravljeno

| # | Kaj | Popravek |
|---|---|---|
