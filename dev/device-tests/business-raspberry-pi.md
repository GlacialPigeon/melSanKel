# Test na napravi: poslovna različica, Raspberry Pi 4

Navodila za chat: `dev/plan/handoff-business.md`. Rezultate vpisuje Claude iz izpisov, ki jih pošlje lastnik. Test različice `main` je v `raspberry-pi.md`.

| Polje | Vrednost |
|---|---|
| Datum | začeto 28. 12. 2026 |
| Sistem | Raspberry Pi OS Lite 64-bit (Debian 13) |
| Naprava | Raspberry Pi 4 (8 GB), zagon z USB SSD, kabel; ključ USB 32 GB za kopije strežnika; brez hladilnika in ventilatorja (naročena) |
| Veja | `feat/business`, `8902c74`; do konca kroga se koda na napravi ne menja |
| Izbire | DuckDNS, Tailscale, naslov rezerviran v usmerjevalniku, Nextcloud, Paperless in UrBackup (na SSD), ntfy in Telegram, Verified versions, kopije na ključ USB in na Sambo |
| **Rezultat** | v teku: A, B, C, D1 in D2 končani, naslednji je D3 |

Zakaj ta kombinacija: edina naprava arm64, edina s ključem USB, ki ga je mogoče izvleči med delovanjem, in edina, kjer so vse poslovne storitve skupaj na šibkejšem procesorju.

Pred začetkom:

- Če na napravi še teče namestitev z `main` (preizkus 7.16), se najprej odloči, ali se jo sme odstraniti.
- Če usmerjevalnik napravam pošilja naslov Raspberry Pi kot strežnik DNS, to najprej vrni na privzeto. Sicer med namestitvijo v omrežju ne dela internet.
- V Tailscale Admin izbriši staro napravo in stari Split DNS.

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| A1 | Ključ USB: ext4, zapis v `/etc/fstab` z `nofail`, `findmnt /mnt/server-backup` | ključ je priklopljen tudi po ponovnem zagonu | PASS, izpis |
| A2 | `bash install.sh snapshot` | posnetek je shranjen | PASS, izpis (639 paketov, 4460 datotek, 2 odprti vrati) |
| B1 | Korak 2: štetje pomnilnika | možnosti v `cmdline.txt`, ponovni zagon, nato `memory` v `cgroup.controllers` | PASS, izpis |
| B2 | Namestitev do konca z vsemi poslovnimi storitvami | vse slike obstajajo za arm64, zapiši, koliko časa traja | PASS, izpis; 13 storitev, z vprašanji približno ena ura; najdeno 1 do 7 |
| B3 | `free -h` in `sudo mlsk watch` eno uro po namestitvi | pomnilnika je dovolj, opozorilo o temperaturi je brez hladilnika pričakovano | PASS, izpis; na voljo 5,5 od 7,6 GiB, 78 °C, od zagona že upočasnjen zaradi vročine |
| B4 | `sudo mlsk selftest`, `mlsk status`, `cat ~/melSanKel-changes.txt` | 0 failed, v poročilu je tudi sprememba `cmdline.txt` | PASS, izpis; 39 passed, 1 warning (vročina), 0 failed; najdeno 8 do 10 |
| B5 | Telefon s Tailscale, brez WiFi | Vaultwarden se odpre | PASS, lastnik; mobilno omrežje in dostopna točka drugega telefona; tuj usmerjevalnik ni preizkušen |
| C1 | PDF v Paperless | besedilo se najde z iskanjem, zapiši, koliko časa traja | PASS, lastnik; sken ene strani, iskanje dela, čas ni izmerjen; šumniki v imenih najdeno 11 |
| C2 | Ključ USB izvlečen med delovanjem, nato `sudo mlsk backup now` | `Backup incomplete`, kopija je na Sambi, na SSD ne ostane nič | PASS, izpis; ključ odklopljen programsko (`authorized`), kopija samo na Sambi, `/mnt/server-backup` prazen. Fizični izvlek ni uspel, glej opombo o SSD |
| C3 | Ključ USB nazaj, nato `sudo mlsk backup now` | kopija je spet na obeh mestih | PASS, izpis; po vrnitvi ključa kopija spet na obeh mestih |
| C4 | Izpad elektrike (kabel ven) | storitve delajo, sporočilo pove vzrok, kopije so cele (`sudo mlsk backup verify`) | PASS, izpis in lastnik; sistem je izgubil SSD, nato napajalni kabel ven in noter: 13 storitev teče, 0 failed, sporočilo `It lost power or crashed before.`, obe kopiji prebrani in celi |
| D1 | Datoteka v Nextcloud, nato `sudo mlsk backup now` | obe kopiji sta preverjeni | PASS, izpis; PDF v Nextcloud, obe kopiji preverjeni, približno 6 minut |
| D2 | `bash install.sh uninstall`, ponovni zagon, `bash install.sh reset`, `bash install.sh snapshot diff` | razlik ni, tudi v `cmdline.txt` ne | PASS, izpis; razlik ni, `cmdline.txt` čist; ključ prestavljen na USB 2, `findmnt` v redu |
| D3 | `bash install.sh restore` s Sambe na tako izpraznjenem sistemu | `RESTORE COMPLETE`, 0 failed, datoteka, PDF in gesla so kot prej, telefon s Tailscale spet odpre Vaultwarden | |

UrBackup: kopije računalnikov ne gredo na ključ USB, ker so prevelike. Izberi SSD ali jih na tej napravi izpusti.

## Najdeno in popravljeno

| # | Kaj | Popravek |
|---|---|---|
| 1 | Vprašanje Extras ne pove, da se lahko vpiše več številk; lastnik je vpisal samo eno | potrjeno 28. 12. 2026, čaka na konec kroga: `Do you want any extras? You can enter more numbers, for example 1 2.`, v novi vrstici `You can add them later with: mlsk extra`. Test za `1 2 3`, `1,2,3`, `1, 2, 3` in `1,2, 3` (vse že dela) |
| 2 | Po prekinitvi začetnih vprašanj se shranjena izbira Extras ne pokaže | potrjeno 28. 12. 2026, čaka na konec kroga: razdelek `EXTRAS` z vrstico `Saved choice   Nextcloud, Paperless, UrBackup` |
| 3 | Korak 4 izpiše navodilo za rezervacijo naslova in gre takoj naprej | potrjeno 28. 12. 2026, čaka na konec kroga: `Is the address reserved in your router?`, `[1] Yes, continue`, `[2] Pause installation` |
| 4 | Korak 5 ne pove, kako ve, da domena vodi na strežnik | potrjeno 28. 12. 2026, čaka na konec kroga: `Checked with the DNS of your network: DOMENA leads to NASLOV` |
| 5 | Share, podan z imenom računalnika Windows: ime je vodilo na `169.254.x.x` (omrežna kartica brez povezave, verjetno izklopljen Tailscale), povezava ni uspela. Z naslovom IP dela | potrjeno 28. 12. 2026, čaka na konec kroga: `src/samba_name.py`: preskoči `169.254.x.x` in uporabi naslov, ki na vratih 445 odgovori; nato na napravi preizkusi share z imenom |
| 6 | Kopija: `Copying what changed in Nextcloud, it keeps running` izgine, vrstica po ustavitvi pa ima skoraj isto besedilo, zato je videti, kot da ustavljena storitev dela | potrjeno 28. 12. 2026, čaka na konec kroga: `Copied the files of Nextcloud while it was running` ostane na zaslonu, po ustavitvi `Copied the last changes in Nextcloud`; enako Paperless |
| 7 | Korak 8 tiho preskoči nameserver v Tailscale (Split DNS), kadar javni DNS vodi na strežnik. V omrežju, ki skriva zasebne naslove, se storitve ne bi odprle | potrjeno 28. 12. 2026, čaka na konec kroga: B33. Vrstici `Your devices find the services by name, no nameserver is needed` in `If they do not open in some other Wi-Fi: mlsk access dns`. Ukaz izpiše navodila (Nameserver, Restrict to domain) in ponudi `[1] Done, check it`, `[2] Cancel`; naslov `NAMESERVER IN TAILSCALE`, uvod `Some routers hide addresses of a home network. This nameserver helps there.` |
| 8 | Zasedenosti diska s kopijami ne spremlja nič: ne `mlsk watch`, ne `mlsk status`, ne Homepage | potrjeno 28. 12. 2026, čaka na konec kroga: zasedenost in opozorilo v `watch` in `status`, kadar je to ločen disk; na Homepage samo, če izvlečen ključ ne povzroči težav (najprej preizkusi) |
| 9 | `A phone needs Tailscale to reach your services` ne drži doma (`src/final_summary.py`, `scripts/phones.sh`) | potrjeno 28. 12. 2026, čaka na konec kroga: `At home a phone reaches your services by itself. Away from home it needs Tailscale.`; stavek o ntfy odpade |
| 10 | `melSanKel-changes.txt` ne pove, kje so kopije | potrjeno 28. 12. 2026, čaka na konec kroga: pod `FOLDERS` mapa s kopijami in `the backups, they stay after the uninstall` |
| 11 | Paperless pri `slv+eng` izgubi šumnike v imenih. Isti sken: samo `slv` prebere vse pravilno, `slv+eng` ne, model `best` ni boljši. Na napravi nastavljeno `slv` v Configuration, OCR Settings, in Reprocess: lastnik potrdil veliko boljši rezultat | potrjeno 28. 12. 2026, čaka na konec kroga: `In which language are most of your documents?`, `One language is best. With more, letters such as č or ß can get lost in scans.`, primer samo `Slovenian`, tudi v `docs/answers.md` |
| 12 | `mlsk status` po ponovnem zagonu in več kopijah zapored pravi `The checks of the server do not run`, čeprav časovnik dela. Vsa štiri preverjanja od zagona so se preskočila, ker je takrat tekla kopija (izpis `journalctl`). Med dolgo kopijo strežnik zato ostane brez preverjanj | potrjeno 29. 12. 2026, čaka na konec kroga: preskočeno preverjanje šteje kot znak, da časovnik dela (`status`, `doctor`, `selftest`), po koncu kopije se preverjanje zažene takoj |
| 13 | `mlsk status`: pri cilju, ki ni uspel, je zadnja kopija samo z datumom, brez ure | potrjeno 29. 12. 2026, čaka na konec kroga: `last time 2026-12-29 03:06` |
| 14 | Po nepopolni kopiji sporočilo `Backup finished` ne pove, da je težava odpravljena (loči se samo po stopnji) | potrjeno 29. 12. 2026, čaka na konec kroga: samo po prejšnji nepopolni kopiji druga vrstica `The local folder works again.` (`src/backup_run.py`, `report`) |
| 15 | Sporočilo `Disk errors in the system log` ne pove, kateri disk ima napake. Tu sta bili 2 napaki na ključu (`sdb1`) zaradi programskega odklopa pri C2, na SSD nobene (izpis `dmesg`) | potrjeno 29. 12. 2026, čaka na konec kroga: disk za kopije: `The system log shows 2 errors of the backup disk (sdb, DataTraveler 3.0).` in `They also appear when it is unplugged while in use. If there are more errors, replace it.`; drugi diski: `The system log shows 2 errors of the system disk (sda, NVMe31).` in `Check that you have a backup. If there are more errors, replace the disk.` (`src/watch.py`, `check_io_errors`) |
| 16 | Share, vpisan z mapo `melSanKel_backups` na koncu, dobi to mapo še enkrat (`melSanKel_backups/melSanKel_backups/...`). Kopije se začnejo na novem mestu, stare ostanejo in se ne brišejo več (najdeno v kodi po vprašanju lastnika) | potrjeno 29. 12. 2026, čaka na konec kroga: če se pot konča z `melSanKel_backups` ali z mapo tega strežnika, se ne doda še enkrat; Samba in SFTP, brez spremembe besedil |

Pri obnovi (D3) preveri še, ali je Paperless obdržal jezik `slv`, ki je nastavljen v njem samem, in Sambo vpiši z naslovom IP.

Nočna samodejna kopija 29. 12. 2026 ob 03:06 je uspela na obeh mestih.

SSD: ko je lastnik med delovanjem izvlekel ključ USB, je sistem izgubil tudi SSD (`Input/output error`, `sudo: command not found`). Oba sta bila na sosednjih priključkih USB 3. Programski odklop ključa SSD ne zmoti, zato je vzrok verjetno priključek, kabel ali napajanje, ne melSanKel. Ključa ne izvleci med delovanjem; pri D2 ga pri izklopljeni napravi prestavi na priključek USB 2.
