# Test na napravi: poslovna različica, Debian 13 VM

Veliki preizkus iz točke 10 načrta (`dev/plan/business.md`): ena čista namestitev z vsem vklopljenim. Rezultate vpisuje Claude iz izpisov, ki jih pošlje lastnik.

| Polje | Vrednost |
|---|---|
| Datum | |
| Sistem | Debian 13 (trixie) brez namizja, samo strežnik SSH in običajna orodja |
| Naprava | VM v Hyper-V, External switch, 4 jedra, 8 GB stalnega pomnilnika (Dynamic Memory izklopljen), disk 100 GB, drugi disk 100 GB |
| Veja | `feat/business` |
| Izbire | lastna domena v Cloudflare, dostop od zunaj prek Cloudflare, ntfy in Telegram, Nextcloud, Paperless in UrBackup, Latest versions, kopije v lokalno mapo in na Sambo |
| **Rezultat** | |

Kaj je že preizkušeno na GitHubu (P16): enaka namestitev z lokalno domeno, osebe, kopija, obnova, odstranitev in nov strežnik iz kopije. Tukaj je pomembno predvsem tisto, česar tam ni: Cloudflare, usmerjevalnik, telefoni, Windows, pošta, Telegram in Samba.

V zapis in v pogovor ne sodijo gesla, žetoni, obnovitveni ključ, prava domena in e-naslovi. V zapisu je domena `example.com`.

## A. Pred namestitvijo

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| A1 | Domena v Cloudflare | piše `Active` | |
| A2 | Drugi disk za kopije računalnikov: ext4, `/mnt/backup`, zapis v `/etc/fstab` | `findmnt /mnt/backup` ga pokaže | |
| A3 | `bash install.sh snapshot` | posnetek je shranjen | |
| A4 | Posnetek VM v Hyper-V (Checkpoint) | vrnitev na čist sistem brez nove namestitve | |

## B. Namestitev

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| B1 | Vprašanja na začetku | razumljiva brez razlage | |
| B2 | Korak 5: prvi žeton | žeton je sprejet, zapisa za domeno sta narejena, certifikat velja | |
| B3 | Korak 5: usmerjevalnik (P4) | če zavrne zasebni naslov, pove, katero domeno dodati med izjeme | |
| B4 | Korak 7: računi, Telegram | gesla so v Vaultwardnu, poskusno sporočilo pride na oba kanala | |
| B5 | Korak 8: drugi žeton in izbira storitev (P5) | predor je povezan, pogled od zunaj uspe | |
| B6 | Korak 9: lokalna mapa in Samba | obe kopiji sta preverjeni | |
| B7 | `sudo mlsk selftest` | 0 failed | |

## C. Dostop od zunaj

Telefon brez WiFi, samo mobilni podatki, brez Tailscale.

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| C1 | Izbrane storitve v brskalniku telefona | odprejo se | |
| C2 | Naslov storitve, ki ni izbrana, na primer Pi-hole | stran 404 | |
| C3 | Aplikacije Bitwarden, Nextcloud in ntfy na telefonu | prijava uspe, obvestilo pride | |
| C4 | Datoteka nad 100 MB z aplikacijo Nextcloud | se prenese v celoti | |
| C5 | `mlsk logs vaultwarden` po prijavi s telefona | naslov telefona, ne naslov strežnika | |
| C6 | `mlsk access`: ena storitev manj | ta od zunaj ni več dosegljiva, doma dela naprej | |

## D. Osebe

Dve poskusni osebi s pravima e-naslovoma, ena skupina.

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| D1 | `mlsk people` | osebi in skupina so na seznamu | |
| D2 | `sudo mlsk mail on`, `sudo mlsk mail test` | sporočilo pride v pravi nabiralnik, ne med neželeno pošto | |
| D3 | `mlsk people apply` | računi v Vaultwardnu, Nextcloudu in Paperlessu, vabilo pride po pošti | |
| D4 | Oseba sprejme vabilo, nato `mlsk people confirm` | v Vaultwardnu vidi svoja gesla in gesla skupine | |
| D5 | Oseba se prijavi v Nextcloud in Paperless | vidi mapo in dokumente svoje skupine, drugih ne | |
| D6 | `mlsk people remove IME` | oseba ne pride nikamor več | |
| D7 | `mlsk people delete IME` | datoteke dobi druga oseba | |

## E. Dokumenti in računalniki

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| E1 | `sudo mlsk scanner on`, PDF v mapo z Windows | dokument je v Paperlessu, besedilo se najde z iskanjem | |
| E2 | `sudo mlsk mail devices on`, sporočilo tiskalnika ali kamere, če ga imaš | sporočilo pride | |
| E3 | `mlsk computer add IME`, program na računalniku z Windows | računalnik je na seznamu, prva kopija uspe | |
| E4 | Obnova ene datoteke iz kopije računalnika | datoteka je enaka | |

## F. Kopije, obnova in zgodovina

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| F1 | `sudo mlsk backup now` | obe kopiji sta preverjeni | |
| F2 | Izbris datoteke v Nextcloudu, nato obnova samo Nextclouda s `sudo mlsk backup restore` | datoteka je spet tam, druge storitve so ostale enake | |
| F3 | `sudo mlsk backup undo` | Nextcloud je tak kot pred obnovo | |
| F4 | `mlsk people history` in `mlsk history` | vse od zgoraj je zapisano, z imenom tistega, ki je to naredil | |
| F5 | `mlsk handover` | stran je razumljiva nekomu, ki strežnika ne pozna | |
| F6 | Ponovni zagon VM | vse storitve delajo, `sudo mlsk selftest` ima 0 failed | |

## G. Nov strežnik in odstranitev

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| G1 | Čist VM (Checkpoint iz A4), `bash install.sh restore` s Sambe | storitve, osebe in dostop od zunaj delajo kot prej | |
| G2 | `bash install.sh uninstall`, `bash install.sh reset`, `bash install.sh snapshot diff` | razlik ni | |

## Najdeno in popravljeno

| # | Kaj | Popravek |
|---|---|---|
