# Test na napravi: poslovna različica, Debian 13 VM

Veliki preizkus iz točke 10 načrta (`dev/plan/business.md`): čista namestitev z vsem vklopljenim, v dveh krogih. Rezultate vpisuje Claude iz izpisov, ki jih pošlje lastnik.

| Polje | Vrednost |
|---|---|
| Datum | |
| Sistem | Debian 13 (trixie) brez namizja, samo strežnik SSH in običajna orodja |
| Naprava | VM v Hyper-V, External switch, 4 jedra, 8 GB stalnega pomnilnika (Dynamic Memory izklopljen), sistemski disk 100 GB, drugi disk 100 GB (kopije računalnikov), tretji disk 50 GB (kopije strežnika) |
| Veja | `feat/business` |
| Izbire, 1. krog | brez domene (samo lokalno omrežje), dostop od zunaj: ne zdaj, ntfy in Telegram, Nextcloud, Paperless in UrBackup, Verified versions, kopije na `/mnt/server-backup` in na Sambo |
| Izbire, 2. krog | lastna domena v Cloudflare, dostop od zunaj prek Cloudflare, Latest versions, drugo enako |
| **Rezultat** | |

Dva kroga (odločitev lastnika 27. 12. 2026): najprej to, kar je na GitHubu že preizkušeno (P16), nato Cloudflare. Med njima se VM vrne na Checkpoint, ker domene po namestitvi ni mogoče zamenjati. Tako napaka v prvem krogu ne more biti posledica Cloudflare.

V zapis in v pogovor ne sodijo gesla, žetoni, obnovitveni ključ, prava domena in e-naslovi. V zapisu je domena `example.com`.

## Priprava

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| A1 | Domena v Cloudflare | piše `Active` | PASS, lastnik, 27. 12. 2026 |
| A2 | Drugi disk za kopije računalnikov (`/mnt/backup`) in tretji za kopije strežnika (`/mnt/server-backup`): ext4, zapis v `/etc/fstab` | `findmnt` pokaže oba | |
| A3 | `bash install.sh snapshot` | posnetek je shranjen | |
| A4 | Posnetek VM v Hyper-V (Checkpoint) | vrnitev na čist sistem brez nove namestitve | |

## 1. krog: samo lokalno omrežje

DNS v usmerjevalniku ostane, kot je, ker isti internet uporabljajo tudi drugi. Strežnik kot DNS dobi samo preizkusni računalnik z Windows.

### Namestitev

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| B1 | Vprašanja na začetku | razumljiva brez razlage | |
| B2 | Korak 5: DNS na računalniku z Windows | `nslookup vault.office.home.arpa` pokaže naslov VM | |
| B3 | Korak 5: potrdilo na računalniku z Windows | `https://vault.office.home.arpa` se odpre brez opozorila | |
| B4 | Korak 7: računi, Telegram | gesla so v Vaultwardnu, poskusno sporočilo pride na oba kanala | |
| B5 | Korak 9: `/mnt/server-backup` in Samba | brez opozorila o istem disku, obe kopiji sta preverjeni | |
| B6 | `sudo mlsk selftest` | 0 failed | |

### Osebe

Dve poskusni osebi, ena skupina. Pošta ostane na strežniku, vabila so v Mailpitu.

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| C1 | `mlsk people` | osebi in skupina so na seznamu | |
| C2 | `mlsk people apply` | računi v Vaultwardnu, Nextcloudu in Paperlessu, vabilo je v Mailpitu | |
| C3 | Oseba sprejme vabilo, nato `mlsk people confirm` | v Vaultwardnu vidi svoja gesla in gesla skupine | |
| C4 | Oseba se prijavi v Nextcloud in Paperless | vidi mapo in dokumente svoje skupine, drugih ne | |
| C5 | `mlsk people remove IME` | oseba ne pride nikamor več | |
| C6 | `mlsk people delete IME` | datoteke dobi druga oseba | |

### Dokumenti in računalniki

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| D1 | `sudo mlsk scanner on`, PDF v mapo z Windows | dokument je v Paperlessu, besedilo se najde z iskanjem | |
| D2 | `mlsk computer add IME`, program na računalniku z Windows | računalnik je na seznamu, prva kopija uspe | |
| D3 | Obnova ene datoteke iz kopije računalnika | datoteka je enaka | |

### Kopije, obnova, zgodovina in odstranitev

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| E1 | `sudo mlsk backup now` | obe kopiji sta preverjeni | |
| E2 | Izbris datoteke v Nextcloudu, nato obnova samo Nextclouda s `sudo mlsk backup restore` | datoteka je spet tam, druge storitve so ostale enake | |
| E3 | `sudo mlsk backup undo` | Nextcloud je tak kot pred obnovo | |
| E4 | Tretji disk odklopljen (`sudo umount /mnt/server-backup`), nato `sudo mlsk backup now` | javi, da disk ni priklopljen (`Backup incomplete`), kopija je na Sambi, na sistemskem disku ne ostane nič; po `sudo mount /mnt/server-backup` je naslednja kopija spet na obeh | |
| E5 | `mlsk people history` in `mlsk history` | vse od zgoraj je zapisano, z imenom tistega, ki je to naredil | |
| E6 | `mlsk handover` | stran je razumljiva nekomu, ki strežnika ne pozna | |
| E7 | Ponovni zagon VM | vse storitve delajo, `sudo mlsk selftest` ima 0 failed | |
| E8 | `bash install.sh uninstall`, `bash install.sh reset`, `bash install.sh snapshot diff` | razlik ni | |

## 2. krog: lastna domena in Cloudflare

Začne se s Checkpointom iz A4. DNS na računalniku z Windows gre nazaj na samodejno.

### Namestitev

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| F1 | Korak 5: prvi žeton | žeton je sprejet, zapisa za domeno sta narejena, certifikat velja | |
| F2 | Korak 5: usmerjevalnik (P4) | če zavrne zasebni naslov, pove, katero domeno dodati med izjeme | |
| F3 | Korak 8: drugi žeton in izbira storitev (P5) | predor je povezan, pogled od zunaj uspe | |
| F4 | `sudo mlsk selftest` | 0 failed | |

### Dostop od zunaj

Telefon brez WiFi, samo mobilni podatki, brez Tailscale.

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| G1 | Izbrane storitve v brskalniku telefona | odprejo se | |
| G2 | Naslov storitve, ki ni izbrana, na primer Pi-hole | stran 404 | |
| G3 | Aplikacije Bitwarden, Nextcloud in ntfy na telefonu | prijava uspe, obvestilo pride | |
| G4 | Datoteka nad 100 MB z aplikacijo Nextcloud | se prenese v celoti | |
| G5 | `mlsk logs vaultwarden` po prijavi s telefona | naslov telefona, ne naslov strežnika | |
| G6 | `mlsk access`: ena storitev manj | ta od zunaj ni več dosegljiva, doma dela naprej | |

### Pošta

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| H1 | `sudo mlsk mail on`, `sudo mlsk mail test` | sporočilo pride v pravi nabiralnik, ne med neželeno pošto | |
| H2 | `mlsk people apply` z osebo, ki ima pravi e-naslov | vabilo pride po pošti, oseba ga sprejme od zunaj | |
| H3 | `sudo mlsk mail devices on`, sporočilo tiskalnika ali kamere, če je na voljo | sporočilo pride | |

### Nov strežnik

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| I1 | Čist VM (Checkpoint iz A4), `bash install.sh restore` s Sambe | storitve, osebe in dostop od zunaj delajo kot prej | |

## Najdeno in popravljeno

| # | Kaj | Popravek |
|---|---|---|
| 1 | Najdeno v kodi 27. 12. 2026, še pred testom: brez diska za lokalne kopije se kopija ustavi v celoti, tudi na Sambo ne pride nič. Sporočilo `Backup failed` pride. | popravljeno 27. 12. 2026 (potrdil lastnik): kopija se naredi na strežniku, prenese na druge cilje in izbriše |
