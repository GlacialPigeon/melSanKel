# Test na napravi: poslovna različica, Raspberry Pi 4

Navodila za chat: `dev/plan/handoff-business.md`. Rezultate vpisuje Claude iz izpisov, ki jih pošlje lastnik. Test različice `main` je v `raspberry-pi.md`.

| Polje | Vrednost |
|---|---|
| Datum | |
| Sistem | Raspberry Pi OS Lite 64-bit (Debian 13) |
| Naprava | Raspberry Pi 4 (8 GB), zagon z USB SSD, kabel; ključ USB (32 ali 64 GB) za kopije strežnika |
| Veja | `feat/business` |
| Izbire (predlog) | DuckDNS, Tailscale, vse poslovne storitve, ntfy in Telegram, kopije na ključ USB in na Sambo |
| **Rezultat** | |

Zakaj ta kombinacija: edina naprava arm64, edina s ključem USB, ki ga je mogoče izvleči med delovanjem, in edina, kjer so vse poslovne storitve skupaj na šibkejšem procesorju.

Pred začetkom:

- Če na napravi še teče namestitev z `main` (preizkus 7.16), se najprej odloči, ali se jo sme odstraniti.
- Če usmerjevalnik napravam pošilja naslov Raspberry Pi kot strežnik DNS, to najprej vrni na privzeto. Sicer med namestitvijo v omrežju ne dela internet.
- V Tailscale Admin izbriši staro napravo in stari Split DNS.

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| A1 | Ključ USB: ext4, zapis v `/etc/fstab` z `nofail`, `findmnt /mnt/server-backup` | ključ je priklopljen tudi po ponovnem zagonu | |
| A2 | `bash install.sh snapshot` | posnetek je shranjen | |
| B1 | Korak 2: štetje pomnilnika | možnosti v `cmdline.txt`, ponovni zagon, nato `memory` v `cgroup.controllers` | |
| B2 | Namestitev do konca z vsemi poslovnimi storitvami | vse slike obstajajo za arm64, zapiši, koliko časa traja | |
| B3 | `free -h` in `sudo mlsk watch` eno uro po namestitvi | pomnilnika je dovolj, opozorilo o temperaturi je brez hladilnika pričakovano | |
| B4 | `sudo mlsk selftest`, `mlsk status`, `cat ~/melSanKel-changes.txt` | 0 failed, v poročilu je tudi sprememba `cmdline.txt` | |
| B5 | Telefon s Tailscale, brez WiFi | Vaultwarden se odpre | |
| C1 | PDF v Paperless | besedilo se najde z iskanjem, zapiši, koliko časa traja | |
| C2 | Ključ USB izvlečen med delovanjem, nato `sudo mlsk backup now` | `Backup incomplete`, kopija je na Sambi, na SSD ne ostane nič | |
| C3 | Ključ USB nazaj, nato `sudo mlsk backup now` | kopija je spet na obeh mestih | |
| C4 | Izpad elektrike (kabel ven) | storitve delajo, sporočilo pove vzrok, kopije so cele (`sudo mlsk backup verify`) | |
| D1 | Datoteka v Nextcloud, nato `sudo mlsk backup now` | obe kopiji sta preverjeni | |
| D2 | `bash install.sh uninstall`, ponovni zagon, `bash install.sh reset`, `bash install.sh snapshot diff` | razlik ni, tudi v `cmdline.txt` ne | |
| D3 | `bash install.sh restore` s Sambe na tako izpraznjenem sistemu | `RESTORE COMPLETE`, 0 failed, datoteka, PDF in gesla so kot prej, telefon s Tailscale spet odpre Vaultwarden | |

UrBackup: kopije računalnikov ne gredo na ključ USB, ker so prevelike. Izberi SSD ali jih na tej napravi izpusti.

## Najdeno in popravljeno

| # | Kaj | Popravek |
|---|---|---|
