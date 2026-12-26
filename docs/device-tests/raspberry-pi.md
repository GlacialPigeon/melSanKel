# Test na napravi: Raspberry Pi 4

| Polje | Vrednost |
|---|---|
| Datum | 24. 12. 2026 |
| Sistem | Raspberry Pi OS Lite 64-bit (Debian 13 trixie), jedro 6.18, arm64 |
| Naprava | Raspberry Pi 4 (8 GB), zagon z USB SSD (NVMe v ohišju FANTEC) |
| Omrežje | NetworkManager; prva namestitev samo prek WiFi (`wlan0`), druga prek kabla (`eth0`) |
| Veja | `feature/versions-release`, od `db32dd2` |
| Izbire | ntfy and Telegram, Latest versions, kopije lokalno in na Sambo; naslov prvič rezerviran v usmerjevalniku, prek kabla statični naslov melSanKel |
| Testiral | lastnik; ukaze in popravke pripravil Claude |
| **Rezultat** | PASS, zaključeno 24. 12. 2026; najdene napake so popravljene, nepreizkušeno je v razdelku 4 |

Stolpec Dokaz: »izpis« pomeni, da je bil izpis z naprave pregledan; »lastnik« pomeni, da je lastnik sporočil uspeh brez izpisa.

## 1. Rezultati

### Priprava in prva namestitev (WiFi)

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 1.1 | Čist sistem: naslov samo na `wlan0`, ena privzeta pot, korenski sistem `ext4` in `rw`, vrata 53, 80 in 443 prosta | PASS | izpis |
| 1.2 | `bash install.sh snapshot` pred prvim `bash install.sh` (639 paketov, 4455 datotek, 2 odprti vrati), `~/.config/melsankel` še ne obstaja | PASS | izpis |
| 1.3 | WiFi: SERVER ADDRESS brez izbire `[2]`, z navodilom za rezervacijo; korak 5 izpiše MAC naslov za `wlan0` in omrežja ne spremeni | PASS | izpis |
| 1.4 | Namestitev do konca, 10 od 10 korakov, brez popravkov vmes (`db32dd2`) | PASS | izpis |
| 1.5 | Prva kopija `VERIFIED` lokalno in na Sambi prek WiFi (18 MiB, jedro stalo 179 s, skupaj 3 min 29 s) | PASS | izpis |
| 1.6 | `mlsk version`, `mlsk doctor` | PASS, odprto opozorilo o temperaturi (glej 3) | izpis |
| 1.7 | `sudo mlsk selftest --notify` | 42 PASS, 1 FAIL zaradi istega opozorila; vsa testna sporočila poslana na oba kanala | izpis |
| 1.8 | `sudo mlsk watch`: brez opozorila o spanju, brez prenizke napetosti in omejevanja hitrosti, SMART prek USB preskočen | PASS | izpis |
| 1.9 | `git pull` in `refresh-cli` na `cd338da` | PASS | izpis |

### Obnovitveni ključ, bot, ponovni zagon in izpad (WiFi)

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 2.1 | `sudo mlsk backup rotate-key`: nova kopija `VERIFIED` na obeh ciljih, stare izbrisane (jedro stalo 180 s) | PASS | izpis |
| 2.2 | `bot enable`, `actions enable`, `danger enable`, `bot status` brez `sudo` | PASS | izpis |
| 2.3 | Ponovni zagon: obvestilo pred zagonom in po njem, vseh 10 storitev teče | PASS | izpis obvestil |
| 2.4 | Izpad napajanja: vzrok pravilno prepoznan, vseh 10 storitev teče | PASS | izpis obvestil |
| 2.5 | Po zagonu in po izpadu: `/etc/hosts` nespremenjen (cloud-init), isti naslov na `wlan0`, disk `rw`, bot teče | PASS | izpis |
| 2.6 | `sudo mlsk selftest` po zagonu in po izpadu | 35 PASS, 1 FAIL zaradi odprtega opozorila o temperaturi (glej 3) | izpis |

### Uporabniške aplikacije (WiFi)

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 3.1 | Wizard s sliko (`traefik/whoami:v1.10.3`) in namestitev | PASS | izpis |
| 3.2 | `app remove`, nato ponovni `app deploy` | PASS | izpis |
| 3.3 | `/check_updates` najde `v1.10.3` na `v1.12.0` | PASS | izpis bota |
| 3.4 | `/update` prek bota | FAIL ob 16:29 in 16:30 (zavrnjen kot zaseden, glej 2), PASS na `bd0d11e` po ponovnem zagonu bota, `v1.10.3` na `v1.12.0` | izpis |
| 3.5 | `selftest` z uporabniško aplikacijo (kontejner, DNS, HTTPS) | PASS | izpis |
| 3.6 | Kopija z uporabniško aplikacijo na obeh ciljih `VERIFIED` (jedro stalo 177 s, `whoami` 2 s, skupaj 3 min 22 s) | PASS | izpis |
| 3.7 | Kopija v mapo `IME_ID` lokalno in na Sambi, z oznako v mapi aplikacije, `VERIFIED` na obeh | PASS na `ec8b362` | izpis |
| 3.8 | `backup verify`, `backup test`, `backup test --source samba` | PASS | izpis |
| 3.9 | `/backup_now` prek bota | PASS | izpis dnevnika |

### Obnova na čistem sistemu prek kabla (`bash install.sh restore`, `32fb1af`)

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 4.1 | Kopija izbrana na Sambi, share podan z imenom računalnika Windows, prenos in odklepanje | PASS | izpis |
| 4.2 | Kopija z `wlan0` na napravi z `eth0`, isti naslov, brez vpisa domene, žetona in računov | PASS | izpis |
| 4.3 | Statični naslov prek NetworkManager | PASS | izpis |
| 4.4 | Slike v različicah kopije, tudi `whoami` `v1.12.0`; vse storitve in aplikacija tečejo | PASS | izpis |
| 4.5 | Oznaka v mapi aplikacije, certifikat, bot z dejanji, urniki | PASS | izpis |
| 4.6 | `selftest` | 36 PASS, 1 opozorilo, 2 FAIL samo zato, ker nova naprava še nima svoje kopije | izpis |
| 4.7 | Prva kopija po obnovi | lokalno PASS, Samba FAIL (mapa kopij na share je bila ročno izbrisana, glej 2) | izpis |
| 4.8 | Naslednja kopija na `3782a14`: mapa na share ustvarjena znova, prejšnja kopija poslana naknadno, nova `VERIFIED` na obeh ciljih (jedro stalo 178 s, `whoami` 2 s, skupaj 3 min 26 s), `backup verify` | PASS | izpis |
| 4.9 | `selftest` po kopiji | 38 PASS, 1 opozorilo (`backup-copy`, `heat`), 0 FAIL | izpis |
| 4.10 | Uptime Kuma: po obnovi v redu, med kopijo vzdrževanje, po kopiji spet `Up` brez napak | PASS | lastnik |
| 4.11 | Vaultwarden, ntfy, Telegram in ukazi bota po obnovi | PASS | lastnik |

### Odstranitev po obnovi

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 5.1 | `watch` pred odstranitvijo: kopiji preverjeni, odprta samo toplotna omejitev | PASS | izpis |
| 5.2 | `uninstall --dry-run`: 10 storitev, `whoami` kot lastnikova aplikacija, 10 paketov, obe lokaciji kopij ostaneta, brez zamenjanih map | PASS na `2f5a8a2` | izpis |
| 5.3 | `uninstall` prek SSH na lokalni naslov, Tailscale na računalniku vklopljen: ustavi se pred prvo spremembo, ker gre pot `/32` prek Tailscale | PASS, besedilo dopolnjeno z razlago | izpis |
| 5.4 | `uninstall` prek neposredne seje, mapa `whoami` obdržana: status `COMPLETE`, seznam ročnih opravil pravilen | PASS na `e56968c` | izpis |
| 5.5 | Po ponovnem zagonu: naslov prek DHCP (`dynamic`, metoda `auto`), v NetworkManager ni profila melSanKel; usmerjevalnik je dodelil isti naslov | PASS | izpis |
| 5.6 | `reset`, čeprav je `/opt/stacks/whoami` ostala; lokalne kopije ostanejo, `~/.config/melsankel` izbrisana | PASS | izpis |
| 5.7 | `snapshot diff` | PASS, brez ostankov melSanKel; edina razlika `/var/lib/apt/daily_lock` je sistemska in je zdaj izjema | izpis |

### Druga namestitev prek kabla (isti sistem po `reset`, `e0ec0c5`)

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 6.1 | Korak 5: statični naslov prek NetworkManager na `eth0`, seja SSH ostane | PASS | izpis |
| 6.2 | Split DNS: `tailscale dns status` pred vnosom in po njem | PASS | izpis |
| 6.3 | Korak 8: potrditev brez računa, opozorilo in ponovno vprašanje | PASS | izpis |
| 6.4 | Korak 9: Ctrl+C na zaslonu s ključem, nato `continue`: vrne se h ključu, že izbrani cilji se ne vprašajo znova | PASS, sporočilo o premoru je bilo izpisano dvakrat (glej 2) | izpis, lastnik |
| 6.5 | Korak 9: obnovitveni ključ na ločenem zaslonu, po potrditvi izgine, v kopiranem izpisu ga ni | PASS | izpis, lastnik |
| 6.6 | Share podan z imenom računalnika Windows: naslov najden, v nastavitvah ostane ime | PASS | izpis |
| 6.7 | Tedenski urnik, prva kopija `VERIFIED` lokalno in na Sambi v novo mapo; stara lokalna mapa ostane (17 MiB, jedro stalo 178 s, skupaj 3 min 20 s) | PASS | izpis |
| 6.8 | Namestitev do konca, 10 od 10 korakov; naslov brez `dynamic` | PASS | izpis |
| 6.9 | `selftest` na `948bf5c` | 34 PASS, 1 opozorilo (temperatura), 0 FAIL | izpis |
| 6.10 | `app adopt whoami` in `app deploy whoami`: obdržana mapa spet teče, oznaka v njej | PASS | izpis |
| 6.11 | Wizard z mapo Compose in imenovanim volumnom (`nginx:1.27`), dostop prek HTTPS | PASS | izpis, lastnik |
| 6.12 | Kopija z volumnom in odstranjeno aplikacijo | FAIL na `d4147a8`, PASS na `32acf31` (glej 2) | izpis |
| 6.13 | `backup restore` na isti napravi: vsebina volumna spet iz časa kopije, `voltest` teče, odstranjena `whoami` ostane `prepared` in se nato zažene | PASS na `32acf31` | izpis |
| 6.14 | `selftest` po obnovi z dvema aplikacijama | 40 PASS, 1 opozorilo (`heat`), 0 FAIL | izpis |
| 6.15 | `app remove voltest --delete-data`: mapa in volumen izbrisana, monitor brez opozorila | PASS | izpis |
| 6.16 | `vault connect` z napačnim in nato pravilnim geslom: ponovno vprašanje, 0 novih, 8 obstoječih vnosov | PASS na `6e8fa6c` | izpis |
| 6.17 | `bot enable`, `actions enable`, dejanja prek bota | PASS | izpis, lastnik |
| 6.18 | `RESTORE.txt` na share: arhiv, aplikacije, sistem, naslov in koraki pravilni, brez obnovitvenega ključa | PASS | vsebina datoteke |

## 2. Najdene napake

| Napaka | Popravek | Na napravi |
|---|---|---|
| Korak 8 je zaprl registracijo v Vaultwarden, tudi če lastnik računa še ni ustvaril; prijava je nato spodletela brez navodila (najdeno z vprašanjem lastnika in branjem kode) | Pred zaprtjem se preveri, ali račun obstaja. Brez računa se vprašanje ponovi, registracija ostane odprta. Neuspela prijava pove, kako registracijo znova odpreti | PASS na `e0ec0c5` (lastnik) |
| Več strežnikov na istem cilju Samba piše v isto mapo, zato `rotate-key` in omejitev števila kopij brišeta tudi tuje kopije (najdeno z branjem kode) | `fb67964`: vsak strežnik ima svojo mapo `melSanKel_backups/IME_ID` | PASS |
| Obnovitveni ključ ostane v zgodovini terminala in se kopira skupaj z izpisom | `8a3855b`: ključ se pokaže na ločenem zaslonu, ki se po potrditvi zapre | PASS na `e0ec0c5` |
| Majhna kopija se izpiše kot `0.00 GiB`, `1 check need a look` | `89971a9`: MiB pod 1 GiB, pravilna slovnica | velikost PASS |
| Če Telegram prekine povezavo takoj po potrditvi, se dejanje ne zažene, bot pa ostane zaseden do ponovnega zagona in zavrača vsa nadaljnja dejanja (dnevnik ob 16:29:17) | Dejanje se zažene tudi brez sporočila, zasedenost se vedno sprosti, rezultat se pošlje znova; zavrnitev pove, na kaj bot čaka | samo test |
| Bot zavrne dejanje (`A backup or another operation is running`), ko teče petminutni pregled naprave; enako bi bil zavrnjen vsak ukaz in tudi samodejna kopija (najdeno z branjem kode) | Ukazi pregled počakajo (do 60 s), bot ga ne šteje več kot zasedenost | samo test |
| `refresh-cli` ne zažene bota znova, zato ta teče s staro kodo | Bot se po osvežitvi zažene znova, če je vklopljen | PASS |
| `selftest` pokaže navadno opozorilo kot `FAIL` | `WARNING`, `FAIL` samo za kritično stanje (odločitev lastnika) | PASS na `3782a14` |
| `Run a backup now` na koncu `mlsk backup configure` je samo izpisal ukaz | Izbira kopijo zažene | PASS na `7035720` |
| Po obnovi na novo nameščenem sistemu bi bila vsaka kopija zavrnjena, ker obnovljene nastavitve poznajo identiteto starega diska (najdeno z branjem kode pred obnovo) | Obnova disk nove naprave sprejme in ustvari lokalno mapo; če manjka poseben disk za kopije, opozori | PASS na `3782a14` |
| Lokalne kopije stare in nove namestitve so v isti mapi, zato bi nova brisala stare | Tudi lokalno ima vsaka namestitev svojo mapo `IME_ID`, isto ime kot na Sambi | PASS na `ec8b362` |
| `mlsk watch` pri `0x80000` (samo toplota) svetuje preverjanje napajalnika (našel lastnik) | Dve vrstici, `Power supply` in `Heat limit`, vsaka s svojim nasvetom in obvestilom | PASS na `bd0d11e` |
| Kopija aplikacije z volumnom Docker ali mapo zunaj aplikacije je `VERIFIED`, obnova pa zaradi nje zavrne celoten arhiv (najdeno z branjem kode) | Obnovijo se tudi volumni in zunanje mape | volumen PASS na `32acf31`, zunanja mapa samo test |
| Na novi napravi se slike uporabniških aplikacij ne prenesejo, zato bi se razveljavila celotna obnova (najdeno z branjem kode) | Slike se prenesejo v različicah kopije, ena aplikacija obnove ne ustavi | PASS na `32fb1af` |
| Po obnovi na novi napravi bi bot ostal izklopljen (najdeno z branjem kode) | Zažene se, če je bil v kopiji vklopljen | PASS na `32fb1af` |
| Za obnovo je bila potrebna polna namestitev (opazil lastnik) | `bash install.sh restore`, `RESTORE.txt` ob vsaki kopiji, share po imenu računalnika | PASS na `32fb1af`, `RESTORE.txt` PASS |
| Neuspela kopija ne pove razloga, samo `FAILED` | Razlog je v izpisu, obvestilu in `mlsk watch` | razlog v `backup verify` PASS, ostalo samo test |
| Takoj po obnovi obvestilo `A backup copy is not whole`, čeprav kopije še ni | Brez prve kopije se branje kopij preskoči; obnova na koncu ponudi prvo kopijo | samo test |
| `mlsk watch` brez dostopa do Dockerja (ista seja SSH po namestitvi) javi `ERROR` za ntfy | Vrstica se preskoči z navodilom za novo prijavo | samo test |
| Če nekdo na share izbriše mapo kopij, vsaka naslednja kopija na Sambo spodleti | `ec269bf`: mapa se ob kopiji ustvari znova | PASS na `3782a14` |
| Če lastnik ob odstranitvi obdrži mape svojih aplikacij (priporočena izbira), je status `INCOMPLETE_MANUAL_REVIEW` in `reset` odpove (najdeno z branjem kode) | Obdržane aplikacije niso ostanek, odstranitev je `COMPLETE`, `reset` steče | PASS na `e56968c` |
| Korak 5 potrditvi, da je Split DNS nastavljen, samo verjame (opazil lastnik) | Po potrditvi se prebere iz Tailscale; če manjka, ponovno preverjanje ali nadaljevanje brez njega | samo test |
| Napačno geslo Vaultwarden v koraku 8 takoj ustavi namestitev (vprašanje lastnika) | Vpraša znova, do trikrat; vpisana e-pošta je ponujena kot privzeta | PASS na `6e8fa6c` (`vault connect`) |
| Ctrl+C pri vprašanju med namestitvijo izpiše dve sporočili o premoru; `1 minutes ago`; `daily backup` tudi pri tedenskem urniku | Eno sporočilo, pravilna besedila | samo test |
| `mlsk app list` izpiše surov JSON | Tabela s stanjem in naslovom, JSON z `--json` (odločitev lastnika) | PASS na `c57a8c3` |
| Predogled kopije trdi, da se odstranjena aplikacija ustavi in vrne po 0 s | `does not run, only copied` | samo test |
| Ena aplikacija z imenovanim volumnom Docker ustavi vsako kopijo: `Volume inventory requires Docker` (ocena prostora Dockerja ne vpraša) | Tudi ocena prebere volumne prek Dockerja | PASS na `32acf31` |
| Odstranjena aplikacija z obdržanimi podatki ali lokalno zgrajena slika ustavi vsako kopijo (najdeno pri zgornjem popravku, s pravim Dockerjem v peskovniku) | Kopira se brez oznake slike, obnova uporabi ime iz Compose | odstranjena aplikacija PASS na `32acf31`, zgrajena slika samo test |

## 3. Ugotovitve

- **cgroup za pomnilnik** je na čistem sistemu izklopljen (`cgroup.controllers` nima `memory`), zato omejitve pomnilnika ne veljajo. Nastavitev zagona ni bila spremenjena.
- **netplan**: v `/etc/netplan` sta samo datoteki `90-NM-*`, ki ju je ustvaril NetworkManager.
- **Temperatura** takoj po namestitvi 74 °C. Opozorilo se sproži pri 75 °C in ugasne šele pod 70 °C, zato je `WARNING` pri 74 °C pravilen. Pozneje v mirovanju 72 °C, torej še vedno nad mejo za ugasnitev. Naprava je v originalnem ohišju brez hladilnika in ventilatorja, obremenitev je nizka (load 0,2). `get_throttled` je pokazal `0x80000`: od zagona je bila dosežena mehka temperaturna meja.
- **WiFi**: varčevanje z energijo je vklopljeno (`Power save: on`). Nastavitev ni bila spremenjena.
- **cloud-init** upravlja `/etc/hosts`: namestitev je dopolnila predlogo. Preveriti po ponovnem zagonu.
- **Telegram** je med povezovanjem enkrat prekinil zvezo, melSanKel je poskusil znova in uspel.
- **Prvi samodejni pregled po zagonu** teče šele po 10 minutah. `selftest` do takrat kaže stanje izpred zagona.
- **`install.sh` je manjkal v klonu**: lastnik ga je verjetno izbrisal po pomoti, zato `refresh-cli` ni stekel. Datoteka je obnovljena z `git restore`.
- **Samodejni pregled** teče vsakih pet minut in se med kopijo pravilno preskoči (dnevnik).
- **Povezava s Telegramom** prek WiFi se je med 16:04 in 17:02 večkrat prekinila (`Connection reset by peer`), vsakič za največ 25 s, večinoma zunaj kopij. Primerjati s kablom.

## 4. Ni preizkušeno

- vrstice `samo test` v razdelku 2: preveri na naslednji napravi, kjer je smiselno
- način Verified versions in posodobitev storitve jedra prek WUD (8.6 v planu, po pinih)
- aplikacija s sliko, zgrajeno na strežniku, in z mapo zunaj svoje mape v kopiji in obnovi
- obnova na povsem novi napravi (drug kos strojne opreme); preizkušena je bila na čistem sistemu iste naprave
- obnova na drugo arhitekturo
- `uninstall --over-tailscale`
- `tls: staging` pri `mlsk app apply`, `mlsk self-update` na novejšo izdajo
- vpliv vklopljenega cgroup za pomnilnik

## 5. Čista namestitev 26. 12. 2026

Svež Raspberry Pi OS Lite na isti napravi, prek kabla, `ntfy and Telegram`, `Latest versions`, `[2] Set it on this server`, kopije lokalno in na Sambo. Namen: vse nove nastavitve osrednjih storitev, ki nastanejo samo pri novi namestitvi, in štetje pomnilnika brez možnosti, ki so v `cmdline.txt` ostale od ročnega preizkusa.

| # | Preizkus | Pričakovano | Rezultat |
|---|---|---|---|
| 7.1 | Pred posnetkom: `cgroup.controllers`, `cmdline.txt`, naslov, DNS | `memory` manjka ali je vklopljen že v sistemu; DNS ni ta strežnik | PASS, `memory` je manjkal, DNS je usmerjevalnik |
| 7.2 | `bash install.sh snapshot` pred prvim `bash install.sh` | posnetek shranjen | PASS |
| 7.3 | Korak 2: štetje pomnilnika | možnosti dodane, ponovni zagon, nato `memory` v `cgroup.controllers` | PASS |
| 7.4 | Korak 5: naslov | samo datoteka, brez navodila za usmerjevalnik, ker je naslov zunaj območja DHCP | PASS |
| 7.4e | Koraki 3 do 7 | vsak korak se konča sam ali pove, kaj manjka | PASS: pot in ključ v Tailscale, Split DNS (drugi poskus), zavrnjen žeton DuckDNS, certifikat v 2 min 15 s; `ntfy` je bil v koraku 7 izpisan dvakrat, popravljeno |
| 7.4a | Čarovnik: zaseden naslov, naslov usmerjevalnika, naslov iz drugega omrežja | vsak je zavrnjen z razlogom, vprašanje ostane | PASS |
| 7.4b | Čarovnik: prost naslov v območju DHCP | `Your router can give ... to another device`, z `[2]` vpišeš drugega | PASS |
| 7.4c | Čarovnik: prost lasten naslov | seja SSH se konča, na novem naslovu `continue` nadaljuje s korakom 1 | PASS, v prvem poskusu |
| 7.4d | Kabel in WiFi hkrati, naslov na `eth0` | `Network` pokaže `eth0`, po ponovnem zagonu je naslov isti | PASS, `eth0` ima prednost (metrika 100 proti 600), `wlan0` ohrani svoj naslov iz DHCP |
| 7.4f | Korak 8: računi, Telegram, ntfy | poskusni sporočili prideta | PASS. Telegram v prvem poskusu ni odgovoril, v drugem je. Kabel in WiFi takrat nista izgubila zveze, 20 poznejših povezav je uspelo; razloga program ni zapisal. Zdaj povezavo poskusi trikrat in razlog zapiše v `operations.log` |
| 7.4g | Koraka 9 in 10 | obe kopiji preverjeni, povzetek | PASS: ključ potrjen, lokalno in Samba prek imena računalnika, vseh 10 storitev teče |
| 7.4h | NetworkManager in vmesniki Dockerja | profil DHCP sistema se tam ne zažene | FAIL ob 12:05: `netplan-eth0` ni vezan na vmesnik in se je zagnal na `veth`. `managed=0` ni pomagal, `unmanaged-devices` je (preizkušeno začasno v `/run`). Dodano v korak 2, na čisti namestitvi še ni preizkušeno |
| 7.5 | Namestitev do konca, `doctor`, `sudo mlsk selftest --notify` | brez napak | PASS, 42 uspešnih, 0 napak, opozorilo samo zaradi temperature |
| 7.6 | Homepage | procesor, pomnilnik, disk; povezave do usmerjevalnika, Tailscale in ponudnika domene | PASS |
| 7.7 | Beszel | ime strežnika z naslovom, dve preverjanji | PASS, pri preverjanjih je viden samo naslov, kot pričakovano |
| 7.8 | Imena naprav v Pi-hole | nastavitev samo, če usmerjevalnik pozna imena | PASS: usmerjevalnik pove samo svoje ime, zato je nastavitev vklopljena, naprave pa imajo v Pi-hole naslov; kroga vprašanj ni |
| 7.9 | Čarovnik: aplikacija z opisom, nastavitve za pošto | opis pod imenom, vrstici `Server` in `Port` | PASS: nova skupina, ikona `Traefik`, opis, vrstici za pošto; obvestilo o posodobitvi je prišlo |
| 7.10 | ntfy v brskalniku | sporočilo pride ob zaprti strani | PASS |
| 7.11 | `sudo mlsk vault push` | sprememba je takoj na telefonu | PASS, sprememba je na telefonu takoj |
| 7.12 | `sudo mlsk mail-devices on`, sporočilo z drugega računalnika, `off` | sporočilo v Mailpit, po `off` ni povezave | PASS |
| 7.13 | `sudo mlsk outage-alarm setup`, strežnik ugasnjen 15 minut, `off` | zunanja storitev piše | PASS: `down` 10 minut po zadnjem klicu, `up` takoj po zagonu, po e-pošti in v Telegramu; po mrzlem zagonu je naslov isti in vseh 11 storitev teče. `doctor` je takrat opozoril na star pregled, popravljeno |
| 7.14 | Posodobitev Vaultwardna, ko je na voljo | `db_*.sqlite3` v `vaultwarden/data`, stara slika izgine | odloženo do nove različice |
| 7.15 | `uninstall`, `reset`, `snapshot diff` | brez razlik, tudi v `cmdline.txt` | PASS 26. 12. 2026: `No difference`. Mapa `whoami` obdržana, preklic z Enter, `eth0` ima spet naslov iz DHCP, datoteka za NetworkManager je odstranjena, kopije ostanejo. Popravljeno: ime aplikacije v povzetku, število datotek v predogledu |
| 7.16 | Dolgotrajna uporaba na novi čisti namestitvi z `main` | dnevne kopije, brez lažnih obvestil, pomnilnik in disk ne rasteta, posodobitve prek WUD ali bota | čaka |
