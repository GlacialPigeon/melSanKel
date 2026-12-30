# Test na napravi: poslovna različica, Raspberry Pi 4

Navodila za chat: `dev/plan/handoff-business.md`. Rezultate vpisuje Claude iz izpisov, ki jih pošlje lastnik. Test različice `main` je v `raspberry-pi.md`.

| Polje | Vrednost |
|---|---|
| Datum | začeto 28. 12. 2026 |
| Sistem | Raspberry Pi OS Lite 64-bit (Debian 13) |
| Naprava | Raspberry Pi 4 (8 GB), zagon z USB SSD, kabel; ključ USB 32 GB za kopije strežnika; brez hladilnika in ventilatorja (naročena) |
| Veja | `feat/business`, `8902c74`; do konca kroga se koda na napravi ne menja |
| Izbire | DuckDNS, Tailscale, naslov rezerviran v usmerjevalniku, Nextcloud, Paperless in UrBackup (na SSD), ntfy in Telegram, Verified versions, kopije na ključ USB in na Sambo |
| **Rezultat** | **PASS**, vsi koraki od A1 do D3 na `8902c74`; po popravkih ostane preverjanje spodaj |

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
| D3 | `bash install.sh restore` s Sambe na tako izpraznjenem sistemu | `RESTORE COMPLETE`, 0 failed, datoteka, PDF in gesla so kot prej, telefon s Tailscale spet odpre Vaultwarden | PASS, lastnik in izpis: podatki, gesla in jezik `slv` v Paperless kot prej, telefon brez WiFi odpre Vaultwarden, obvestila pridejo; 39 passed, 1 warning (vročina, 81 °C), 0 failed; kopija po obnovi na obeh mestih |

UrBackup: kopije računalnikov ne gredo na ključ USB, ker so prevelike. Izberi SSD ali jih na tej napravi izpusti.

## Najdeno in popravljeno

| # | Kaj | Popravek |
|---|---|---|
| 1 | Vprašanje Extras ne pove, da se lahko vpiše več številk; lastnik je vpisal samo eno | potrjeno 28. 12. 2026, popravljeno v `9170fb1`: `Do you want any extras? You can enter more numbers, for example 1 2.`, v novi vrstici `You can add them later with: mlsk extra`. Test za `1 2 3`, `1,2,3`, `1, 2, 3` in `1,2, 3` (vse že dela) |
| 2 | Po prekinitvi začetnih vprašanj se shranjena izbira Extras ne pokaže | potrjeno 28. 12. 2026, popravljeno v `5465178`: razdelek `EXTRAS` z vrstico `Saved choice   Nextcloud, Paperless, UrBackup` |
| 3 | Korak 4 izpiše navodilo za rezervacijo naslova in gre takoj naprej | potrjeno 28. 12. 2026, popravljeno v `7f22b62`: `Is the address reserved in your router?`, `[1] Yes, continue`, `[2] Pause installation` |
| 4 | Korak 5 ne pove, kako ve, da domena vodi na strežnik | potrjeno 28. 12. 2026, popravljeno v `59def79`: `Checked with the DNS of your network: DOMENA leads to NASLOV` |
| 5 | Share, podan z imenom računalnika Windows: ime je vodilo na `169.254.x.x` (omrežna kartica brez povezave, verjetno izklopljen Tailscale), povezava ni uspela. Z naslovom IP dela | potrjeno 28. 12. 2026, popravljeno v `896d589`: `src/samba_name.py`: preskoči `169.254.x.x` in uporabi naslov, ki na vratih 445 odgovori; nato na napravi preizkusi share z imenom |
| 6 | Kopija: `Copying what changed in Nextcloud, it keeps running` izgine, vrstica po ustavitvi pa ima skoraj isto besedilo, zato je videti, kot da ustavljena storitev dela | potrjeno 28. 12. 2026, popravljeno v `21696aa`: `Copied the files of Nextcloud while it was running` ostane na zaslonu, po ustavitvi `Copied the last changes in Nextcloud`; enako Paperless |
| 7 | Korak 8 tiho preskoči nameserver v Tailscale (Split DNS), kadar javni DNS vodi na strežnik. V omrežju, ki skriva zasebne naslove, se storitve ne bi odprle | potrjeno 28. 12. 2026, popravljeno v `93b60a7`: B33. Vrstici `Your devices find the services by name, no nameserver is needed` in `If they do not open in some other Wi-Fi: mlsk access dns`. Ukaz izpiše navodila (Nameserver, Restrict to domain) in ponudi `[1] Done, check it`, `[2] Cancel`; naslov `NAMESERVER IN TAILSCALE`, uvod `Some routers hide addresses of a home network. This nameserver helps there.` |
| 8 | Zasedenosti diska s kopijami ne spremlja nič: ne `mlsk watch`, ne `mlsk status`, ne Homepage | potrjeno 28. 12. 2026, popravljeno v `60fe25f`: zasedenost in opozorilo v `watch` in `status`, kadar je to ločen disk; na Homepage samo, če izvlečen ključ ne povzroči težav (najprej preizkusi) |
| 9 | `A phone needs Tailscale to reach your services` ne drži doma (`src/final_summary.py`, `scripts/phones.sh`) | potrjeno 28. 12. 2026, popravljeno v `93af1a0`: `At home a phone reaches your services by itself. Away from home it needs Tailscale.`; stavek o ntfy odpade |
| 10 | `melSanKel-changes.txt` ne pove, kje so kopije | potrjeno 28. 12. 2026, popravljeno v `f7dc993`: pod `FOLDERS` mapa s kopijami in `the backups, they stay after the uninstall` |
| 11 | Paperless pri `slv+eng` izgubi šumnike v imenih. Isti sken: samo `slv` prebere vse pravilno, `slv+eng` ne, model `best` ni boljši. Na napravi nastavljeno `slv` v Configuration, OCR Settings, in Reprocess: lastnik potrdil veliko boljši rezultat | potrjeno 28. 12. 2026, popravljeno v `2f08eae`: `In which language are most of your documents?`, `One language is best. With more, letters such as č or ß can get lost in scans.`, primer samo `Slovenian`, tudi v `docs/answers.md` |
| 12 | `mlsk status` po ponovnem zagonu in več kopijah zapored pravi `The checks of the server do not run`, čeprav časovnik dela. Vsa štiri preverjanja od zagona so se preskočila, ker je takrat tekla kopija (izpis `journalctl`). Med dolgo kopijo strežnik zato ostane brez preverjanj | potrjeno 29. 12. 2026, popravljeno v `8690967`: preskočeno preverjanje šteje kot znak, da časovnik dela (`status`, `doctor`, `selftest`), po koncu kopije se preverjanje zažene takoj |
| 13 | `mlsk status`: pri cilju, ki ni uspel, je zadnja kopija samo z datumom, brez ure | potrjeno 29. 12. 2026, popravljeno v `1c7f0bf`: `last time 2026-12-29 03:06` |
| 14 | Po nepopolni kopiji sporočilo `Backup finished` ne pove, da je težava odpravljena (loči se samo po stopnji) | potrjeno 29. 12. 2026, popravljeno v `7850a29`: samo po prejšnji nepopolni kopiji druga vrstica `The local folder works again.` (`src/backup_run.py`, `report`) |
| 15 | Sporočilo `Disk errors in the system log` ne pove, kateri disk ima napake. Tu sta bili 2 napaki na ključu (`sdb1`) zaradi programskega odklopa pri C2, na SSD nobene (izpis `dmesg`) | potrjeno 29. 12. 2026, popravljeno v `cc96cea`: disk za kopije: `The system log shows 2 errors of the backup disk (sdb, DataTraveler 3.0).` in `They also appear when it is unplugged while in use. If there are more errors, replace it.`; drugi diski: `The system log shows 2 errors of the system disk (sda, NVMe31).` in `Check that you have a backup. If there are more errors, replace the disk.` (`src/watch.py`, `check_io_errors`) |
| 16 | Share, vpisan z mapo `melSanKel_backups` na koncu, dobi to mapo še enkrat (`melSanKel_backups/melSanKel_backups/...`). Kopije se začnejo na novem mestu, stare ostanejo in se ne brišejo več (najdeno v kodi po vprašanju lastnika) | potrjeno 29. 12. 2026, popravljeno v `2745651`: če se pot konča z `melSanKel_backups` ali z mapo tega strežnika, se ne doda še enkrat; Samba in SFTP, brez spremembe besedil |
| 17 | Geslo nove storitve se v Vaultwarden shrani šele, če človek sam zažene `mlsk vault sync` (`scanner on`, `extra add`, `kuma-setup`) | popravljeno (e3d6d6e): poziv za prijavo pride takoj; kdor ga prekine, dobi ukaz. Poziv na napravi dela (30. 12. 2026), glej še 19 |
| 18 | `mlsk scanner` pokaže samo naslov v omrežju, ne pa mape na strežniku (`paperless/consume`) | popravljeno (8b6a820). PASS na napravi 30. 12. 2026 |
| 19 | Po `scanner off` in `scanner on` ima mapa novo geslo, v Vaultwarden ostane staro, izpis pa pravi `The logins of all services are in Vaultwarden already`. Enako velja za dodatek, ki se izbriše s podatki in doda znova | najdeno 30. 12. 2026, v kodi potrjeno (`_save` v `src/vault_sync.py` spremeni samo gesla iz `CHANGED_LOGINS`); potrjeno 30. 12. 2026, popravljeno v `1e9f18d`. Na napravi 30. 12. 2026 `Changed in Vaultwarden: Scanner`; PASS |
| 20 | Po novem geslu mape Windows vedno znova odpre okno za prijavo in ne pove, zakaj. Vzrok: drži staro povezavo; pomaga `net use ... /delete` | potrjeno 30. 12. 2026, popravljeno v `5406ab2`: opozorilo po `scanner on`, če je bila mapa vklopljena že prej. PASS na napravi 30. 12. 2026 |
| 21 | Pri share z imenom računalnika se ne vidi, kateri naslov je bil najden | potrjeno 30. 12. 2026, popravljeno v `3f11b3b` |

Pri obnovi (D3) preveri še, ali je Paperless obdržal jezik `slv`, ki je nastavljen v njem samem, in Sambo vpiši z naslovom IP.

Nočna samodejna kopija 29. 12. 2026 ob 03:06 je uspela na obeh mestih.

SSD: ko je lastnik med delovanjem izvlekel ključ USB, je sistem izgubil tudi SSD (`Input/output error`, `sudo: command not found`). Oba sta bila na sosednjih priključkih USB 3. Programski odklop ključa SSD ne zmoti, zato je vzrok verjetno priključek, kabel ali napajanje, ne melSanKel. Ključa ne izvleci med delovanjem; pri D2 ga pri izklopljeni napravi prestavi na priključek USB 2.

Trajanje kopije na tej napravi je 5 do 6 minut, od tega samo približno pol minute kopiranja. Ostalo je ustavljanje in zagon storitev, najdlje Paperless (približno 1 min 40 s). Brez optimizacije, dokler se ne izmeri s hladilnikom in na Debian VM.

## Preveri po popravkih

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| E1 | `git pull && bash install.sh refresh-cli`, nato `mlsk watch` in `mlsk status` | vrstica `Backup disk` z zasedenostjo ključa | PASS, 30. 12. 2026: ključ je v `mlsk watch` in `mlsk status` |
| E2 | Share z imenom računalnika Windows, Tailscale na njem izklopljen (popravek 5) | `The Samba share works` | PASS, 30. 12. 2026: share z imenom dela, mapa `melSanKel_backups` se ne podvoji (popravek 16) |
| E3 | `sudo mlsk backup now`, po koncu `mlsk status` | nove vrstice pri Nextcloud in Paperless, preverjanje se zažene takoj po kopiji | kopija PASS, 30. 12. 2026; izpis novih vrstic ni bil poslan |
| E4 | `mlsk access dns` | navodila, `Cancel` ne spremeni nič | PASS, 30. 12. 2026: navodila, `Done, check it` potrdi Split DNS |
| E5 | Homepage: ključ kot drugi disk (del popravka 8, še ni v kodi) | izvlečen ključ vsebniku ne povzroči težav; sicer Homepage ostane pri enem disku | preizkušeno 30. 12. 2026 z dvema začasnima vsebnikoma, ključ odklopljen programsko. Priklop samo mape ključa (`ro`): vsebnik po odklopu in vrnitvi še vedno kaže stari disk in ga drži, ključ se vrne pod novim imenom (`sdc1`). Priklop cele `/mnt` (`ro,rslave`): pravilno sledi odklopu in vrnitvi, vendar Homepage brez prijave vidi vse pod `/mnt`, tudi kopije računalnikov. Notranji naslov Homepage je v preizkusu vrnil 500, zato prikaz na strani ni preverjen. Odločitev lastnika je odprta |

## Dodatni testi na isti namestitvi (`8902c74`, 29. 12. 2026)

| # | Kaj | Rezultat |
|---|---|---|
| F1 | `sudo mlsk backup test` | PASS, izpis: kopija se odpre s ključem in je cela, `mlsk status` pokaže datum |
| F2 | Izbrisan PDF v Nextcloudu, obnova samo Nextclouda | PASS, izpis in lastnik: PDF je spet tam |
| F3 | `sudo mlsk backup undo` | PASS, izpis in lastnik: Nextcloud je tak kot pred obnovo |
| F4 | `sudo mlsk scanner on`, dva dokumenta v mapo iz Windows, `mlsk vault sync` | PASS, izpis in lastnik: oba sta v Paperless; pripombi 17 in 18 |

Popravki 1 do 4, 9, 10 in 11 se vidijo šele pri naslednji novi namestitvi (Debian VM). Na napravi je treba preveriti samo še 21: `mlsk backup targets`, Samba, `Test it again`.
