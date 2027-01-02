# Test na napravi: poslovna različica, Debian 13 VM

Veliki preizkus iz točke 10 načrta (`dev/plan/business.md`). Rezultate vpisuje Claude iz izpisov, ki jih pošlje lastnik.

| Polje | Vrednost |
|---|---|
| Datum | od 30. 12. 2026 |
| Sistem | Debian 13 (trixie) brez namizja, samo strežnik SSH in običajna orodja |
| Naprava | VM v Hyper-V, External switch, 2 jedri, 4 GB stalnega pomnilnika, od 31. 12. 2026 Dynamic Memory od 4 do 6 GB (gostitelj ima samo 8 GB), trije diski po 127 GB: sistem, kopije računalnikov, kopije strežnika |
| Veja | `feat/business`, koda `2c7bac5` (prej `6ca2c7c`; popravki 2 do 4 so prišli pred namestitvijo) |
| **Rezultat** | |

Odločitev lastnika 27. 12. 2026: namestitev za vsak način (DuckDNS, Tailscale, Cloudflare) in za vsakega ena obnova.

| Krog | Domena | Od zunaj | Različice | Kaj je novo |
|---|---|---|---|---|
| 1 (odpade, B34) | DuckDNS | Tailscale | Verified versions | opravil Raspberry Pi 29. 12. 2026 |
| 2 | lastna v Cloudflare | Cloudflare, na koncu še Tailscale | Latest versions | domena, predor, pošta |
| 3, če ostane čas | brez domene, samo to omrežje | nič | Verified versions | potrdilo na napravah; na GitHubu ga preveri P16 |

- Vsak krog se začne s Checkpointom, ker domene po namestitvi ni mogoče zamenjati.
- Obnova je na istem Checkpointu, torej na praznem strežniku. Vzame kopijo s Sambe, ker se tretji disk s Checkpointom vrne na prazno.
- V vseh krogih enako: ntfy in Telegram, Nextcloud, Paperless in UrBackup, kopije na `/mnt/server-backup` in na Sambo.
- DNS v usmerjevalniku ostane, kot je, ker isti internet uporabljajo tudi drugi.
- Osebe, dokumenti, računalniki in ostalo (3. del) pridejo na vrsto šele na obnovljenem strežniku iz 2. kroga. Tako se preveri tudi, ali obnovljen strežnik res dela.

V zapis in v pogovor ne sodijo gesla, žetoni, obnovitveni ključ, prava domena in e-naslovi. V zapisu je domena `example.com`.

## Priprava

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| A1 | Domena v Cloudflare | piše `Active` | PASS, lastnik, 27. 12. 2026 |
| A2 | Novo brezplačno ime v DuckDNS, samo za ta VM | ime, ki ga ne uporablja nobena druga naprava | odpade (B34) |
| A3 | Nov Telegram bot, samo za ta VM | enega bota lahko posluša samo en strežnik | |
| A4 | Mapa v skupni rabi (Samba) zunaj VM, vsaj 20 GB prostora | računalnik z njo je med testom prižgan | |
| A5 | Drugi disk (`/mnt/backup`) in tretji (`/mnt/server-backup`): ext4, zapis v `/etc/fstab` | `findmnt` pokaže oba | PASS, izpis 30. 12. 2026, tudi po ponovnem zagonu |
| A6 | `bash install.sh snapshot` | posnetek je shranjen | PASS, izpis 30. 12. 2026 (353 paketov, 3069 datotek, 2 odprti vrati) |
| A7 | Checkpoint v Hyper-V z imenom `pred namestitvijo` | vrnitev na čist sistem brez nove namestitve | PASS, lastnik, 30. 12. 2026 |

## 1. krog: DuckDNS in Tailscale

### Namestitev

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| B1 | Vprašanja na začetku | razumljiva brez razlage | |
| B2 | Korak 5: domena in certifikat | certifikat velja | |
| B3 | Korak 7: računi, Telegram | gesla so v Vaultwardnu, poskusno sporočilo pride na oba kanala | |
| B4 | Korak 8: Tailscale | prijava, pot do strežnika in ključ so potrjeni | |
| B5 | Korak 9: `/mnt/server-backup` in Samba | brez opozorila o istem disku, obe kopiji sta preverjeni | |
| B6 | `sudo mlsk selftest` | 0 failed | |
| B7 | `mlsk status` | vse storitve delajo, kopija je na obeh mestih | |
| B8 | `cat ~/melSanKel-changes.txt` | nekdo, ki skrbi za strežnike, razume vsako vrstico in ničesar ne pogreša | |
| B9 | Telefon s Tailscale, brez WiFi | Vaultwarden se odpre | |

### Obnova

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| C1 | V Nextcloud daj datoteko, v Paperless PDF, nato `sudo mlsk backup now` | obe kopiji sta preverjeni | |
| C2 | Checkpoint `pred namestitvijo`, nato `bash install.sh restore` s Sambe | na koncu piše `RESTORE COMPLETE` in `0 failed` | |
| C3 | Prijava v Vaultwarden, datoteka v Nextcloudu, PDF v Paperlessu | vse je kot prej, gesla so ista | |
| C4 | Telefon s Tailscale, brez WiFi | Vaultwarden se odpre | |

## 2. krog: lastna domena in Cloudflare

Začne se s Checkpointom iz A7.

### Namestitev

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| D1 | Korak 5: prvi žeton | žeton je sprejet, zapisa za domeno sta narejena, certifikat velja | PASS, izpis 30. 12. 2026 (certifikat v 1 min 3 s); navodila za žeton so zastarela, najdeno 14 |
| D2 | Korak 5: usmerjevalnik (P4) | če zavrne zasebni naslov, pove, katero domeno dodati med izjeme | PASS, izpis 30. 12. 2026: usmerjevalnik zasebnega naslova ne zavrne, domena vodi na strežnik; sporočilo o izjemi se zato ni pokazalo |
| D3 | Korak 8: drugi žeton in izbira storitev (P5) | predor je povezan, pogled od zunaj uspe | PASS, izpis 30. 12. 2026: predor povezan, Vaultwarden, ntfy, Paperless in Nextcloud se odprejo od zunaj; najdeno 12, 16 in 17 |
| D4 | `sudo mlsk selftest` | 0 failed | PASS, izpis 30. 12. 2026: 35 passed, 0 failed |

### Dostop od zunaj

Telefon brez WiFi, samo mobilni podatki, brez Tailscale.

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| E1 | Izbrane storitve v brskalniku telefona | odprejo se | PASS, lastnik, 30. 12. 2026 |
| E2 | Naslov storitve, ki ni izbrana, na primer Pi-hole | se ne odpre (javni DNS vrne zasebni naslov; stran 404 bi pokazal samo predor) | PASS, lastnik, 30. 12. 2026: Homepage in druge neizbrane se prek mobilnih podatkov ne odprejo |
| E3 | Aplikacije Bitwarden, Nextcloud in ntfy na telefonu | prijava uspe, obvestilo pride | deloma, lastnik, 30. 12. 2026 (mobilni podatki, iPhone): ntfy z računom `reader` in Nextcloud delata; Vaultwarden samo v brskalniku, aplikacija Bitwarden še čaka; Bitwarden na iPhone prek mobilnih podatkov dela, posnetek 31. 12. 2026: PASS |
| E4 | Datoteka nad 100 MB z aplikacijo Nextcloud | se prenese v celoti | PASS, lastnik, 30. 12. 2026: video 860 MB z iPhona prek mobilnih podatkov, prenesen nazaj na računalnik in predvajan do konca |
| E5 | `mlsk logs vaultwarden` po prijavi s telefona | naslov telefona, ne naslov strežnika | PASS, izpis 30. 12. 2026: javni naslovi |
| E6 | `mlsk access`: ena storitev manj | ta od zunaj ni več dosegljiva, doma dela naprej | PASS, lastnik, 30. 12. 2026: Paperless se prek mobilnih podatkov ne odpre, doma na telefonu in računalniku se; najdeno 26 in 28 |
| E7 | `mlsk access`: dodaj Tailscale | s Tailscale se odprejo vse storitve, izbrane se še vedno odprejo tudi brez njega | PASS, lastnik, 30. 12. 2026 (mobilni podatki); dodano z `scripts/access-tailscale.sh`, ker je `mlsk access` znova vprašal za Cloudflare, najdeno 29 |

### Pošta

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| F1 | `sudo mlsk mail on`, `sudo mlsk mail test` | sporočilo pride v pravi nabiralnik, ne med neželeno pošto | PASS, lastnik, izpis in slika 30. 12. 2026: Gmail z geslom za aplikacije, vsa sporočila v nabiralniku (tudi za štiri osebe) |
| F2 | `sudo mlsk mail devices on`, sporočilo tiskalnika ali kamere, če je na voljo | sporočilo pride | |
| F3 | Pošiljanje z domene strežnika prek Cloudflare Email Sending (`smtp.mx.cloudflare.net`, vrata 465, uporabnik `api_token`), `sudo mlsk mail on`, `sudo mlsk mail test` | sporočilo pride v pravi nabiralnik, pošiljatelj je `noreply@` na lastni domeni, zapisi melSanKel in pošte so skupaj v Cloudflare | PASS, izpis in slika 30. 12. 2026: sporočilo je prišlo s pošiljateljem `noreply@` na lastni domeni, žeton sme samo pošiljati; na brezplačnem paketu mora vsak prejemnik svoj naslov potrditi v `Email Routing`, `Destination addresses` |

### Obnova

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| G1 | V Nextcloud daj datoteko, v Paperless PDF, nato `sudo mlsk backup now` | obe kopiji sta preverjeni | PASS, lastnik, 30. 12. 2026: krajevna mapa in Samba `backup verified` |
| G2 | Checkpoint `pred namestitvijo`, nato `bash install.sh restore` s Sambe | na koncu piše `RESTORE COMPLETE` in `0 failed` | PASS, izpis lastnika, 30. 12. 2026: `RESTORE COMPLETE`, `38 passed, 0 failed`; 29 min 33 s od zagona do konca s prvo novo kopijo (vprašanja 4 min 16 s, od tega 1 min 40 s do `RESTORE`) |
| G3 | Datoteka, PDF in gesla | vse je kot prej | PASS, lastnik, 30. 12. 2026: video se predvaja do konca, PDF se odpre, prijavi lastnika in Mateja v Vaultwarden delata |
| G4 | Telefon brez WiFi in brez Tailscale | izbrane storitve se odprejo kot prej | PASS, lastnik, 30. 12. 2026: Vaultwarden, ntfy in Nextcloud se odprejo, Paperless je od zunaj zaprt |

## 3. del: vse drugo, na obnovljenem strežniku iz 2. kroga

### Osebe

Dve poskusni osebi s pravima e-naslovoma, ena skupina.

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| H1 | `mlsk people` | osebi in skupina so na seznamu | PASS, izpis 30. 12. 2026: štiri osebe (owner, dvakrat it, user) in ena skupina, dodane pred pošto, ker jih `mlsk mail on` zahteva; najdeno 32 in 33 |
| H2 | `mlsk people apply` | računi v Vaultwardnu, Nextcloudu in Paperlessu, vabilo pride po pošti | PASS, izpis 30. 12. 2026: računi štirih oseb narejeni, vabilo pride po pošti; pri tem najdeno 35 do 38 |
| H3 | Oseba sprejme vabilo od zunaj, nato `mlsk people confirm` | v Vaultwardnu vidi svoja gesla in gesla skupine | PASS, lastnik, 30. 12. 2026: uporabnik je sprejel vabilo, po `confirm` ima svoji gesli in ne vidi gesel skrbnika; skupno geslo skupine preveri še po obnovi |
| H4 | Oseba se prijavi v Nextcloud in Paperless | vidi mapo in dokumente svoje skupine, drugih ne | PASS, lastnik, 30. 12. 2026: v Nextcloud ima vsak svoje datoteke in mape skupin, v Paperless ne vidi dokumenta skrbnika; deljenje znotraj skupine preverjeno po obnovi z Nano |
| H5 | `mlsk people remove IME` | oseba ne pride nikamor več | PASS, lastnik, 30. 12. 2026: Nextcloud pove `This account is disabled`, izpis `Matej has no access any more`; Paperless in Vaultwarden nista posebej potrjena |
| H6 | `mlsk people delete IME` | datoteke dobi druga oseba | PASS, lastnik, 30. 12. 2026: datoteke in dokumente dobi lastnik, zbirka v Vaultwarden je izbrisana |

### Dokumenti in računalniki

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| I1 | `sudo mlsk scanner on`, PDF v mapo z Windows | dokument je v Paperlessu, besedilo se najde z iskanjem | deluje, lastnik, 30. 12. 2026: dokument iz mape skupine `Test` v Paperless vidijo članica skupine, glavni račun in `owner`; iskanje po besedilu še ni potrjeno; iskanje po besedilu skeniranega lista potrjeno 31. 12. 2026 |
| I2 | `mlsk computer add IME`, program na računalniku z Windows | računalnik je na seznamu, prva kopija uspe | PASS, dnevnik lastnika, 30. 12. 2026: Windows 10 Pro, polna kopija datotek 22,7 GB (14,2 GB po omrežju) v 11 min 10 s, `Backup succeeded`; slika diska C teče |
| I3 | Obnova ene datoteke iz kopije računalnika | datoteka je enaka | PASS, lastnik, 30. 12. 2026: `Get-FileHash` je pri izvirniku in prenesenem PDF enak |

### Kopije, zgodovina in odstranitev

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| J1 | Izbris datoteke v Nextcloudu, nato obnova samo Nextclouda s `sudo mlsk backup restore` | datoteka je spet tam, druge storitve so ostale enake | PASS, izpis lastnika, 30. 12. 2026: samo Nextcloud iz kopije 22.54, izbrisani PDF je nazaj; ali so druge storitve enake, še ni posebej potrjeno |
| J2 | `sudo mlsk backup undo` | Nextcloud je tak kot pred obnovo | PASS, izpis lastnika, 30. 12. 2026: izbrisani PDF po `undo` spet manjka, Nextcloud teče |
| J3 | Tretji disk odklopljen (`sudo umount /mnt/server-backup`), nato `sudo mlsk backup now` | javi, da disk ni priklopljen (`Backup incomplete`), kopija je na Sambi, na sistemskem disku ne ostane nič; po `sudo mount /mnt/server-backup` je naslednja kopija spet na obeh | PASS, izpis lastnika, 31. 12. 2026: `its disk is not connected`, Samba `backup verified`, mapa na sistemskem disku prazna, Telegram `Backup incomplete`; po `mount` obe kopiji `verified` in `The local folder works again` |
| J4 | `mlsk people history` in `mlsk history` | vse od zgoraj je zapisano, z imenom tistega, ki je to naredil | PASS, izpis lastnika, 31. 12. 2026: osebe, potrditve, odhod, predaja datotek, obnova in `undo` so zapisani z imenom in uro |
| J5 | `mlsk handover` | stran je razumljiva nekomu, ki strežnika ne pozna | PASS, lastnik, 31. 12. 2026: razumljivo, manjkala je samo lokacija kopij (61) |
| J6 | Ponovni zagon VM | vse storitve delajo, `sudo mlsk selftest` ima 0 failed | PASS, izpis lastnika, 31. 12. 2026: `39 passed, 0 failed`; prvi zagon testa takoj po zagonu je bil prezgoden, Paperless se je še zaganjal |
| J7 | `bash install.sh uninstall`, `bash install.sh reset`, `bash install.sh snapshot diff` | razlik ni, tudi datoteke `melSanKel-changes.txt` ni več | PASS, izpis lastnika, 31. 12. 2026: odstranitev z `reset` približno 5 minut, `snapshot diff` najde samo mapo `~/.config/rclone` (62); `melSanKel-changes.txt` ni več; naslov je spet od usmerjevalnika, kar je pravilno |

## 3. krog: samo lokalno omrežje

DNS strežnika dobi samo preizkusni računalnik z Windows, na koncu gre nazaj na samodejno.

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| K1 | Korak 5: DNS na računalniku z Windows | `nslookup vault.office.home.arpa` pokaže naslov VM | |
| K2 | Korak 5: potrdilo na računalniku z Windows | `https://vault.office.home.arpa` se odpre brez opozorila | |
| K3 | Obnova na Checkpointu | potrdilo je isto, računalnik ne potrebuje novega | |

## Nova namestitev z vsemi popravki (31. 12. 2026)

Koda `b11b695`, Debian 13 VM, od Checkpoint `pred namestitvijo`, domena samo za strežnik, `Latest versions`, Nextcloud, Paperless in UrBackup. Začetna vprašanja: PASS. Namestitev končana v približno 50 minutah z odmori: vseh 14 storitev teče, obe kopiji sta preverjeni, predor in štiri storitve od zunaj delajo. `selftest --all`: 39 passed, 0 failed. Seznam oseb (koda `9e9b60f`): dve skupini in pet oseb, uporabniško ime prikazano (48): PASS. Pošta prek Cloudflare (koda `741786f`): štirje potrjeni prejemniki `sent`, nepotrjeni označen, po potrditvi vseh pet `sent`: PASS. `mlsk people apply`: računi vseh petih oseb narejeni, prijave strežnika v zbirki `Server`: PASS. Povabila: pošta vseh petih je prispela v običajno mapo, nobena med vsiljeno; vseh pet je naredilo račun; obvestilo na Telegram je naštelo vseh pet: PASS. `mlsk people confirm` (koda `69be387`) in zbirke v Vaultwarden po posnetkih zaslona: `it` ima svojo zbirko, `Company` in `IT`, brez `Server`; `user` svojo, `Company` in svoje skupine; skupina brez gesel nima zbirke; `owner` vidi vse, tudi začetne prijave drugih: PASS. Nextcloud po posnetkih zaslona: vsaka oseba vidi samo mape svojih skupin in `Company`, `owner` vse in `Management`, v mapi skupine samo gleda, datoteko iz `Sales` vidita obe osebi skupine, `it` ni administrator, dodatki so tam: PASS. Paperless po posnetkih zaslona: iskanje po `rdečim` najde skeniran list, drugi osebi in `it` dokumenta ne vidita, `owner` ga vidi, `it` nima `Users & Groups`: PASS; deljenje: najdba 85. Odhod osebe: po `remove` so vsi trije računi zaprti (`This user has been disabled`, `This account is disabled`, `Account inactive`), datoteke ostanejo; po `delete` ima izbrana oseba osebne datoteke v mapi `Transferred from ...` in oba dokumenta, izpis pove za naslov v Cloudflare: PASS. `mlsk access`: izklop in ponovni vklop Cloudflare, zapiranje in odpiranje posameznih storitev, dodan Tailscale s povezavo na Homepage: PASS; najdbe 89 do 91. `mlsk handover`, `people history` in `help all`: PASS. UrBackup na novem strežniku: `mlsk computer add`, prva kopija datotek (`C:\Users`, približno 4 GB), obnovljena datoteka ima enak SHA256 kot izvirna: PASS (slike diska za ta računalnik izklopljene, da je test krajši). `mlsk computer`: PASS. `sudo mlsk backup now` z vsem na strežniku: jedro stoji približno 1 minuto, obe kopiji `backup verified`: PASS. Za obnovo: `pred-kopijo.txt` je nastal pred kopijo, `po-kopiji.txt` po njej. Odstranitev pri odklopljenem disku s kopijami računalnikov (koda `3316b1a`): disk je imenovan v predogledu, vseh 14 storitev in paketi odstranjeni v približno 1,5 minute, `reset`, `snapshot diff`: `No difference`: PASS. Obnova na odstranjenem strežniku (koda `7962f35`) iz krajevne mape: seznam dveh kopij, naslov iz kopije nastavljen na strežniku, SSH se je prekinil in `continue` je nadaljeval, `RESTORE COMPLETE`, obe novi kopiji preverjeni, `selftest --all`: 42 passed, 0 failed: PASS. Vsebina po obnovi, lastnik: datoteka izpred kopije je tam, poznejše ni; osebe, skupine, oznake, gesla, telefon, obvestila in pošta delajo; odstranjena oseba se ne more prijaviti; `OfficePC` se je povezal sam, brez nove namestitve programa: PASS. Kopija računalnika izpred obnove se odpre, nastavitev brez slik diska je ostala, nova delna kopija je uspela (1 min 30 s, prenesenih 51 MB): PASS. **S tem je krog na Debianu 13 končan.**

## Krog z domeno, ki je že v uporabi (od 1. 1. 2027)

Koda `25551ca` (program enak kot `4cf4d98`), od čistega Checkpointa. Druga domena lastnika v Cloudflare, `[2] Yes`. Preveri se vse, kar je prišlo v kodo po prejšnjem krogu.

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| U1 | V Cloudflare štirje zapisi za preizkus: A `@`, CNAME `www`, MX, TXT (SPF) | so na seznamu, izvoz je shranjen | PASS, slika zaslona lastnika, 1. 1. 2027 |
| U2 | Diska `/mnt/backup` in `/mnt/server-backup` | prazna, priklopljena po ponovnem zagonu, v `/etc/fstab` enkrat | PASS, izpis 1. 1. 2027. Vrstice so bile v `fstab` štirikrat (ročno dodane), podvojene odstranjene; imena `sda`, `sdb`, `sdc` se ob zagonih menjajo, `LABEL=` je zato prava izbira |
| U3 | `bash install.sh snapshot`, nato Checkpoint | posnetek shranjen | PASS, izpis 1. 1. 2027: 354 paketov, 3075 datotek, 2 odprti vrati |
| U4 | Začetna vprašanja: domena je v uporabi | razumljivo, povzetek pove, da je domena tudi za nekaj drugega | PASS, izpis 1. 1. 2027: `also used for something else`, brez opozorila o zasedenih imenih; naslov usmerjevalnika in zaseden naslov zavrnjena |
| U4a | Namestitev do konca | vseh 10 korakov | PASS, izpis 1. 1. 2027, približno 55 minut z odmori: 14 storitev teče, obe kopiji preverjeni (nov disk last `root`, 18 potrjeno), predor in štiri storitve od zunaj; lastnik s telefonom brez WiFi: Vaultwarden in Nextcloud se odpreta, upravljalna stran ne. Vmes samo 97. `selftest --all`: 40 passed, 0 failed; `mlsk status`: vse v redu |
| U5 | Po namestitvi: zapisi iz U1 | vsi štirje nespremenjeni, zraven so samo zapisi z opombo melSanKel | po koraku 5, primerjava obeh izvozov 1. 1. 2027: štirje enaki, 12 novih, vsi z opombo `melSanKel`, `DNS only`, brez `*`. Po koraku 8: štirje prvotni enaki; `nextcloud`, `ntfy`, `paperless` in `vault` vodijo v predor (`Proxied`), osem upravljalnih strani je ostalo na naslovu v omrežju; ostankov certifikata (TXT) ni. Ponovi se še po odstranitvi (U11) |
| U6 | `mlsk ssh setup`, drug skrbnik, odvzem | kot v P18, še z Windows | `setup`: PASS, izpis 1. 1. 2027, Windows; lastnik: razumljivo in lahko za narediti (100, 102). Geslo in `root` zavrnjena takoj: PASS. Drug skrbnik: PASS, prijava s svojim ključem, zamenjava gesla, `mlsk status`, `mlsk ssh users` in `mlsk history` s svojim računom; v zgodovini piše, kdo ga je dodal. Obvestilo na Telegram in ntfy pride takoj. Odvzem: odprto okno se zapre takoj, nova prijava je zavrnjena. Vse PASS, 1. 1. 2027 |
| U7 | `mlsk people import`, tudi z napako v datoteki in več kot 10 osebami | povzetek s številkami, ob napaki se ne uvozi nič | uvoz: PASS, izpis 1. 1. 2027: tri napake z vrsticami in nič uvoženega; 12 oseb s podpičji in šumniki, `Show everybody`, po imenu samo `owner` in `it`; isti uvoz še enkrat ne spremeni ničesar. `mlsk people apply`: povzetek s številkami, `Show everybody`, vseh 12 oseb ima račune: PASS |
| U8 | Lastnik: potrditev in obvestilo (B43) | vprašanje pred spremembo, Telegram in ntfy | PASS, izpis 1. 1. 2027: vpraša pred vsem drugim, obvestilo `New owner on ...` z imenom tistega, ki ga je dodal |
| U9 | Nextcloud: `Company`, povezave, projekti, preimenovana skupina (B44, B47, B48) | kot je potrjeno v načrtu | delno, slika 1. 1. 2027: Laura vidi samo `Accounting` in `Company`, brez vzorčnih datotek, `0 B used` (81 potrjeno). Pravice v `Company` (vsi dodajajo in spreminjajo, briše samo `owner`), povezava z geslom in koncem čez 30 dni, tuja skupina nevidna: PASS, lastnik 1. 1. 2027. Preimenovanje skupine: PASS, mapa, povezava, zbirka in geslo ostanejo, `apply` nima kaj narediti. Zamenjava skupine: PASS, opozorilo z imenom skupnega gesla (`Test Shop`), stara mapa ni več vidna; `owner` v mapi skupine samo gleda, zato je ne more deliti naprej (B40). Odhod (`remove`): PASS, 1. 1. 2027: takojšnja odjava iz Vaultwarden in Nextclouda, lastna povezava izbrisana, sodelavec projekt še vidi (115). `delete`: PASS, Ana ima datoteke, Drago projekt še vidi, njegova povezava po prenosu ne dela več |
| U10 | `it` z izbranimi storitvami, `mlsk password change` (B42) | nova gesla delajo in so v Vaultwarden | `mlsk password change pihole`: PASS, 1. 1. 2027, novo geslo je v Vaultwarden, prijava dela, `selftest` brez napak. `it`: PASS, slike lastnika 1. 1. 2027: Drago vidi Pi-hole, Beszel in svoji dve prijavi, zbirke `Server` ne; Laura samo svoji prijavi in `Accounting`; Ana vse. `mlsk people confirm` s tremi osebami in `All of them`: PASS. Odhod osebe `it`: PASS, program sam ponudi in zamenja gesli za Pi-hole in Beszel in ju shrani v Vaultwarden |
| U10a | `mlsk access`: Vaultwarden nazaj samo v omrežje; ponovni zagon strežnika | zapis `vault` spet vodi na naslov v omrežju, prvotni štirje enaki; po zagonu vse teče, SSH ostane zaklenjen | Zaprtje Vaultwarden: PASS, 1. 1. 2027: izvoz pokaže spremembo samo pri `vault`, prvotni štirje enaki; v omrežju se odpre, na mobilnih podatkih ne. Ponovni zagon: PASS, izpis 1. 1. 2027: vseh 14 storitev teče, `selftest` 39 passed, 0 failed, SSH samo s ključem; nova kopija na obeh mestih `verified` |
| U11 | Odstranitev: zapisi iz U1 | ostanejo | PASS, 1. 1. 2027, `b397b37`: izvoz pokaže štiri prvotne zapise nespremenjene, 12 zapisov melSanKel ostane, kakor program napove. Prijava SSH spet z geslom in s ključem, `sshd_config.d` prazen. `reset` in `snapshot diff`: razlika so samo `/etc/passwd`, `group`, `shadow`, `gshadow`, `subuid` in `subgid`, torej račun drugega skrbnika, ki po dogovoru ostane (B45) |
| U12 | Obnova s Sambe s popravljeno kodo | vse se vrne, imena v domeni so prava, popravki 97 do 115 delajo | Obnova: PASS, izpis 1. 1. 2027, `33b59aa`, približno 20 minut: naslov s `.30` na tistega iz kopije, seja SSH se prekine in `bash install.sh continue` nadaljuje, prijava v Cloudflare ni potrebna, vseh 14 storitev teče, kopija na obeh mestih `verified`, `selftest` 39 passed, 0 failed, od zunaj odprte tri storitve (Vaultwarden zaprt, kot pred kopijo). `mlsk ssh setup` znova: PASS. Osebe: PASS, vseh 10 je na seznamu z vlogami in skupinami. `mlsk ssh add` in `remove`: PASS, seja se ob odvzemu zapre, šest gesel zamenjanih in shranjenih v Vaultwarden. Dve novi osebi z `mlsk people apply`, stara datoteka v Nextcloudu in povabili: PASS. `mlsk access`: najprej napaki 126 in 129, po popravku PASS: Vaultwarden odprt po izbiri lastnika, izvoz pokaže štiri prvotne zapise nespremenjene. Na koncu `selftest` 39 passed, 0 failed (`63ee37e`). **U12 je končan.** Za naslednjo odstranitev in obnovo ostanejo 117, 118 in 127 |

## Najdeno in popravljeno

| # | Kaj | Popravek |
|---|---|---|
| 1 | Najdeno v kodi 27. 12. 2026, še pred testom: brez diska za lokalne kopije se kopija ustavi v celoti, tudi na Sambo ne pride nič. Sporočilo `Backup failed` pride. | popravljeno 27. 12. 2026 (potrdil lastnik): kopija se naredi na strežniku, prenese na druge cilje in izbriše |
| 2 | Vprašanje, kam gredo kopije računalnikov, ni ponudilo `/mnt/backup`. Disk je v `/etc/fstab` zapisan z `LABEL=`, program pa je poznal samo `UUID=` in `/dev/...`. | potrjeno 30. 12. 2026, popravljeno v `09c489d`: prepozna tudi `LABEL=`, `PARTLABEL=` in `PARTUUID=`; ime, ki ga imata dva diska, ne velja. Isto preverjanje uporablja disk za podatke Dockerja |
| 3 | `Ctrl+C` pri začetnih vprašanjih je izpisal `Interrupted.` dvakrat in ni povedal, kako naprej | potrjeno 30. 12. 2026, popravljeno v `281ac33`: enkrat `Installation paused. Resume with:` in ukaz |
| 4 | Prost prostor istega diska je bil `112.1 GiB` in `120 GB` | potrjeno 30. 12. 2026, popravljeno v `120de01`: povsod GiB, od 1024 GiB naprej TiB |
| 5 | Pri dodatkih vprašanji za jezik in za mesto kopij ne povesta, za katero storitev gre (Paperless, UrBackup) | predlog lastnika 30. 12. 2026, popravljeno v `2c7bac5`: `PAPERLESS` in `URBACKUP` nad vprašanjem |
| 6 | Povzetek pred namestitvijo ne pokaže, kam gredo kopije računalnikov in kateri jezik ima Paperless | zapisano 30. 12. 2026; potrjeno in v kodi 31. 12. 2026, na napravi še ni preizkušeno; potrjeno na VM 31. 12. 2026 (izpis lastnika) |
| 7 | Ob nadaljevanju začetnih vprašanj se pri shranjeni domeni ponovijo navodila za vnos, čeprav vprašanja ni več | zapisano 30. 12. 2026; potrjeno in v kodi 31. 12. 2026, na napravi še ni preizkušeno |
| 8 | Korak 4: usmerjevalnik je ob shranjevanju rezervacije znova zagnal omrežje. SSH se je prekinil, strežnik je dobil drug naslov. Korak ne opozori na prekinitev, ne pove ukaza za nadaljevanje in po `Yes, continue` ne preveri, ali rezervacija velja | potrjeno z dnevnikom `dhcpcd` 30. 12. 2026. Rezervacija ni prijela, ker je External switch vezan na WiFi: usmerjevalnik vidi VM z naslovom MAC gostitelja, melSanKel pa pokaže MAC iz VM. Test gre naprej z `Set it on this server` (nov začetek s Checkpoint); potrjeno in v kodi 31. 12. 2026, na napravi še ni preizkušeno |
| 9 | Ob nadaljevanju z napačnim naslovom program piše samo `Network IP differs from saved configuration.`, brez obeh naslovov in brez navodila (najdeno v kodi) | zapisano 30. 12. 2026; potrjeno in v kodi 31. 12. 2026, na napravi še ni preizkušeno |
| 10 | Predlog lastnika: na navideznem računalniku naj melSanKel priporoči `Set it on this server`, ker rezervacija prek WiFi gostitelja ne prime. Preverjanje takoj po `Yes, continue` tega ne odkrije zanesljivo: usmerjevalnik ponudi isti naslov tudi zaradi še veljavnega najema | potrjeno 30. 12. 2026, popravljeno v `f7e73d0` |
| 11 | Vprašanje URBACKUP ne pove, zakaj med možnostmi ni NAS ali svoje mape; lastnik je vprašal dvakrat | besedilo potrjeno 30. 12. 2026, nova zadnja vrstica: `Only disks connected to this server can be used, not a NAS or a network share.`; v kodi od `e35dd54`, na napravi še ni preizkušeno; potrjeno na VM 31. 12. 2026 (izpis lastnika) |
| 12 | Cloudflare v `Security Insights` priporoča vklop `Bot Fight Mode`. Po dokumentaciji Cloudflare lahko ustavi promet aplikacij in API, izjem z lastnimi pravili pa ne dovoli. Koraka 5 in 8 tega ne povesta | zapisano 30. 12. 2026, lastnik se načeloma strinja, besedilo mora razumeti nekdo, ki Cloudflare še ni uporabljal: `Cloudflare may advise you to turn on Bot Fight Mode. Leave it off: it can block the apps on your phone and computer.`; sodi tudi v navodila, skupaj z razlago ostalih priporočil (zaščita pred lažno pošto šele, ko je znano, ali domena pošilja pošto); potrjeno na VM 31. 12. 2026 (namestitev, izpis lastnika) |
| 13 | Navodila za nekoga, ki Cloudflare še nikoli ni uporabljal: račun in prijava v dveh korakih, dodajanje domene in imenski strežniki, prvi in drugi žeton s slikami, kaj pustiti izklopljeno | zahteva lastnika 30. 12. 2026, brez slik; besedilo za račun, domeno in imenska strežnika potrjeno 31. 12. 2026 (vprašanje pred vnosom domene), navodila za žetona so že v korakih 5 in 8; v kodi, na napravi še ni preizkušeno; potrjeno na VM 31. 12. 2026 (izpis lastnika) |
| 14 | Korak 5: Cloudflare ima novo stran `Create token`. `Zone Resources` na njej ni; domena se izbere pod `Policies`, svinčnik pri `Zone policy`. Navodila ne povedo, kaj z imenom, `Token expiration` in `Client IP address filtering`. Navodila koraka 8 verjetno veljajo za isto staro stran | najdeno 30. 12. 2026 (lastnik, slike zaslona). Pravi potek: `Create token`, predloga `Edit zone DNS`, ime, svinčnik pri `Zone policy`, `Include` in `Specific zone` ostaneta, v `Select...` domena, `X` (izbira se ohrani), `No expiration`, IP prazno, `Continue to summary`, `Create Token`. Pripombe lastnika: ime žetona naj bo ime domene, jasno naj piše, da žeton ne sme poteči, žeton je pokazan samo enkrat. Potrjeno besedilo: `1. Choose Create token, then the template "Edit zone DNS"`, `2. Enter a name for the token, for example your domain name`, `3. At Zone policy choose the pencil, then your domain in the field "Select...". Close it with the X above the field.`, `4. Make sure that the token does not expire: "No expiration" is selected. Leave everything else as it is.`, `5. Choose Continue to summary, then Create Token`, `6. Copy the token now, it is shown only once. Keep it until step 5 is finished.` Koda po obnovi; potrjeno na VM 31. 12. 2026 (namestitev, izpis lastnika) |
| 15 | Korak 6 napove približno 3 minute. Z Nextcloud, Paperless in UrBackup je trajal skoraj 5 minut (2 jedri, 3,8 GiB) | izpis 30. 12. 2026; besedilo še ni predlagano; potrjeno in v kodi 31. 12. 2026, na napravi še ni preizkušeno; potrjeno na VM 31. 12. 2026 (namestitev, izpis lastnika) |
| 16 | Korak 8: opozorila o prijavi v dveh korakih so nepregledna, druga vrstica pri Paperless in Nextcloud nima zamika | najdeno 30. 12. 2026 (lastnik); predlagana ena preglednica, besedilo je spodaj; v kodi od `e35dd54`, na napravi še ni preizkušeno; potrjeno na VM 31. 12. 2026 (namestitev, izpis lastnika) |
| 17 | Korak 8: `Create a second token in Cloudflare. It is used now and is not saved.` ne pove, zakaj je potreben drugi žeton; koraki za žeton veljajo za staro stran | najdeno 30. 12. 2026 (lastnik); predlog celotnega besedila za terminal je spodaj; v kodi od `e35dd54`, na napravi še ni preizkušeno; potrjeno na VM 31. 12. 2026 (namestitev, izpis lastnika) |
| 18 | Korak 9: mapa na sveže formatiranem disku ni sprejeta, `[Errno 13] Permission denied`. Koren novega diska `ext4` je last `root`, program pa mapo ustvari kot navaden uporabnik in ne pove, kaj narediti. Zadene vsakogar z novim diskom | najdeno 30. 12. 2026 (lastnik); med testom rešeno s `sudo chown`. Predlog: program svojo mapo ustvari s `sudo` in jo da uporabniku, brez spreminjanja lastnika diska; preveri tudi obnovo na praznem disku; potrjeno in v kodi 31. 12. 2026, na napravi še ni preizkušeno; potrjeno na VM 31. 12. 2026 (namestitev, izpis lastnika) |
| 19 | Lastnik je razumel, da so Homepage in druge strani dostopne z interneta, ker se domena doma odpre že pred korakom 8. Niso: javni DNS za storitev, ki ni izbrana, vrne samo zasebni naslov strežnika, izbrane gredo prek Cloudflare. Koraki 6, 8 in 10 tega ne povedo | preverjeno 30. 12. 2026 iz brskalnika zunaj omrežja (Vaultwarden se odpre, Homepage ne); besedilo predlagano; potrjeno in v kodi 31. 12. 2026, na napravi še ni preizkušeno; potrjeno na VM 31. 12. 2026 (namestitev, izpis lastnika) |
| 20 | Naslov s `http://` se ne preusmeri na `https://`. Verjeten vzrok pri storitvah, odprtih prek Cloudflare: predor kliče Nginx Proxy Manager vedno s `https`, zato njegov `ssl_forced` ne vidi, da je človek prišel s `http`; Cloudflare sam ne preusmeri brez `Always Use HTTPS` | potrjeno 30. 12. 2026 (lastnik, Firefox na telefonu prek mobilnih podatkov, in `curl`): doma `301` na `https`, prek Cloudflare Vaultwarden in ntfy `200` brez šifriranja, Paperless ostane na `http`, Nextcloud se preusmeri sam. Začasno: `Always Use HTTPS` v Cloudflare (`SSL/TLS`, `Edge Certificates`), po vklopu vse štiri `301` na `https`, brez zanke. **Varnost, popravek pred 1.0:** strežnik naj sam preusmeri, kadar `X-Forwarded-Proto` pove `http` (še ni preizkušeno); po popravku preizkusi z izklopljenim `Always Use HTTPS`. Potrdil lastnik 30. 12. 2026: najprej preusmeritev na strežniku in preverjanje `http` v koraku 8; če na preizkusu ne dela, namestitev vklopi `Always Use HTTPS` prek API (drugi žeton dobi še `Zone Settings`: Edit). V kodi od `e35dd54` (po glavi `CF-Visitor`, ker `X-Forwarded-Proto` skozi predor ni zanesljiv), na napravi še ni preizkušeno; potrjeno na VM 31. 12. 2026: `Always Use HTTPS` izklopljen, `selftest` pri vseh štirih storitvah `opens from outside, only with https://` |
| 21 | `selftest` ima vrstico za Tailscale, za dostop prek Cloudflare pa ne: ne preveri, ali se izbrane storitve odprejo od zunaj in ali `http` vodi na `https`. Pri napaki 20 je zato pokazal 0 failed | najdeno 30. 12. 2026 (izpis in koda); predlog; potrjeno in v kodi 31. 12. 2026, na napravi še ni preizkušeno; potrjeno na VM 31. 12. 2026: `Always Use HTTPS` izklopljen, `selftest` pri vseh štirih storitvah `opens from outside, only with https://` |
| 22 | V Vaultwarden imajo vsi vnosi melSanKel izpolnjeno polje za kodo TOTP, čeprav je ni nihče nastavil. `src/vault_sync.py` vzame predlogo `bw get template item.login` in zamenja samo ime, geslo in naslov; vzorčna koda predloge ostane (`src/vault_people.py` ima `totp: None` in je v redu) | najdeno 30. 12. 2026 (lastnik), vzrok najden v kodi; popravek: nov vnos brez TOTP, pri obstoječih `mlsk vault sync` odstrani samo natanko to vzorčno kodo; v kodi od `e35dd54`, na napravi še ni preizkušeno |
| 23 | Predlog lastnika: glavni račun storitev naj ne bo ime uporabnika sistema, ampak ime, ki kaže pooblastilo, vendar ne navadni `admin`. Potrjeno `mlsk-admin` in `mlsk-admin@DOMENA` (B35). Zdaj `USER`: Uptime Kuma, What's Up Docker, ntfy, Mailpit, Paperless, Nextcloud, UrBackup; `USER@DOMENA`: Nginx Proxy Manager, Beszel in stik za Let's Encrypt. Pi-hole ima samo geslo | zapisano 30. 12. 2026; spremeni odločitev 3. 11. 2026 (`USER@DOMAIN`), potrjeno; v kodi od `e35dd54`, na napravi še ni preizkušeno, preveri obnovo kopije s starimi imeni |
| 24 | Gesla storitev imajo 14 znakov, samo črke in številke (približno 83 bitov); lastnik hoče za javno izdajo močnejša, ker so vsa v Vaultwarden | zapisano 30. 12. 2026. Predlagano: 24 znakov, črke, številke in `-`, `_`, `.`, prvi znak je črka; brez znakov, ki pokvarijo `.env`, Compose ali naslove. Izjema `scanner`: 12 črk in številk brez podobnih znakov (`0 O o 1 l I`), ker se vpiše na tiskalnik in velja samo v omrežju. Potrjeno (B35), dolžino za skener je lastnik želel krajšo od predlaganih 16; v kodi od `e35dd54`, na napravi še ni preizkušeno |
| 25 | `mlsk logs IME` v cevi (`mlsk logs vaultwarden \| tail -3`) se nikoli ne konča, ker čaka nove vrstice | najdeno 30. 12. 2026 (izpis); predlog: kadar izpis ne gre na zaslon, naj izpiše, kar je, in konča; potrjeno in v kodi 31. 12. 2026, na napravi še ni preizkušeno |
| 26 | Meni `mlsk access` ni razumljiv: `Set up Cloudflare again` je lastnik razumel kot menjavo domene, `Turn off Cloudflare` kot preklic domene. Nikjer ne piše, da se tu odpre ali zapre posamezna storitev in katere so odprte | najdeno 30. 12. 2026 (lastnik, E6); besedilo predlagano spodaj, še ni potrjeno; v kodi od `e35dd54`, potrjeno na VM 31. 12. 2026 |
| 27 | Pogoji drugih podjetij v kodi (B36): `The free plan is not for business use.` (Tailscale), `make a free account` (healthchecks.io), `A free name such as` (DuckDNS) | lastnik, 30. 12. 2026. Predlog: vrstica pri Tailscale odpade, `make an account`, `A name such as`; vse tri potrdil lastnik 30. 12. 2026; v kodi od `e35dd54`, na napravi še ni preizkušeno |
| 28 | `mlsk access`, izbira storitev: ne pokaže, katere so odprte. Izbira nadomesti celoten seznam, zato izbira samo ene brez opozorila zapre vse druge. Ponuja `Pause installation`, čeprav namestitve ni | najdeno 30. 12. 2026 (lastnik, E6); besedilo spodaj potrjeno 30. 12. 2026. Odprte storitve si mora program zapomniti (zdaj shrani samo ključ predora); v kodi od `e35dd54`, potrjeno na VM 31. 12. 2026 |
| 29 | `mlsk access`, `Add Tailscale`: znova vpraša za storitve in žeton Cloudflare, ker zažene vse izbrane načine | najdeno 30. 12. 2026 (lastnik, E7), popravljeno v `e35dd54`: nastavi se samo dodani način |
| 30 | Med dodajanjem Tailscale pride `Tailscale is not running`, ker je v nastavitvah, še preden je nameščen; nasvet `bash install.sh continue` tam ne pomaga | najdeno 30. 12. 2026 (lastnik), popravljeno v `e35dd54`: v nastavitve pride šele, ko dela. Besedila obvestil lastnik uredi na koncu |
| 31 | Podjetja domeno že uporabljajo za spletno stran in pošto. Zdaj program zahteva domeno brez obojega: zapis za samo domeno zavrne, če že obstaja, in poddomene Cloudflare v predoru ne pokrije. Mailpit ima `mail.DOMENA`, kar je pogosto ime pravega poštnega strežnika, zato bi v omrežju strežnika vodilo na Mailpit | najdeno v kodi 30. 12. 2026 ob vprašanju lastnika o pošti; odločitev lastnika 31. 12. 2026: podpreti oboje, ločeno domeno strežnika (priporočeno) in domeno, ki je že v rabi (B41); v kodi, s pravim Cloudflare še ni preizkušeno; vprašanji in izbira `[1]` delata na VM 31. 12. 2026, `[2]` še ne |
| 32 | `mlsk people`: vrstica `The accounts follow with: mlsk people apply` se izgubi, ker se takoj za njo znova izpišeta seznam in meni | najdeno 30. 12. 2026 (lastnik); besedilo spodaj potrjeno 30. 12. 2026; v kodi od `0697ec9`, na napravi še ni preizkušeno |
| 33 | `mlsk people`: nikjer ne piše, kaj je skupina; seznam nima naslovov stolpcev, zato ni jasno, da je zadnja beseda skupina | najdeno 30. 12. 2026 (lastnik); besedilo spodaj potrjeno 30. 12. 2026; v kodi od `0697ec9`, na napravi še ni preizkušeno |
| 34 | `mlsk mail on`: `Server:` ne pove, kaj vpisati, če kdo SMTP ne pozna | najdeno 30. 12. 2026 (lastnik), besedilo potrjeno; v kodi od `0697ec9`: najprej izbira Gmail ali drug ponudnik, pri Gmailu samo naslov in geslo za aplikacije; na napravi še ni preizkušeno |
| 35 | `mlsk people apply`: `Create it in the browser: New organization` ne pove, kje je; v Vaultwarden je pod `Vaults`, v seznamu `FILTERS`, pod `My vault` | najdeno 30. 12. 2026 (lastnik); potrjeno besedilo: `Vaultwarden needs an organization for the shared passwords.` in `Open Vaultwarden. On the left, under My vault, choose New organization and name it as your company.`; potrjeno, v kodi od `8f8f7a8`, na napravi še ni preizkušeno |
| 36 | Pri ponudniku, ki pošilja samo na potrjene naslove (Cloudflare), `mlsk mail on` reče, da gre pošta vsem na seznamu, preizkusi pa samo enega. Vabila drugim bi bila zavrnjena | najdeno 30. 12. 2026 ob F3; predlog: pri testnem sporočilu izbira `Everybody`, izpis pove, kdo je zavrnjen; potrjeno, v kodi od `8f8f7a8`, na napravi še ni preizkušeno; obvestilo na Telegram o nepotrjenem prejemniku prišlo 31. 12. 2026 |
| 37 | `mlsk people confirm` vpraša za vsako osebo posebej, pri več zaposlenih je to zamudno | najdeno 30. 12. 2026 (lastnik); predlog spodaj; potrjeno, v kodi od `8f8f7a8`, na napravi še ni preizkušeno |
| 38 | Obvestilo `Mail could not be sent` pove samo `it refused the message`, ne pa komu in zakaj | najdeno 30. 12. 2026 (lastnik); vzrok iz dnevnika: `554 5.7.1 destination address is not a verified address`, eden od prejemnikov pri Cloudflare še ni bil potrjen; predlog spodaj; potrjeno, v kodi od `8f8f7a8`, na napravi še ni preizkušeno |
| 39 | Vaultwarden: prijave strežnika so v osebnem trezorju lastnika, pomešane z zbirkami oseb. Zbirka `IT` obstaja, a je prazna, zato vloga `it` gesel za upravljanje ne dobi (načrt, razdelek 2) | najdeno 30. 12. 2026 (lastnik in koda); odločitev lastnika 30. 12. 2026: prijave strežnika vidi samo `owner`, vsaka oseba `it` vidi samo svoje prijave, tudi zato, da dnevniki povedo, kdo je kaj naredil; predlog: ločena zbirka `Server` samo za `owner`, `IT` ostane za tisto, kar `owner` namenoma deli; zbirka `Server` in orodja za zdaj brez osebnih računov: potrjeno 30. 12. 2026; v kodi `baecabc`, na napravi še ni preizkušeno |
| 40 | Po ustvarjanju organizacije Vaultwarden odpre Admin Console, kjer prijav ni; preklop v Password Manager ni očiten | najdeno 30. 12. 2026 (lastnik); besedilo predlagano, lastnik ga ni posebej potrdil; v kodi `8b0837f`, na napravi še ni preizkušeno |
| 41 | Vloga `it` je v Nextcloud v skupini `admin`, zato lahko oseba `it` drugi osebi zamenja geslo in se prijavi v njenem imenu. V Paperless ureja `workflow`, s katerim si lahko dodeli pravice do novih dokumentov | najdeno 30. 12. 2026 (vprašanje lastnika, koda, dokumentacija Nextcloud; na napravi ni preizkušeno); zahteva lastnika: `it` ne sme delovati v imenu druge osebe in ne dobi dostopov drugih, to ima samo `owner`; predlog: `it` v Nextcloud navaden uporabnik, v Paperless ureja samo polja in poti shranjevanja, opis vloge `Helps with the services. Cannot manage the server or other people's accounts.`; potrjeno 30. 12. 2026 (B38); v kodi `8b0837f`, na napravi še ni preizkušeno |
| 42 | Obnova, del 3: pod naslovom piše, da izbereš storitve in v Cloudflare ustvariš drugi žeton, in za Tailscale še drugi čas. Pri obnovi je za Cloudflare vse že v kopiji (`scripts/access-cloudflare.sh` konča takoj), vpraša samo Tailscale, in to le, če je v kopiji | najdeno 30. 12. 2026 (izpis lastnika, koda); besedilo za obnovo samo iz načinov, ki kaj zahtevajo; potrjeno 30. 12. 2026; v kodi `04a0175`, na napravi še ni preizkušeno |
| 43 | Med prijavo v Tailscale se izpiše tuja vrstica `Some peers are advertising routes but --accept-routes is false`, ki uporabniku nič ne pove | najdeno 30. 12. 2026 (izpis lastnika); vrstice ne pokaži; potrjeno 30. 12. 2026; v kodi `04a0175`, potrjeno na VM 31. 12. 2026 |
| 44 | Seznam kopij pri obnovi pokaže samo velikost arhiva (89 MiB), datoteke velikih storitev so posebej v mapi `restic`, zato je videti, kot da videa (860 MB) ni v kopiji | najdeno 30. 12. 2026 (vprašanje lastnika, koda); predlog: vrstica pod seznamom, lastnik je ni posebej potrdil; v kodi `04a0175`, na napravi še ni preizkušeno |
| 45 | Šumnik, vtipkan pri `Choice`, izpiše `'utf-8' codec can't decode byte 0xc5 in position 1`, ker izbris v terminalu pusti pol znaka. Obnova je vprašanje ponovila, drugje lahko ista napaka program ustavi | najdeno 30. 12. 2026 (izpis lastnika, koda `src/interaction.py`); predlog: povsod isto vprašanje znova z razumljivim sporočilom; potrjeno 30. 12. 2026; v kodi `5e061f5`, na napravi še ni preizkušeno |
| 46 | Pri obnovi vprašanje o naslovu kaže na korak 4 (`melSanKel does this in step 4`), obnova pa to naredi v delu 3 | najdeno 30. 12. 2026 (izpis lastnika, koda `src/setup_config.py`); predlog: pri obnovi `in part 3`; potrjeno 30. 12. 2026; v kodi `04a0175`, na napravi še ni preizkušeno |
| 47 | Pred kopijo piše `Nextcloud: 1 MiB`, čeprav so njene datoteke večje od 860 MB, isti vzrok kot 44 | najdeno 30. 12. 2026 (izpis lastnika); predlog: velikost pri velikih storitvah izpusti; potrjeno 30. 12. 2026; v kodi `b81d279`, na napravi še ni preizkušeno |
| 48 | `mlsk people` vpraša samo `Name`, zato lastnik vpiše le ime in dve osebi z istim imenom dobita `gregor` in `gregor2`. Z imenom in priimkom program že naredi `ime.priimek` | najdeno 30. 12. 2026 (lastnik, koda `src/accounts.py`); predlog: vprašanje `First and last name`, z zgledom, in po vnosu pokaži uporabniško ime; oblika `ime.priimek` ostane; potrjeno 30. 12. 2026; v kodi `8b0837f`, na napravi še ni preizkušeno |
| 49 | Po odhodu osebi ostane račun v Vaultwarden z osebnim trezorjem | zahteva lastnika 30. 12. 2026: strežnik je za podjetje, zato po odhodu tudi osebni trezor ne ostane; spremeni razdelek 2 načrta (`Odhod`). Predlog: `mlsk people remove` račun onemogoči in odjavi vse naprave, `mlsk people delete` ga s trezorjem trajno izbriše (skrbniška stran Vaultwarden ima za oboje svoj naslov, `mlsk` jo že zna začasno odpreti); koraka in besedilo potrjena 30. 12. 2026; v kodi `baecabc`, potrjeno na VM 31. 12. 2026 |
| 50 | Po odhodu ostane naslov osebe v Cloudflare med potrjenimi prejemniki (Email Routing, `Destination addresses`) | predlog lastnika 30. 12. 2026; predlog: `mlsk people delete` pri pošti prek Cloudflare pove, kje se naslov izbriše, brez širšega žetona; potrjeno 30. 12. 2026, v kodi, potrjeno na VM 31. 12. 2026 |
| 51 | Nextcloud: `owner`, ki ni član skupine, njene mape ne vidi. Načrt (razdelek 2) pravi, da `owner` vidi vse skupne mape, tudi besedilo vloge pravi `Sees everything that is shared` | najdeno 30. 12. 2026 v kodi (`src/services/nextcloud.py`), na VM ni preizkušeno (dokument, ki ga vidijo vsi, je bil najverjetneje v Paperless); `owner` v seznamu ni član skupine `Test`; potrjeno 30. 12. 2026 (B40): samo ogled; v kodi, potrjeno na VM 31. 12. 2026 |
| 52 | UrBackup ima svojo stran `Mail`, ki je prazna, zato ob usodni napaki sam ne pošlje ničesar | vprašanje lastnika 30. 12. 2026; predlog: strežnik za pošto vnaprej nastavi na Mailpit kot pri Vaultwarden in Paperless, naslov skrbnika je glavni račun; poročil UrBackup ne vklopi, ker o kopijah javlja `mlsk watch`; besedila obvestil na koncu; potrjeno in v kodi 31. 12. 2026, testna pošta iz UrBackup 31. 12. 2026 prišla v Mailpit na naslov skrbnika |
| 53 | Windows: `mlsk computer add` ne pove, kaj se bo kopiralo (`C:\Users`, na svojem disku tudi slika diska C), in da se to na računalniku ne spreminja (`allow_config_paths=False`). Lastnik je želel samo eno mapo na D | najdeno 30. 12. 2026 (lastnik, koda); odločitev lastnika 30. 12. 2026: brez vprašanja, melSanKel naredi priporočeno (uporabniki in enkrat na teden cel disk C), podrobnosti vsak nastavi v UrBackup; ukaz to pove in da naslov; v kodi, potrjeno na VM 31. 12. 2026 |
| 54 | Nextcloud obljublja `Files, calendars and contacts for everybody`, namestitev pa doda samo aplikacijo za skupne mape. Calendar in Contacts verjetno nista nameščena | najdeno 30. 12. 2026 v kodi (`src/services/nextcloud.py`), potrjeno na VM: samo Dashboard, Files, Office, Photos, Teams in Activity; predlog: Calendar, Contacts in Deck ob namestitvi, napaka pri dodatku ne ustavi namestitve; potrjeno 30. 12. 2026, v kodi, potrjeno na VM 31. 12. 2026 |
| 55 | Nextcloud: `More apps` kot skrbnik odpre `502 Bad gateway`, `/settings/apps/discover` dela | najdeno 30. 12. 2026 (lastnik); ob 23.17 je ista stran delovala; dnevnik posrednika ob 22.57 pravi `nextcloud could not be resolved`, posrednik je bil tik prej znova zagnan: Nextcloud je takrat stal, najverjetneje zaradi `sudo mlsk backup now` (J1). Ni napaka nastavitev; lastnik potrdi, da je kopijo zagnal ob 22.55. Namesto `502` stran, ki pove, da storitev trenutno ne dela (`503`); potrjeno 30. 12. 2026, v kodi, na napravi še ni preizkušeno |
| 56 | Nextcloud, `Security & setup warnings`: 4 napake v dnevniku, HSTS ni nastavljen, AppAPI nima strežnika, ni privzete države za telefonske številke, ni ID strežnika, dvostopenjska prijava ni obvezna | najdeno 30. 12. 2026 (izpis lastnika); predlog: AppAPI izklopi, državo vzemi iz časovnega pasu, nastavi ID in HSTS za Nextcloud, dvostopenjske prijave ne vsili; potrjeno 30. 12. 2026, v kodi, potrjeno na VM 31. 12. 2026: ostaneta samo podatek, da dvostopenjska prijava ni obvezna (namenoma), in 7 napak v dnevniku, vse `OCA\Theming\Jobs\MigrateBackgroundImages`, stopnja `prepare`: znana lastnost sveže namestitve Nextcloud (mapa `theming/global` še ne obstaja, opravilo se ponavlja, dokler ne nastane), od 11:15 jih ni več; neškodljivo, brez popravka |
| 57 | `mlsk help all` ne pove, da `mlsk scanner` pokaže naslov mape, uporabnika in kje je geslo; enako `mlsk outage-alarm` brez dodatka | najdeno 30. 12. 2026 (lastnik, pregled vseh ukazov); v kodi, test odslej zahteva vsak ukaz in vsako dejanje v pomoči; potrjeno na VM 31. 12. 2026 |
| 58 | `mlsk list` pri storitvi Scanner nima naslova | predlog lastnika 30. 12. 2026: pokaži pot za Windows; v kodi, pot na strežniku ostane v `mlsk scanner`; na napravi še ni preizkušeno |
| 59 | V seznamih nekatere vrstice nimajo časa (`✓ AutoKuma`), ker se čas pod eno sekundo ne pokaže; videti je, kot da manjka | najdeno 31. 12. 2026 (lastnik); v seznamih zdaj piše `(under 1 s)`; potrjeno 31. 12. 2026, v kodi, na napravi še ni preizkušeno |
| 60 | Telegram po kopiji pravi `105 MiB`, brez datotek Nextcloud in Paperless, isti vzrok kot 44 in 47 | najdeno 31. 12. 2026 (izpis lastnika); uredi skupaj z besedili obvestil na koncu |
| 61 | `mlsk handover` pove samo `Local folder, Samba share`, ne pa, kje sta | najdeno 31. 12. 2026 (lastnik); vsaka kopija ima svojo vrstico z mestom; v kodi, potrjeno na VM 31. 12. 2026 |
| 62 | Po `reset` ostane mapa `~/.config/rclone`, ki jo naredi rclone | najdeno 31. 12. 2026 (`snapshot diff`); `reset` jo odstrani, kadar je prazna; v kodi, potrjeno na VM 31. 12. 2026 |
| 63 | Homepage nima povezave `Tailscale Admin`, če je bil Tailscale dodan pozneje z `mlsk access` | najdeno 31. 12. 2026 (lastnik); povezava odslej pride in gre z načinom dostopa; v kodi, potrjeno na VM 31. 12. 2026 |
| 64 | Homepage je v omrežju brez prijave, program tega ne pove | odločitev lastnika 31. 12. 2026: ostane brez prijave; povzetek po namestitvi pove, da jo odpre vsak v omrežju in naj bodo gostje na svojem WiFi; z interneta je ni mogoče odpreti (preverjeno v kodi); v kodi, na napravi še ni preizkušeno; potrjeno na VM 31. 12. 2026 (namestitev, izpis lastnika) |
| 65 | `uninstall` ne odstrani paketov, če sistem ravno takrat sam nalaga posodobitve; seznam paketov se izpiše po eno črko v vrsti in razloga ni | najdeno 31. 12. 2026 (P16 v CI, na napravi ne); odstranitev odslej počaka do 5 minut, pove razlog in izpiše ukaz; vzrok sklepan iz kode in izpisa, sporočila apt v dnevniku ni bilo |
| 66 | Dodatni disk na VM: `/dev/sdb · unknown transport · Virtual Disk`, brez velikosti | najdeno 31. 12. 2026 (lastnik); Hyper-V ne pove, kako je disk priklopljen; zdaj `/dev/sdb · 60.0 GiB · Virtual Disk`, vrsta priklopa samo, kadar je znana; potrjeno 31. 12. 2026, v kodi, na napravi še ni preizkušeno; potrjeno na VM 31. 12. 2026 (izpis lastnika) |
| 67 | Disk, ki ima datotečni sistem neposredno, brez particij, je v seznamu prikazan kot `no partitions`, kot da je prazen; pred izbrisom vpraša, ne pove pa, da so na njem podatki | najdeno v kodi 31. 12. 2026; predlog: `ext4 without partitions, it may hold data`; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, na napravi preveri pri U12 |
| 68 | Pred `Is your domain in Cloudflare and shown there as Active?` ni prazne vrstice, vprašanje se drži prejšnjega odgovora | najdeno 31. 12. 2026 (izpis lastnika); v kodi, na napravi še ni preizkušeno |
| 69 | Korak 2: v seznamu `Downloading services` ni vrstice `Homepage`, storitev pa pozneje teče | najdeno 31. 12. 2026 (izpis lastnika); v CI z isto kodo je vrstica tam; vzrok še ni znan, najprej dnevnik dogodkov; dogodek S21 pove, da je bila slika prenesena (20 s, OK), manjkala je samo vrstica na zaslonu; v kodi vzroka ni videti, preveri ob naslednji namestitvi; 31. 12. 2026 je pri obnovi z zaslona izginila še ena že izpisana vrstica (lastnik jo je videl), zato je verjetneje prikaz terminala v Windows kot program; ni dokazano. **Pojasnjeno 1. 1. 2027, ni napaka programa:** v izpisu obnove je `ssh` končal trikrat in trikrat manjka točno ena vrstica, vedno 28 vrstic nad novim pozivom `PS C:\>`, torej na vrhu okna (`[2] Reserve it in the router`, `Settings` v `SELFTEST`, naslov `SAFE SSH`). Prvo je lastnik prej videl in kopiral. Vrstico izgubi okno PowerShell, ko se `ssh` konča |
| 70 | `mlsk people edit`: primer na vrhu ima pred `- name` dva presledka, shranjeni vnosi pa nobenega, zato vnos po primeru ni veljaven; pri tabulatorju sporočilo ne pove vzroka | najdeno 31. 12. 2026 ob pripravi seznama; shranjeni vnosi imajo zamik kot primer, sporočilo `Line 16 starts with a tab. Use spaces`; potrjeno 31. 12. 2026, v kodi, potrjeno na VM 31. 12. 2026 |
| 71 | Meni skupin ne ponudi, da skupina česa sploh nima (`none`), datoteka to pozna | najdeno 31. 12. 2026; `[4] Nothing, this group does not need it`; potrjeno 31. 12. 2026, v kodi, potrjeno na VM 31. 12. 2026 |
| 72 | `mlsk people edit`: če je v datoteki dvakrat `groups:` ali `people:` (nekdo prilepi celoten seznam pod starega), velja samo zadnji del, prejšnje osebe izginejo brez opozorila | najdeno 31. 12. 2026 v kodi ob vprašanju lastnika; predlog: dela se združita, ista skupina ni napaka, ista oseba je napaka; potrjeno 31. 12. 2026, v kodi, potrjeno na VM 31. 12. 2026: celoten seznam pod starim, 5 oseb, nihče ne izgine |
| 73 | Navodilo na vrhu datoteke oseb ne pove, kako se nastavijo pravice skupine | vprašanje lastnika 31. 12. 2026; besedilo potrjeno 31. 12. 2026, v kodi, na napravi še ni preizkušeno |
| 74 | `mlsk people edit`: ista oseba, prilepljena dvakrat, dobi še drugo napako `this id belongs to somebody else`, ki zavaja | najdeno 31. 12. 2026 (izpis lastnika); pri istem e-naslovu ostane samo prva napaka; v kodi, na napravi še ni preizkušeno |
| 75 | `mlsk mail on`: za Cloudflare je treba izbrati drugega ponudnika in ročno vpisati strežnik, vrata in uporabnika, navodil za žeton ni | zahteva lastnika 31. 12. 2026; Cloudflare je svoja izbira, kadar je domena tam, z navodili za `Email Sending` in žeton; vpraša samo žeton in pošiljatelja; besedilo potrjeno 31. 12. 2026, v kodi, navodila in vnos žetona potrjena na VM 31. 12. 2026 |
| 76 | `mlsk mail on`, `Everybody`: nepotrjen prejemnik je izpisan kot `The mail server does not accept mail for ...`, ponujena je sprememba nastavitev, žeton je treba vpisati znova | najdeno 31. 12. 2026 (izpis lastnika); Cloudflare naslov zavrne že pri RCPT (550 5.7.1), ne po DATA; zdaj vrstica za vsako osebo, `has not confirmed the address yet, so no mail goes there`, in pot do potrditve; brez vnovičnega žetona; po zamisli lastnika, v kodi, potrjeno na VM 31. 12. 2026, v `mail on` in `mail test` |
| 77 | `mlsk mail on`: če je nastavitev prava, prejemnik testa pa ni potrjen, se nastavitev in žeton ne shranita | najdeno 31. 12. 2026 (izpis lastnika); zdaj `[1] Turn it on`, `[2] Try again`, `[3] Not now, save nothing`, tudi drugod `Not now` pove, da se nič ne shrani; v kodi, na napravi še ni preizkušeno |
| 78 | `mlsk people apply`: `needs the Vaultwarden account of the owner` zavaja, ker je `owner` tudi oseba s seznama | vprašanje lastnika 31. 12. 2026; zdaj `the main Vaultwarden account for this, the one from the installation`; potrjeno 31. 12. 2026, v kodi, potrjeno na VM 31. 12. 2026 |
| 79 | `mlsk people confirm` zahteva glavno geslo, tudi če povabila še nihče ni sprejel; imena so v eni dolgi vrstici, pri veliko osebah nepregledno | najdeno 31. 12. 2026 (lastnik); predlog: stanje prebere iz baze Vaultwarden brez gesla, geslo vpraša šele, ko je kaj narediti, vsaka oseba v svoji vrstici; potrjeno 31. 12. 2026, v kodi, potrjeno na VM 31. 12. 2026: seznam pred geslom, pri `Not now` brez gesla |
| 80 | Obvestilo, da je nekdo sprejel povabilo, pride samo za prvega: dokler ta ni potrjen, se o naslednjih ne pove nič | vprašanje lastnika 31. 12. 2026, najdeno v kodi; zdaj pride obvestilo za vsakega novega, tudi če prejšnji še čaka; v kodi, na napravi še ni preizkušeno |
| 81 | Nextcloud: vsaka oseba dobi 62,6 MB vzorčnih datotek (Photos, Templates, Nextcloud Manual ...), ki gredo tudi v kopije | najdeno 31. 12. 2026 (posnetki lastnika); predlog: novi računi brez vzorčnih datotek; potrjeno 31. 12. 2026, v kodi, na napravi še ni preizkušeno |
| 82 | Nextcloud: če se trgovina z dodatki enkrat ne oglasi, se priprava skupnih map ustavi (`Could not download app groupfolders`) | najdeno 31. 12. 2026 (P15 v CI, na napravi ne); odslej poskusi trikrat, z vmesnim čakanjem; v kodi |
| 83 | Paperless: v skeniranem slovenskem listu ni niti enega šumnika (`rdedim`, `Di5eie`), iskanje po besedi s šumnikom ga ne najde | najdeno 31. 12. 2026 (lastnik); program optičnega bralnika (Canon IJ Scan Utility) je v PDF že zapisal svoje slabo besedilo, Paperless pa ga v načinu `auto` prevzame in sam ne bere; ponovljeno z istim PDF: `skip-text` da napačno, `redo-ocr` s `slv` pravilno, navaden digitalni PDF ostane nedotaknjen; zdaj `PAPERLESS_OCR_MODE=redo`; na VM 31. 12. 2026 z ročno nastavitvijo `redo` vsi šumniki pravilni; v kodi |
| 84 | 4 GB pomnilnika je za jedro, Nextcloud, Paperless in več oseb malo, strežnik redno uporablja swap | najdeno 31. 12. 2026 (lastnik, Beszel); program pri dodatkih pove potrebo vsakega, skupne ne; izmerjeno 31. 12. 2026 v mirovanju: jedro 1,1 GiB, Paperless 1,2, Nextcloud 0,2, UrBackup 0,04; opozorilo po izbiri dodatkov, v povzetku in pri `mlsk extra add` (jedro 2 GB, Paperless 2, Nextcloud 1, UrBackup 0,5); potrjeno 31. 12. 2026, v kodi, na napravi še ni preizkušeno |
| 85 | Paperless: navadna oseba svojega dokumenta ne more deliti, `Permissions` in `Settings` izpišeta `Error retrieving groups`, `Error retrieving users` (403), seznam skupin je prazen | najdeno 31. 12. 2026 (posnetki lastnika); vsem je manjkala pravica videti imena oseb in skupin; zdaj jih vidijo, spreminjati jih ne morejo; v kodi, potrjeno na VM 31. 12. 2026 (posnetki lastnika): nastavitve se shranijo, oznaka `Sales` deli dokument samo s skupino Sales, menija `Workflows` ni |
| 86 | Paperless: navadna oseba ne more shraniti svojih nastavitev, tudi jezika ne (403 na `ui_settings`); v meniju ima `Workflows` in `Users & Groups` | najdeno 31. 12. 2026 (posnetek lastnika); `Save` zahteva pravico `add`; zdaj jo ima, `Workflows` je skrit, `Users & Groups` ostane (B46); v kodi, potrjeno na VM 31. 12. 2026 (posnetki lastnika): nastavitve se shranijo, oznaka `Sales` deli dokument samo s skupino Sales, menija `Workflows` ni |
| 87 | Obnova: če slike ni mogoče prenesti, program pošlje preverjat internet in razloga ne pove; ob omejitvi Docker Hub bi lahko vzel drugo različico | najdeno 31. 12. 2026 (P16 v CI, Uptime Kuma); omejitev je zdaj imenovana, sicer je izpisan razlog Dockerja; ob omejitvi druge različice ne vzame; velja tudi za namestitev in `mlsk`; besedilo potrjeno 31. 12. 2026, v kodi; P16 31. 12. 2026 (run 53038332429): omejitev Docker Hub je res vzrok, sporočilo jo imenuje |
| 88 | Vaultwarden v spletu ob prijavi vedno znova ponuja razširitev in predstavitev | najdeno 31. 12. 2026 (posnetki lastnika, zasebno okno); odločitev je shranjena samo v brskalniku; Vaultwarden 1.37.5 ima za to nastavitev `CLIENT_SUPPRESS_ONBOARDING`; zdaj vklopljena; potrjeno 31. 12. 2026, v kodi, na napravi še ni preizkušeno |
| 89 | Storitev, ki se zapre in kmalu spet odpre, se na napravi, ki jo je odprla vmes, nekaj časa ne odpre (`timeout`), doma dela | najdeno 31. 12. 2026 (lastnik, Vaultwarden); verjeten vzrok, ne dokazan: naprava si do 5 minut zapomni domači naslov iz zapisa `*`; `mlsk access` to po odprtju pove; v kodi, na napravi še ni preizkušeno |
| 90 | `mlsk access`: `Open services` se na koncu izpiše še enkrat, pred izbiro storitev in pred zadnjo vrstico manjka prazna vrstica | najdeno 31. 12. 2026 (izpis lastnika); potrjeno, v kodi, na napravi še ni preizkušeno |
| 91 | `mlsk access`, Tailscale: `Pause installation`, čeprav namestitve ni | najdeno 31. 12. 2026 (izpis lastnika); zdaj `Stop`; potrjeno, v kodi, na napravi še ni preizkušeno |
| 92 | `mlsk handover`, `When the server breaks`: korak 2 pravi samo `Run: bash install.sh restore`, ne pove pa, od kod program na novi napravi | najdeno 31. 12. 2026 (izpis lastnika); `RESTORE.txt` to ima; zdaj pove tudi `git clone`; besedilo potrjeno 31. 12. 2026, v kodi, na napravi še ni preizkušeno |
| 93 | `uninstall`: kopije računalnikov na odklopljenem disku ostanejo, v končnem seznamu `Stays` pa jih ni; omenjene so samo na začetku | najdeno 31. 12. 2026 (izpis lastnika); vrstica `Computers` s potjo; besedilo potrjeno 31. 12. 2026, v kodi, na napravi še ni preizkušeno |
| 94 | Obnova na novi napravi se ustavi, če naprava nima naslova iz kopije: zahteva rezervacijo v usmerjevalniku in ponovni zagon, čeprav zna melSanKel naslov nastaviti sam (kot ob namestitvi). Zadene skoraj vsako obnovo na novi napravi in tudi obnovo po `uninstall` | najdeno 31. 12. 2026 (izpis lastnika); predlog: vprašanje `Set it on this server` ali `Reserve it in the router`, naslov se zamenja pred delom 1; zaseden naslov in drugo omrežje imata svoje sporočilo; besedila potrjena 31. 12. 2026, v kodi, potrjeno na VM 31. 12. 2026 |
| 95 | Obnova iz mape na strežniku tiho vzame najnovejšo kopijo, pri Sambi pa pokaže seznam | najdeno 31. 12. 2026 (lastnik); isti seznam povsod, ena sama kopija je samo imenovana, pregledajo se tudi podmape; potrjeno 31. 12. 2026, v kodi, potrjeno na VM 31. 12. 2026 |
| 96 | Začetna vprašanja: `This server has 3.8 GiB of memory now, because its memory is dynamic` | ni napaka, 1. 1. 2027: lastnik je 31. 12. 2026 vklopil Dynamic Memory (4 do 6 GB), besedilo torej drži. Še za preveriti na VM s stalnim pomnilnikom (Ubuntu): `dynamic_memory()` gleda samo, ali je naložen gonilnik `hv_balloon`, ki je lahko naložen tudi brez Dynamic Memory |
| 97 | Korak 5, domena v uporabi: `Your router does not pass on the address of example.com`, čeprav usmerjevalnik naslov spusti skozi. Program usmerjevalnik vpraša po `proxy.DOMENA` takoj, ko zapis nastane; usmerjevalnik si odgovor `ne obstaja` zapomni, po zapisu SOA do ene ure. Pri domeni samo za strežnik se to ne zgodi, ker je ime vsakič novo (`domain_address.new_name`) | potrjeno 1. 1. 2027: `nslookup` lastnika (`proxy` prek usmerjevalnika `Non-existent domain`, `vault` vrne pravi naslov, 1.1.1.1 pozna oba) in ponovitev v kodi. Predlog: usmerjevalnik se vpraša šele, ko ime pozna internet; preden program trdi, da blokira, preizkusi še imena drugih storitev. Koda po koncu kroga; med krogom izbrano `My router cannot do this`, ki nadaljuje brez spremembe; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, na napravi preveri pri U12 |
| 98 | Isti korak: besedila imenujejo golo domeno (`example.com leads to ...`, `does not pass on the address of example.com`), ta pa pri domeni v uporabi vodi na spletno stran podjetja in ne na strežnik | najdeno v kodi 1. 1. 2027; predlog: pri domeni v uporabi naj bo v besedilu ime, ki je bilo res preverjeno (`proxy.example.com`); potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, na napravi preveri pri U12 |
| 99 | `~/melSanKel-changes.txt`: v delu o varnosti ni bota za Telegram, čeprav lahko ustavi storitve in znova zažene strežnik. Datoteka se osveži samo enkrat na dan, zato po `mlsk telegram bot ... enable` ali `mlsk ssh setup` do naslednjega dne kaže staro stanje | najdeno 1. 1. 2027 (izpis lastnika, koda); predlog: točka o botu v delu o varnosti in takojšnja osvežitev po vklopu bota in po `mlsk ssh setup`; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, PASS na VM 1. 1. 2027 |
| 100 | `mlsk ssh setup`, 1. korak: `ssh-keygen` najprej vpraša `Enter file in which to save the key`, navodilo tega ne omeni, zato se uporabnik ustavi | najdeno 1. 1. 2027 (lastnik); predlog: `Press Enter when it asks for the file.` in pojasnilo, da se geslo ključa med tipkanjem ne vidi; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, na napravi preveri pri U12 |
| 101 | `selftest --all`, Vaultwarden: `Add people: sudo mlsk vault signups open` odpre registracijo vsem, čeprav je zdaj prava pot `mlsk people` | najdeno 1. 1. 2027 (izpis lastnika); predlog: `Add people: mlsk people`; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, PASS na VM, `selftest --all` 1. 1. 2027 |
| 102 | `mlsk ssh setup`: dve prijavi v novem oknu in potrditev `It works, keep it` so odveč, lastnik se je že uspešno prijavil | najdeno 1. 1. 2027 (lastnik). Prva prijava preveri samo ključ, druga pa, ali zaklenjen strežnik osebo res spusti noter; druga zajame tudi prvo in se sama vrne po 5 minutah. Predlog: samo ena prijava, po vklopu; program jo zazna sam in zaključi brez vprašanja, `Ctrl+C` vrne stare nastavitve. Potek z eno prijavo potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, PASS na VM 1. 1. 2027: ena prijava, zaznana sama |
| 103 | Napačno vtipkan ukaz ali dejanje (`mlsk ssh add`, `mlsk ssh help`, `mlsk users`) izpiše `usage: ... invalid choice` s seznamom vseh ukazov, tudi notranjih. Velja za vse ukaze; `-h` ne pove, kaj kateri del naredi | najdeno 1. 1. 2027 (lastnik); predlog: `help`, `-h` in napačno dejanje pokažejo isto kot `mlsk help IME`, pri neznanem ukazu do trije podobni; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, PASS na VM 1. 1. 2027: `mlsk ssh ad`; velja za vse ukaze. Besedilo: `✗ mlsk ssh does not know "ad"` in pod njim pomoč; `✗ There is no command "users". Did you mean:` in največ trije podobni, nato `All commands: mlsk help` |
| 104 | `mlsk ssh users add NAME` je predolgo: lastnik je dvakrat vtipkal `mlsk ssh add`, tako je bil tudi njegov prvotni predlog. `mlsk ssh` pokaže iste osebe kot `mlsk ssh users` | najdeno 1. 1. 2027; predlog: `mlsk ssh`, `mlsk ssh setup`, `mlsk ssh add NAME`, `mlsk ssh remove NAME`, brez `users`; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, PASS na VM 1. 1. 2027; `mlsk ssh` na koncu pokaže `Somebody else, or one more key:  mlsk ssh add NAME` in `Take the access away:  mlsk ssh remove NAME` |
| 105 | Dve osebi na istem računalniku: `ssh drago@...` zavrne, ker `ssh` sam ponudi samo ključ z običajnim imenom; program ne pove, kako narediti in uporabiti drugi ključ | najdeno 1. 1. 2027 (lastnik: dodati v navodila); predlog: pri zavrnitvi `gregor uses this key` ukaz za drugi ključ (`ssh-keygen -t ed25519 -f ...`), po dodajanju vrstica `ssh -i FILE ...`, obširneje v README; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, PASS na VM 1. 1. 2027 |
| 106 | Prva prijava novega skrbnika: po zamenjavi gesla Debian zapre povezavo in se je treba prijaviti znova, program tega ne napove | najdeno 1. 1. 2027 (izpis lastnika); predlog: `At the first sign-in the server asks for a new one and closes the window. Then Drago signs in again.`; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, PASS na VM 1. 1. 2027 |
| 107 | `mlsk ssh ... remove`: našteje šest ukazov `mlsk password change ...`, ob odhodu lastnika (`mlsk people apply`) pa program ista gesla ponudi zamenjati sam | najdeno 1. 1. 2027 (izpis lastnika); predlog: isto vprašanje `New passwords for ...?` z `Change them now (recommended)`; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, PASS na VM 1. 1. 2027 |
| 108 | Po `mlsk ssh ... remove` ostane `user@1001.service` v stanju `failed`, zato `mlsk watch` in `selftest` javita `a system service failed`. `remove_user` po `loginctl terminate-user` takoj pošlje še `pkill -KILL`, ki ubije tudi upravljalnik seje tega uporabnika, preden se ustavi sam | najdeno 1. 1. 2027 (izpis lastnika), napaka v najini kodi; popravek v kodi 1. 1. 2027, PASS na VM 1. 1. 2027 (`systemctl --failed` prazen): počaka, da se seja konča, ubije samo ostanke in počisti stanje enote; P18 naj na koncu preveri, da ni nobene enote `failed`. Na VM: `sudo systemctl reset-failed user@1001.service`; opozorilo in `The system services run again` sta prišla na Telegram |
| 109 | `mlsk people apply`, organizacija: če je program po `Done, check it` ne najde, samo ponovi isto navodilo in ne pove, da je ni našel | najdeno 1. 1. 2027 (izpis lastnika); predlog: `✗ There is no organization in this account yet.` z imenom računa; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, na napravi preveri pri U12 |
| 110 | `mlsk people apply`: približno ena minuta na osebo (časi sporočil v Mailpit, 12 oseb), pri 50 osebah torej skoraj ena ura; program tega ne napove in ne pokaže, koliko jih je že | najdeno 1. 1. 2027; predlog: napoved časa in števec `3 of 12`. Posebej poglej, kaj vzame največ časa; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, PASS na VM 1. 1. 2027 (`(1 of 2)`, `(2 of 2)`) |
| 111 | Nextcloud ob novem računu sam pošlje `Welcome aboard NAME` z gumbom `Set your password`, Vaultwarden pa povabilo. Kdor si geslo nastavi prek gumba, ima v Vaultwarden geslo, ki ne velja več | potrjeno 1. 1. 2027 (slika lastnika); predlog: to sporočilo izklopiti (`occ config:app:set core newUser.sendEmail --value=no`, P15 1. 1. 2027: `user:add` to upošteva, brez nastavitve eno sporočilo, z njo nobenega), oseba dobi samo povabilo v Vaultwarden, kjer so naslov, ime in geslo; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, PASS na VM 1. 1. 2027: v Mailpit samo povabili za Vaultwarden |
| 112 | Chrome naslov `vault.DOMENA` zavrne z rdečo stranjo `Dangerous site` (Google Safe Browsing, `phishing`), dobro uro po odprtju navzven. Enako poročajo uporabniki Vaultwarden drugje; pri Immich je označena poddomena prizadela celo domeno | najdeno 1. 1. 2027 (slika lastnika), zelo verjetno lažni alarm. **Pomembno za domeno v uporabi (B41): lahko prizadene tudi spletno stran podjetja.** Viri: vaultwarden.discourse.group/t/967, immich.app/blog/google-flags-immich-as-dangerous. Označen je samo `vault`, vse druge strani se v Chromu odprejo brez opozorila (lastnik, 1. 1. 2027, vse povezave s Homepage). **Odločitev lastnika 1. 1. 2027:** odloči strogo uporabnik. Če je domena v uporabi in je izbran Vaultwarden, program v koraku 8 pove tveganje (`Browsers sometimes take the sign-in page of Vaultwarden for a false copy of Bitwarden and show a red warning. Your website uses the same domain and can get the warning too.`) in vpraša `[1] Open it from outside` ali `[2] Keep it in your network only`, brez priporočila. Pri domeni samo za strežnik samo obvestilo in pot za prijavo Googlu; v kodi 1. 1. 2027, vprašanje na VM 1. 1. 2027 potrjeno: lastnik je izbral `Open it from outside`, zapis vodi v predor, stran se odpre z mobilnih podatkov |
| 113 | Meni `mlsk people` po vsakem dejanju izpiše vse osebe, `Who do you want to change?` pa oštevilči vse; pri 50 osebah je to nepregledno | najdeno 1. 1. 2027 (izpis lastnika z 12 osebami); predlog: pri več kot 15 osebah samo števila, oseba se izbere z delom imena; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, na napravi preveri pri U12 |
| 114 | Kdor zamenja skupino, a ostane: ali njegova povezava za zunanje iz mape stare skupine še dela? | rešeno 1. 1. 2027, ni napaka: P15 povezava takoj odgovori `404`; če se oseba v skupino vrne, spet dela. Ob odhodu se izbriše tudi, kadar oseba v skupini ni bila več (VM: Laurina povezava na `Test`). Stranski učinek: mapa, ki jo je oseba iz mape skupine delila s kom zunaj skupine, temu po zamenjavi vrne napako `503` |
| 115 | `mlsk people remove` pove samo za povezave osebe, ki odhaja. Povezava, ki jo je na njeno mapo naredil sodelavec, dela naprej (po dogovoru), a nihče ne izve zanjo; lastnik je zato mislil, da izbris ne deluje | najdeno 1. 1. 2027 (lastnik; `oc_share`: `uid_initiator` je Drago, `uid_owner` Laura). Predlog: `Drago Example has a link for people outside to Laura's folder Projekt X. It works until the files of Laura are given to somebody else.`; potrdil lastnik 1. 1. 2027, v kodi 1. 1. 2027, na napravi preveri pri U12 |
| 116 | **Odstranitev se ustavi** (`Docker network mlsk_lab`), pred tem trdi, da so bile vse mape `replaced after the installation` in da vsebniki melSanKel `belong to no service here`. Zapis o mapi vsebuje številko naprave diska, ta pa se ob ponovnem zagonu zamenja, če ima strežnik več diskov (`sda`, `sdb`, `sdc`, glej U2). Zadelo bi tudi `mlsk extra add` in `mlsk access` (`Directory identity changed`) | najdeno 1. 1. 2027 (izpis lastnika), resna napaka v kodi; izbrisano ni bilo nič. Popravljeno takoj: mapo določata njena številka in čas nastanka, ne naprava (`change_journal.same_folder`, `dev/tests/test_same_folder.py`, P16); velja tudi za obstoječe zapise. Na VM potrjeno z `b397b37`: predogled in odstranitev sta šla do konca. Dodano po potrditvi lastnika: odstranitev se ustavi pred vprašanjem, če svojih map ne prepozna, `selftest` pa to javi kot napako |
| 117 | `snapshot diff`: seznam izjem na koncu (`Not counted ...`) je v dveh dolgih vrsticah in je videti, kot da je vse to ostalo po odstranitvi | najdeno 1. 1. 2027 (lastnik); potrdil lastnik 1. 1. 2027, v kodi, na napravi še ni preizkušeno |
| 118 | Po obnovi program ne pove, da SSH spet sprejme samo geslo, čeprav je bil stari strežnik zaščiten s `mlsk ssh setup` | najdeno 1. 1. 2027 (izpis lastnika); predlog: kopija si zapomni, ali je bil zaščiten, in `STILL TO DO` doda `mlsk ssh setup`; potrdil lastnik 1. 1. 2027, v kodi, na napravi še ni preizkušeno (kopije od zdaj naprej) |
| 119 | `mlsk ssh setup`: med `Without a sign-in it goes back ...` in izidom manjka prazna vrstica | najdeno 1. 1. 2027 (izpis lastnika); potrdil lastnik 1. 1. 2027, v kodi, na napravi še ni preizkušeno |
| 120 | `selftest --all`, Cloudflare: naslov storitve je v vrstici dvakrat | najdeno 1. 1. 2027 (izpis lastnika); predlog: desno samo `opens from outside, only with https://`; potrdil lastnik 1. 1. 2027, v kodi, PASS na VM 1. 1. 2027 |
| 121 | `mlsk help IME` v širokem oknu: razlage se začnejo šele v 50. stolpcu, čeprav so ukazi kratki | najdeno 1. 1. 2027 (izpis lastnika); predlog: stolpec po najdaljšem ukazu, samo pri pomoči za en ukaz; potrdil lastnik 1. 1. 2027, v kodi, PASS na VM 1. 1. 2027 |
| 122 | `mlsk ssh add`: novi skrbnik, ki ključ že ima, dobi vprašanje `Overwrite (y/n)?`; program tega ne omeni in ne pove, kako ključ pokaže (`mlsk ssh setup` oboje ima). Z `y` bi izgubil svoj ključ | najdeno 1. 1. 2027 (lastnik); potrdil lastnik 1. 1. 2027, v kodi, PASS na VM 1. 1. 2027; VM 1. 1. 2027: novo besedilo prikazano |
| 123 | Ob prvi prijavi novega skrbnika pride `A system service failed`, `user@1002.service`. Geslo je treba zamenjati, zato sistem do zamenjave ne zažene osebnega dela seje (`expired password`, `status=224/PAM`), pri naslednji prijavi pa ga. Verjetno je bil to tudi del 108 | najdeno 1. 1. 2027 (sporočilo lastnika), vzrok potrjen v dnevniku na VM. `mlsk watch` take zavrnjene prijave ne šteje več kot okvaro; potrdil lastnik 1. 1. 2027, v kodi, na napravi še ni preizkušeno; P18 v pravem Debianu 13 1. 1. 2027: enota je res `failed`, opozorila ni. VM 1. 1. 2027, `1d8f2b6`: PASS, lastnik: prva prijava z zamenjavo gesla, nato seja dela, na Telegram ni bilo opozorila |
| 124 | `mlsk ssh add IME` po odstranitvi in novi namestitvi: če je zaprt račun od prej še na strežniku (`drago`), ga program ne prepozna, ker je bil seznam zaprtih izbrisan; napiše `can sign in`, račun pa ostane zaprt | najdeno 1. 1. 2027 v kodi (`ssh_access.add_user`), na napravi ni preizkušeno; zdaj zaprt račun prepozna po računu samem (potekel, brez lupine) in ga spet odpre z novim geslom; potrdil lastnik 1. 1. 2027, v kodi, na napravi še ni preizkušeno; P18 v pravem Debianu 13 1. 1. 2027: zaprt račun se po izbrisanem seznamu spet odpre; VM 1. 1. 2027: PASS, zaprt račun `drago` je dobil novo prvo geslo, prijava in zamenjava gesla delata (lastnik) |
| 125 | Zamenjava gesel po `mlsk ssh remove`: `✓ Beszel has a new password` nima časa, druge vrstice ga imajo | najdeno 1. 1. 2027 (izpis lastnika); isto pravilo kot 59, popravek zraven, v kodi 1. 1. 2027. PASS na VM 1. 1. 2027 |
| 126 | `mlsk access`, odpiranje Vaultwarden: `Traceback ... subprocess.run() got multiple values for keyword argument 'check'`. Program po žeton domene seže, kadar se imena storitev spremenijo ali kadar jih ne pozna, po obnovi torej ob prvem zagonu storitve. `base.run` ni sprejel `check=False`, lažni `run` v testu pa ga je | najdeno 1. 1. 2027 (izpis lastnika), resna napaka v kodi: v domeni v uporabi bi se ustavilo tudi dodajanje aplikacije. Zapis `vault` se ni spremenil, ker je na vrsti šele po tem. Popravljeno takoj, test zdaj požene pravi ukaz. Na VM 1. 1. 2027 napake ni več, pokazala pa je 129 |
| 127 | Obnova v domeni v uporabi ne obnovi seznama imen (`_lab/domain-names.json`) in pri nobeni domeni ne preveri zapisov pri ponudniku. Če jih je lastnik po odstranitvi izbrisal, imena po obnovi ne vodijo nikamor | najdeno 1. 1. 2027 v kodi ob 126; obnova zdaj na koncu preveri zapise in manjkajoče naredi, tudi tiste do predora, in pove `The names of your services lead to this server`; enako `mlsk repair proxy`; potrdil lastnik 1. 1. 2027, v kodi, na napravi še ni preizkušeno |
| 128 | Nepričakovana napaka izpiše `Traceback` z 20 vrsticami kode | najdeno 1. 1. 2027 (izpis lastnika); zdaj kratko sporočilo, podrobnosti v `_lab/unexpected.log` in v `bash install.sh report`; potrdil lastnik 1. 1. 2027, v kodi, PASS na VM 1. 1. 2027: pri 132 tri vrstice in ukaz, v poročilu je cel zapis napake |
| 129 | `mlsk repair proxy` in `mlsk access` v domeni v uporabi: `The names of the services could not be changed at Cloudflare, because its token was not found`. Nginx Proxy Manager od avgusta 2026 žetona ne pušča več v datoteki, ima ga samo v svoji bazi | najdeno 1. 1. 2027 (izpis lastnika), potrjeno v izvorni kodi NPM (`2.17.1`, `backend/setup.js`). Nova aplikacija v taki domeni ne bi dobila zapisa. Popravljeno: žeton se prebere iz baze v pomnilnik, P17 to preveri s pravim NPM. PASS na VM 1. 1. 2027, `63ee37e`: `mlsk repair proxy` konča brez opozorila |
| 130 | `mlsk ssh remove` in `mlsk password change`: gesla se zamenjajo prej, kot program vpraša za prijavo v Vaultwarden. Če lastnik takrat prekine, so nova gesla samo na strežniku (program pove `mlsk vault sync`), po zaprtju okna pa na to nihče ne spomni. Odhod osebe (`mlsk people apply`) se prijavi že prej | najdeno 1. 1. 2027 (lastnik); predlog lastnika: najprej prijava, nato zamenjava in shranjevanje; zraven opomnik, dokler gesla niso v Vaultwarden; potrdil lastnik 1. 1. 2027, v kodi, PASS na VM 1. 1. 2027, `c3c35bc` (izpis lastnika): prekinitev in preklic, zamenjava brez prijave z opomnikom v `mlsk status`, `mlsk vault sync`, prijava pred zamenjavo. Obvestilo po dobri uri je prišlo, PASS na VM 2. 1. 2027 (sporočilo lastnika) |
| 131 | UrBackup: po novi namestitvi z istim naslovom program na računalniku, ki je bil dodan na prejšnjem strežniku, pokaže samo `Authentication failure: Unknown client (OfficePC)`, `mlsk computer` pa `There are no computers yet.` Uporabnik ne ve, da mora računalnik dodati | najdeno 1. 1. 2027 (slike lastnika), obnova ni kriva: računalnik na ta strežnik ni bil dodan (`mlsk history`), zadnja kopija je s prejšnjega. Povezava po obnovi je potrjena 31. 12. 2026. Prvi predlog, da `mlsk computer` tak računalnik pokaže sam, odpade: UrBackup neuspele prijave zapiše samo v podroben dnevnik (`INFO`), ki je privzeto izklopljen (VM in preizkus na GitHubu 1. 1. 2027: v dnevniku so samo `WARNING` in `ERROR`). Zato stalno pojasnilo na koncu `mlsk computer`; besedilo potrdil lastnik 1. 1. 2027, v kodi, PASS na VM 1. 1. 2027 (`aada956`, po ponovnem zagonu vseh 14 storitev teče) |
| 132 | `mlsk computer add OfficePC`: `This is a mistake in melSanKel`, `TypeError in cli/computer.py, line 57`. Računalnik, odstranjen na strani UrBackup (enako po `mlsk computer remove` z izbrisom kopij), do nočnega čiščenja samo čaka na izbris; program ga na seznamu ne vidi, UrBackup pa imena ne doda še enkrat | najdeno 1. 1. 2027 (poročilo lastnika), potrjeno v izvorni kodi UrBackupa (`delete_pending`, čiščenje privzeto med 3. in 4. uro; `stop_remove_client` izbris prekliče). Besedilo potrdil lastnik 1. 1. 2027, v kodi, na napravi še ni preizkušeno; P14 s pravim UrBackupom 1. 1. 2027: odstranjen računalnik se isti dan doda nazaj. Zjutraj 2. 1. preveri, ali je `OfficePC` po nočnem čiščenju izginil; kopija strežnika ob 3.00 UrBackup ustavi prav na začetku okna za čiščenje |
| 133 | Program za računalnik, nameščen čez starega, se ne poveže z novim strežnikom. Odjemalec nove nastavitve prevzame samo, kadar svojih še nima (`settings.cfg`), odstranitev v Windows pa izbriše celo mapo. Velja tudi za nov ključ na istem strežniku | najdeno 1. 1. 2027 (lastnik: dvakrat čez starega ni delalo, po odstranitvi starega dela), potrjeno v izvorni kodi UrBackupa. Po čisti namestitvi je prva polna kopija `OfficePC1` uspela (3 min 20 s, 2,2 GB po omrežju), nato štiri delne in še ena polna. Besedilo potrdil lastnik 1. 1. 2027, v kodi, na napravi še ni preizkušeno |
| 134 | `mlsk computer add` z imenom, ki je že na seznamu, brez vprašanja izda nov ključ. Računalnik, ki dela, se zato ne more več povezati | najdeno 1. 1. 2027 v kodi ob 132. Besedilo potrdil lastnik 1. 1. 2027, v kodi, PASS na Ubuntu VM 2. 1. 2027 (`55b8229`) |
| 135 | `bash install.sh report`: `mlsk watch: (not available in this version)`, čeprav ukaz obstaja | najdeno 1. 1. 2027 (poročilo lastnika), star nadomestek v `src/report.py`. Besedilo potrdil lastnik 1. 1. 2027, v kodi, na napravi še ni preizkušeno |
| 136 | UrBackup: druga ročno sprožena kopija v isti minuti javi `Cannot create directory /backups/OfficePC1/270101-2218 ... File exists` in `Backup failed` | najdeno 1. 1. 2027 (dnevnik lastnika). Ni napaka melSanKel: UrBackup mapo kopije poimenuje po datumu, uri in minuti. Prejšnja kopija ostane, naslednja čez minuto uspe. Brez popravka |
| 137 | **UrBackup starih kopij in odstranjenih računalnikov skoraj nikoli ne počisti.** Na čiščenje pogleda eno uro po zagonu in nato vsako uro, čisti pa samo med 3.00 in 4.00 (`cleanup_window` `1-7/3-4`). Kopija strežnika ga ob 3.00 ustavi in nekaj minut pozneje zažene, zato pogleda šele po 4.00, in to vsak dan. Izjema je noč, ko se med 3. in 4. uro konča kopija računalnika. Disk za kopije se sčasoma napolni | najdeno 1. 1. 2027 v izvorni kodi UrBackupa (`server_cleanup.cpp`, `isInTimeSpan`) ob vprašanju o 132; na Raspberry Pi potrjeno 1. 1. 2027: UrBackup teče tri noči, mape `/backups/urbackup`, ki nastane ob prvem čiščenju, pa ni. Predlog: melSanKel ob pripravi nastavi okno `1-7/3-7`; zamik kopije strežnika na 2.00 pomaga samo, če ura ostane privzeta; v dogovoru. Preizkus čez noč: lastnik je 1. 1. 2027 ob 23.47 na strani UrBackup nastavil `1-7/3-7`; 2. 1. zjutraj preveri, ali je `OfficePC` izginil iz Settings. Če je, gre nastavitev v `after_start` (`src/services/urbackup.py`). PASS na VM 2. 1. 2027 z oknom `1-7/3-7`, nastavljenim ročno: ob 4.04 je UrBackup prvič čistil, odstranjeni računalnik je izginil, `/backups/urbackup` obstaja, drugi računalnik ima svežo kopijo. V kodi za nove namestitve; obstoječi strežnik dobi okno ročno (**Settings**, `Cleanup time window`) |
| 138 | **Zagon po izpadu elektrike, ko omrežja še ni** (Raspberry Pi, 31. 12. 2026): elektrika se je vrnila, strežnik je bil pripravljen prej kot usmerjevalnik. Po sporočilih v ntfy: ob 14.30 se Pi-hole, Nginx Proxy Manager in Scanner niso zagnali (`driver failed programming external connectivity`), to so storitve, ki se vežejo na naslov strežnika. UrBackup, ki se veže na isti naslov in je v vrsti takoj za Scannerjem, se je zagnal, ob 14.32 pa je naslov že odgovarjal. Omrežje je torej zamudilo za nekaj minut ali manj, storitve pa so stale do ročnega zagona ob 20.35, ker `melsankel-boot` poskusi samo enkrat, redni pregled pa nedelujočih storitev ne zažene. Ob tem še: sporočilo odreže napako Dockerja ravno pred vzrokom; zagon ne pusti sledi v `_lab/operations.log`; za en vzrok je prišlo 14 sporočil (eno od melSanKel, 13 od Uptime Kuma) | najdeno 1. 1. 2027 (lastnik), vzrok podprt s sporočili 2. 1. 2027, točno besedilo napake ni znano. Ure v sporočilih so lahko netočne, ker Raspberry Pi brez interneta nima točnega časa; vrstni red drži. Dogovorjeno 2. 1. 2027: počakati na naslov, neuspele storitve znova zagnati ob rednem pregledu (ustavljenih ne), cela napaka v dnevnik, v sporočilo samo razlog. Lastnik: naprave ponudnika (modem, usmerjevalnik in WiFi v enem) se zaganjajo okoli 2 minuti, včasih več. Dopolnitve, potrjene 2. 1. 2027: čakati do 10 minut namesto 3 (redni pregled se po zagonu prvič izvede šele po 10 minutah), eno sporočilo na koncu namesto dveh, Uptime Kuma med čakanjem ustavljena in zagnana zadnja (sicer po približno 2 minutah javi izpad vsake storitve), sporočilo za Telegram ponoviti, tudi če je ntfy že uspel (`send_notice` zdaj neha po prvem uspešnem kanalu). Preizkus pred popravkom in po njem na Raspberry Pi (ponovni zagon z izvlečenim mrežnim kablom, po 4 minutah priklop), ne na Debian VM: tam je stalni naslov v ifupdown, ki ga vmesnik dobi tudi brez povezave, zato se napaka verjetno ne pokaže. Na Ubuntu VM (netplan, networkd) ponoviti s popravljeno kodo. **Na Raspberry Pi dokazano 2. 1. 2027** (stara koda, zagon brez kabla, kabel po 5 minutah): Pi-hole, Nginx Proxy Manager, Scanner in UrBackup se niso zagnali in so 15 minut pozneje še vedno stali, Uptime Kuma je poslala 13 sporočil `Down` (`EHOSTUNREACH`), po ponovnem zagonu s kablom še 13 `Up`. V kodi 2. 1. 2027 (`src/boot.py`, redni pregled, enota čaka do 30 minut, zamujena kopija počaka na zagon storitev); P19 s pravim Dockerjem je uspel na AMD64 in ARM64 (`3dcb680`): Docker sam storitev ne zažene, razlog je `cannot assign requested address`, čakanje, poznejši zagon in zasedena vrata delajo. Na Raspberry Pi PASS 2. 1. 2027 (`99f54d8`): zagon brez kabla, kabel po 7 minutah, strežnik je na naslov čakal 415 sekund in nato sam zagnal vseh 14 storitev. Na ntfy in Telegram je prišlo eno sporočilo (`It waited 7 minutes for the router. All 14 services run again.`), nobenega `Down` ali `Up` |
| 139 | `mlsk ssh setup` in `mlsk ssh add`: ime datoteke s ključem naj se da izbrati že na začetku (več oseb na istem računalniku, skupna mapa za ključe, več strežnikov); zdaj se drugo ime pokaže šele, ko program ključ zavrne (105) | predlog lastnika 2. 1. 2027, potrdil besedilo 2. 1. 2027: vprašanje po imenu, Enter pusti običajno ime; vsi naslednji ukazi (izdelava, prikaz, prijava) so že z izbranim imenom. V kodi 2. 1. 2027; vprašanje in ukazi z izbranim imenom PASS na VM 2. 1. 2027 (izpis lastnika), ukaz za prijavo z `-i` na napravi še ni viden. V README samo bližnjica v `~/.ssh/config`; skupne mape za ključe ne omenjava (odločitev lastnika) |
| 140 | `mlsk password change`, Ctrl+C pri prijavi v Vaultwarden: opozorilo se izpiše v isti vrstici kot `^C` (`^C  ! You are not signed in ...`); vse drugo je prav, geslo se do izbire ne spremeni | najdeno 2. 1. 2027 (izpis lastnika); samo videz: po Ctrl+C nova vrstica, v kodi, PASS na VM 2. 1. 2027. Pri istem preizkusu (130): obvestilo je prišlo ob 1.36, dobro uro po zamenjavi; po `mlsk vault sync` je ob 9.04 prišlo še `The new passwords are in Vaultwarden` (z zamikom do 5 minut, ker to ugotovi redni pregled), prijava v Pi-hole z novim geslom dela |

Izpis 30. 12. 2026: popravki 2, 3 in 4 (diska na seznamu, `Ctrl+C`, GiB) in popravka 1 in 2 iz datoteke Raspberry Pi (več številk, shranjeni dodatki) delajo. Korak začetnih vprašanj je končan, namestitev se začne na `fb8081b`.

Izpis 30. 12. 2026: korak 6 je zagnal vse storitve, korak 7 je končan (račun v Vaultwarden, registracija zaprta, gesla shranjena, Telegram in ntfy s poskusnim sporočilom). Vse storitve se v domačem omrežju odprejo prek domene, tudi s povezavami na Homepage (lastnik).

### Predlog besedila za korak 8 (najdeno 12, 16 in 17)

Lastnik 30. 12. 2026: vse to mora pisati v terminalu, besedilno, brez slik. Končno besedilo še potrdi. Preglednica našteje samo izbrane storitve, z naslovom in seznamom, kot je predlagal lastnik. Pri ntfy pred kodo preveri, ali prijave v dveh korakih res nima.

```
OPEN TO EVERYONE
────────────────

  Everyone on the internet can open the login pages of these services.
  We strongly recommend two-factor authentication. Turn it on here:

    Vaultwarden  Settings, Security, Two-step login
    Paperless    your name, My Profile
    Nextcloud    your picture, Personal settings, Security
    ntfy         not available

  Now melSanKel connects this server to Cloudflare, so no router ports are opened.
  The first token can only change your domain, so this needs a second token.
  melSanKel uses it once and does not save it.

  1. Choose Create token, then Start from scratch, then Start with an Account policy
  2. Enter a name for the token, for example your domain name and "tunnel"
  3. Choose your account. Search for "tunnel" and select Edit at Cloudflare Tunnel.
     Close it with the X above the field.
  4. Choose Add new policy, then Zone policy. In the field "Select..." choose your domain.
     Search for "DNS" and select Edit at DNS. Close it with the X.
  5. At Token expiration choose 7 days. Leave everything else as it is.
  6. Choose Continue to summary, then Create Token
  7. Copy the token now, it is shown only once. Keep it until step 8 is finished.
```

Ko je predor povezan:

```
  Cloudflare may advise you to turn on Bot Fight Mode.
  Leave it off: it can block the apps on your phone and computer.
```

Izpis 30. 12. 2026: koraka 9 in 10 sta končana, `INSTALLATION COMPLETE`, 14 storitev teče, prva kopija je preverjena v mapi na tretjem disku in na Sambi. Najdeno 18 (disk last `root`).

### Predlog menija `mlsk access` (najdeno 26)

```
ACCESS FROM OUTSIDE
───────────────────

  Cloudflare     on
  Open services  Vaultwarden, ntfy, Paperless, Nextcloud

  [1] Choose which services are open
      Open one more or close one. You need a new Cloudflare token for this.
  [2] Turn off access through Cloudflare
      No service is open on the internet any more. In your network everything works as before.
  [3] Add Tailscale
      Private, for all services. Every device needs the Tailscale app.
  [4] Change nothing
```

### Predlog izbire storitev v `mlsk access` (najdeno 28)

Ob namestitvi ostane vprašanje, kot je, ker takrat še nič ni odprto.

```
  [1] Vaultwarden  open
  [2] ntfy         open
  [3] Paperless    open
  [4] Nextcloud    closed
  [5] Change nothing

  Which ones do you want to change? An open one is closed, a closed one is opened.
  You can enter more numbers, for example 1 2.

  Choice: 3 4

  Close      Paperless
  Open       Nextcloud
  Stay open  Vaultwarden, ntfy

  [1] Yes, continue
  [2] Choose again
```

### Predlog za `mlsk people` (najdeno 32 in 33)

```
PEOPLE
──────

  Name   Role   Email            Groups
  Ana    owner  ana@example.com
  Matej  user   mat@example.com  Sales

  ! Accounts are not made yet. When the list is ready, run: mlsk people apply

  [1] Add a person
```

Opozorilo je tam samo, dokler se seznam in računi razlikujejo. Pred imenom nove skupine:

```
  A group is a team, for example Sales. Its people share a folder in Nextcloud,
  documents in Paperless and passwords in Vaultwarden.
```

### Predlog za `mlsk people confirm` (najdeno 37)

```
  These people accepted the invitation:

  [1] Ana
  [2] Matej
  [3] All of them
  [4] Not now

  Who gets the shared passwords? You can enter more numbers, for example 1 2.

  Choice: 3

  ✓ Ana, Matej: the shared passwords are open to them

  Not accepted yet: Gregor, Nana. An invitation is valid for five days.

  [1] Send all of them again
  [2] Not now
```

### Predlog za pošto (najdeno 36 in 38)

```
  Who gets the test message?

  [1] Ana, ana@example.com
  [2] Matej, matej@example.com
  [3] Everybody

  Choice: 3

  ✓ Ana    sent
  ✗ Matej  the mail provider sends only to confirmed addresses, and this one is not confirmed yet
```

Obvestilo:

```
Mail could not be sent
Your mail provider sends only to confirmed addresses, and one of the people has not confirmed theirs yet.
The message is still in Mailpit.
See who it is: sudo mlsk mail test, then Everybody
```
