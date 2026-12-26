# Test na napravi: Debian 13 VM

| Polje | Vrednost |
|---|---|
| Datum | 22. in 23. 12. 2026 |
| Sistem | Debian 13 (trixie) brez namizja, nameščen samo strežnik SSH (328 paketov), Python 3.13 |
| Naprava | VM v Hyper-V, External switch, Dynamic Memory |
| Omrežje | `/etc/network/interfaces` |
| Veja | `feature/versions-release`, od `a0b0277` do `406d0e5` |
| Izbire | ntfy and Telegram, Latest versions, kopije samo v lokalno mapo |
| Testiral | lastnik; ukaze in popravke pripravil Claude |
| **Rezultat** | **PASS**, `snapshot diff` na koncu brez razlik; kateri popravki na napravi niso bili posebej potrjeni, piše v razdelku 2 |

Stolpec Dokaz: »izpis« pomeni, da je bil izpis z naprave pregledan; »lastnik« pomeni, da je lastnik sporočil uspeh brez izpisa.

Testiranje je potekalo na dveh namestitvah. Na prvi so bile preizkušene predvsem aplikacije in obvestila, druga je bila čista namestitev s posnetkom pred začetkom. Zapis je sestavljen naknadno iz pogovora, zato commit pri nekaterih vrsticah ni naveden.

## 1. Rezultati

### Priprava in namestitev (čista namestitev)

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 1.1 | `bash install.sh snapshot` pred namestitvijo (328 paketov, 2881 datotek, 2 odprti vrati) | PASS | izpis |
| 1.2 | Namestitev do konca, 10 od 10 korakov | PASS | izpis |
| 1.3 | `mlsk doctor`, `mlsk version` | PASS | izpis |
| 1.4 | `mlsk selftest` | PASS, 35 od 35, potem ko je lastnik izklopil spanje (`systemctl mask`), kar zaradi lažnega opozorila ni bilo potrebno (glej 1.5) | izpis |
| 1.5 | Opozorilo o spanju | FAIL: lažno, ker sistem nima namizja. Popravljeno pozneje v `9b9ff44`; pogoj popravka na tem VM potrjen (`display-manager.service` je `not-found`), `mlsk watch` po popravku ni bil ponovno pognan | izpis |

### Telegram bot

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 2.1 | Odgovor na `/help` takoj po nastavitvi obvestil | FAIL: bot je ločeno stikalo in namestitev tega ni povedala (popravljeno v `db6da16`) | lastnik |
| 2.2 | Zagon storitve z `/start IME` | FAIL: večinoma samo pomoč; po `287ce19` kot `/start_service` PASS | lastnik |
| 2.3 | Več ukazov zapored | FAIL: lastna omejitev 10 na minuto; po `287ce19` (30 na minuto) PASS | lastnik |
| 2.4 | Vsi ukazi bota, tudi ponovni zagon in `/cancel_reboot` | PASS | lastnik |

### Ponovni zagon in izpad

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 3.1 | Obvestilo po ponovnem zagonu in obvestilo po izpadu napajanja, vzrok pravilno prepoznan | PASS | izpis obvestil |
| 3.2 | Obvestilo že ob začetku ponovnega zagona ali izklopa | PASS na `a0b0277` | lastnik |

### Uporabniške aplikacije

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 4.1 | Wizard s sliko (`whoami`) in namestitev, vnos v Homepage in Uptime Kuma | FAIL brez `sudo` (napaka šele po vseh vprašanjih, popravljeno v `14e4a2d`), s `sudo` PASS | izpis, lastnik |
| 4.2 | Wizard z mapo Compose | PASS | izpis |
| 4.3 | Compose z visokim tveganjem: opozorilo in preklic | PASS | izpis |
| 4.4 | `mlsk list` brez `sudo` po namestitvi aplikacije | FAIL (popravljeno v `61f9939`) | izpis |
| 4.5 | Obvestilo o posodobitvi in posodobitev prek Telegrama, `v1.10.2` na `v1.12.0`, uporabnikov `compose.yaml` nespremenjen | PASS | izpis, lastnik |
| 4.6 | `app remove`: vnos v Homepage izgine | FAIL pri zadnjem vnosu v skupini, PASS na `5f712c0` | lastnik |
| 4.7 | `app remove --delete-data`: izbrisan tudi monitor | PASS po `972fd75` | lastnik |

### Kopija in obnova

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 5.1 | `backup now`, `backup verify` v lokalno mapo | PASS | izpis |
| 5.2 | `backup test` | PASS | izpis |
| 5.3 | Varnostna kopija vključi uporabniško aplikacijo (prva namestitev) | PASS | lastnik |
| 5.4 | `backup restore`, vse storitve po obnovi zdrave | PASS | izpis |
| 5.5 | Obvestili o začetku in koncu obnove na ntfy in Telegramu | FAIL (ni bilo obvestila), PASS na `e672d7e` | lastnik |
| 5.6 | Napoved časa brez storitev | FAIL na `f1273d3` (1 min, dejansko 160 s), PASS na `3efc6b9` (3 min, dejansko 159 in 160 s) | izpis |
| 5.7 | Uptime Kuma po obnovi ni več v vzdrževanju | FAIL (vzdrževanje je ostalo), PASS na `96ae323` (popravek `f4922da`), monitor po minuti `Up` | izpis monitorja, lastnik |

### Testi in odstranitev

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 6.1 | `bash install.sh test` na napravi kot navaden uporabnik | FAIL na `eb67aed`, PASS 144/144 na `0fd3754` | izpis |
| 6.2 | `python3 -m unittest discover -s tests` v terminalu | FAIL na `eb67aed`, PASS na `def8ef4` in brez opozoril na `f1273d3` (1164 testov, 2 preskočena) | izpis |
| 6.3 | `uninstall --dry-run` po obnovi | FAIL na `9f30014` (0 storitev, lastni kontejnerji tuji), PASS na `96ae323` (10 storitev, 11 map, 0 tujih kontejnerjev) | izpis |
| 6.4 | Uninstall iz seje prek Tailscale brez zastavice se ustavi pred prvo spremembo | PASS | izpis |
| 6.5 | `uninstall --over-tailscale`: `COMPLETE`, 27 `REMOVED`, 29 `REVERTED`, brez `FAILED` in `PRESERVED` | PASS na `1ee13d7` | izpis |
| 6.6 | `reset` po ponovnem zagonu | PASS | izpis |
| 6.7 | `snapshot diff` | PASS na `406d0e5`: `No difference`, potem ko je lastnik razveljavil svoj izklop spanja | izpis |

## 2. Najdene napake

Stolpec Naprava pove, ali je bil popravek potrjen na tem VM-ju.

| Commit | Napaka | Popravek | Naprava |
|---|---|---|---|
| `a0b0277` | Obvestilo o ponovnem zagonu pride šele po vklopu | Obvestilo se pošlje že ob začetku | lastnik |
| `2255370` | Dnevnik ne pove, zakaj klic na Telegram ni uspel | Zapiše se razlog | ni zabeleženo |
| `db6da16`, `9c81b52` | Namestitev ne pove, da je bot ločeno stikalo, in izpusti več naslednjih korakov | Namig po nastavitvi Telegrama in daljši povzetek | ni zabeleženo |
| `14e4a2d` | Wizard brez `sudo` pade šele po vseh vprašanjih | `sudo` se preveri na začetku | ni zabeleženo |
| `61f9939` | Po namestitvi aplikacije `mlsk list` brez `sudo` ne more brati `apps.json` | Datoteka ohrani lastnika in pravice | ni zabeleženo |
| `972fd75` | `remove --delete-data` po navadnem `remove` pusti ustavljen monitor | Monitor se izbriše | lastnik |
| `33cf011` | Netočno besedilo o tem, kdo lahko bere `.env` | Popravljeno besedilo | ni zabeleženo |
| `5f712c0` | Zadnji vnos v skupini Homepage po odstranitvi ostane | Z vnosom gre tudi prazna skupina | lastnik |
| `e672d7e` | Obnova ne pošlje obvestil | Obvestila o začetku, koncu in napaki | lastnik; obvestilo o napaki ni preizkušeno |
| `37f5a30` | `selftest` navaja ukaz, ki ne obstaja | Pravi ukaz | ni zabeleženo |
| `37199d1` | Ponovnega zagona ni mogoče preklicati iz bota | `/cancel_reboot` | lastnik |
| `287ce19` | `/start` in `/stop` se tepeta s Telegramom, omejitev ukazov prenizka | `/start_service`, `/stop_service`, 30 na minuto | lastnik |
| `eb67aed` | Obnova na isti napravi po nepotrebnem svetuje `tailscale up` | Nasvet samo, ko Tailscale ni prijavljen | izpis |
| `0fd3754` | `refresh-cli` bi izbrisal `.py` datoteke iz osnutkov aplikacij in javlja `Permission denied` | Čisti se samo koda programa | izpis za opozorilo, brisanje samo s testom |
| `caf9e34`, `31d7887`, `8abdc87` | Koda ne zapre cevi pri branju kopije, oddaljenem preverjanju in korakih namestitve | Cevi se zaprejo | testi in lokalna kopija; prava Samba ne |
| `3efc6b9` | Napoved časa šteje zagon storitev kot počasno kopiranje | Kopiranje se meri ločeno | izpis |
| `f4922da` | Obnova vrne odprto vzdrževanje, Uptime Kuma ne pošilja opozoril | Obnova vzdrževanje konča | izpis, lastnik |
| `9f30014` | Če Kuma ne vrne seznama vzdrževanj, to velja kot prazen seznam | To je napaka, poskus se ponovi | samo test |
| `7a59e53` | Po obnovi uninstall ne pozna map storitev in bi pustil podatke | Obnova nove mape vpiše v dnevnik | izpis |
| `96ae323` | Sprememba različice v `compose.yaml` jedra (WUD) bi blokirala uninstall | Dovoljena je samo sprememba različice | samo test |
| `1ee13d7` | Uninstall iz seje prek Tailscale ni mogoč | `--over-tailscale`, odstranitev teče samostojno in piše v `uninstall.log` | izpis |
| `406d0e5` | `snapshot diff` šteje spremembe, ki jih sistem naredi sam | Dodane med izjeme | izpis |
| `9b9ff44` | Strežnik brez namizja prepoznan kot namizje, ker tudi Debian privzeto zaganja `graphical.target`. Med testom na Debianu napaka ni bila opažena, najdena je bila na Ubuntuju | Namizje mora imeti tudi prijavni zaslon | izpis za pogoj, brez ponovne namestitve |

Popravki samih testov, ki so na napravi padli ali obstali zaradi okolja (navaden uporabnik, Dynamic Memory, majhen `/tmp`, 80 stolpcev, način Latest, prava konfiguracija, pravi proxy): `c371354`, `f98fb80`, `28a7a96`, `25d50e0`, `5dd008e`, `863da91`, `deb8203`, `5644d88`, `4fe7fe3`, `7bc39ab`, `b0994dc`, `6443f39`, `def8ef4`, `f1273d3`. Ob tem je nastal še `d6c08ec`: iskanje IPv6 preživi neuporaben ukaz `ip`.

## 3. Ugotovitve

- **Predogled pred uninstallom se splača.** Napako z mapami po obnovi je pokazal šele `uninstall --dry-run`. Brez njega bi podatki ostali na disku.
- **Obnova naj bo pred uninstallom v vsakem testu.** Vzdrževanje v Kumi in izgubljeno lastništvo map se pokažeta samo po obnovi.
- **Trajanje kopije.** Jedro (tudi Pi-hole) je stalo okoli 160 s pri 13 do 20 MiB. Čas gre za ustavljanje in zagon, ne za kopiranje.
- **Posodobitev uporabniške aplikacije** se zapiše v `compose.melsankel.yaml`. Uporabnikov `compose.yaml` ostane nespremenjen.
- **Klic `deleteMonitor` v Uptime Kuma 2** deluje (del točke 8.5 v planu).
- **`install.sh test` se ustavi pri prvem neuspehu**, zato nizko število uspešnih skript ne pomeni veliko napak.
- **Spanje:** če ga na pravem namizju izklopiš, to naredi pred posnetkom, sicer ga `snapshot diff` pokaže kot razliko. Na strežniku brez namizja izklop ni potreben.
- **Slika odstranjene aplikacije** verjetno ostane v Dockerju: predogled je štel eno tujo sliko. Katera je bila, ni bilo preverjeno. Izbriše se z Dockerjem.

## 4. Ni preizkušeno

- Samba kot cilj kopij na čisti namestitvi (kopiranje z rclone samo v samodejnem testu)
- način Verified versions in posodobitev storitve jedra prek WUD, nato uninstall (8.6 v planu)
- uninstall iz lokalne konzole in iz neposredne seje SSH
- ali se je seja med `uninstall --over-tailscale` res prekinila (ni zabeleženo)
- celoten nabor testov na napravi po `f1273d3` (poznejši commiti samo v peskovniku)
- `tls: staging` pri `mlsk app apply`, `mlsk self-update` na novejšo izdajo
- obnova na povsem novi napravi
- opozorilo o spanju na sistemu z namizjem
- Debian 13 na pravem računalniku in na ARM64
