# melSanKel: predaja za nov chat, test na Armbianu (faza 8)

> Čiščenje izpisov in pregled osrednjih storitev sta končana 26. 12. 2026, odločitve in ugotovitve so v `docs/device-tests/output-review.md`. Besedila v izpisih se zato razlikujejo od tistih v starejših zapisih.

Stanje 26. 12. 2026. Debian 13 VM, Ubuntu Server 26.04 VM in Raspberry Pi OS na Raspberry Pi 4 so zaključeni. Na vrsti je Armbian na istem Raspberry Pi 4, najprej Debian 13, nato Ubuntu 26.04. Pravi amd64 pride pozneje (`docs/plan/handoff-amd64.md`).

> Čista namestitev na Raspberry Pi OS Lite je bila narejena in v celoti preizkušena 26. 12. 2026, skupaj z odstranitvijo (`docs/device-tests/raspberry-pi.md`, razdelek 5). Na isti napravi zdaj nekaj dni teče nova namestitev z `main` (preizkus 7.16), Armbian pride za tem. Zadošča kratka ponovitev tabele »Osrednje storitve«.
>
> Novo od takrat, preveri na Armbianu: lasten naslov strežnika in vprašanje strežniku DHCP (`src/server_address.py`, `src/dhcp_probe.py`), datoteka za NetworkManager v koraku 2 (`scripts/container-network.sh`), kopija baze pred posodobitvijo Vaultwardna (7.14).
>
> Za pozneje: statični naslov na WiFi prek NetworkManager, s spremembo samo naslova v obstoječem profilu.

## Stanje

- Repo: GlacialPigeon/melSanKel (zaseben), veja `main`, drugih vej ni.
- Plan: `docs/plan/pre-release-plan.md`, faza 8 teče. Fazo 9 začneva samo, ko rečem.
- Repo dodaj s push dostopom in ga kloniraj. Preberi plan (faza 8 in odločitve med testom na Raspberry Pi), `docs/device-tests/raspberry-pi.md` in v `docs/plan/handoff-amd64.md` razdelka »Kaj je novo od Raspberry Pi« in »Še samo s testi, na napravi še ne videno«.
- Rezultate piši v `docs/device-tests/armbian-raspberry-pi.md` po isti predlogi, Debian in Ubuntu v isti datoteki.
- Testi: `bash install.sh test` = 181/181, `python3 -m unittest discover -s tests` = OK. V peskovniku za polne teste namesti `age` in `rclone`.

## Dogovorjeno

- Armbian 64-bit, na osnovi Debiana 13 in Ubuntuja 26.04. 32-bitni sistemi ostanejo nepodprti.
- Imam samo Raspberry Pi 4 (8 GB). Drugih 64-bitnih plošč nimam, zato na Orange Pi, Banana Pi in podobnih ni mogoče testirati. V dokumentaciji mora pisati, kaj je preizkušeno in kaj ne.
- Slika: `https://armbian.com/boards/raspberrypi400`, izdaja `Stable`, različica `minimal`, ne `rolling`. Raspberry Pi 400 ima isti čip kot Pi 4. Zagon na Pi 4 s to sliko še ni potrjen.

## Predlagano, lastnik še ni potrdil

- Fedora in Arch sta odložena brez roka (odločitev lastnika 26. 12. 2026), zato ju ne omenjaj in ne načrtuj.
- Razdelitev kode na `platforms`, `boards` in `networks` ni potrebna, ker vsi podprti sistemi uporabljajo iste pakete. V svojo datoteko gredo samo posebnosti plošč, in to šele, če jih test pokaže.
- Na pravem amd64 zadošča krajši test enega računalnika z namizjem: namestitev, `selftest`, `mlsk watch` (SMART, temperatura, spanje), izpad, ena kopija, uninstall in `snapshot diff`.

## Kje je koda lahko občutljiva na Armbian

| Področje | Kje | Vprašanje |
|---|---|---|
| Prepoznava sistema | `src/os_support.py` (`classify`), `src/supported_systems.json` | Kakšna sta `ID` in `VERSION_ID`? Če je `ID` svoj, `ID_LIKE` in kodno ime dasta stanje `derivative`. Preveri tudi, kaj se zapiše v kopijo kot `os_id`, ker obnova zahteva isti sistem |
| Omrežje | `src/static_ip.py` | `minimal` po dokumentaciji Armbiana uporablja systemd-networkd, strežniška slika CLI pa NetworkManager. Ali vmesnik nastavlja netplan? |
| cgroup za pomnilnik | `src/kernel_memory.py` (`CMDLINE`, `missing`) | Korak 2 na Raspberry Pi doda `cgroup_enable=memory cgroup_memory=1` v `/boot/firmware/cmdline.txt`, uninstall ju vzame ven. Druge plošče imajo nastavitve v `/boot/armbianEnv.txt` (`extraargs`) |
| Temperatura in napajanje | `src/watch.py` | `vcgencmd` morda ni nameščen. Takrat se temperatura bere iz `/sys/class/thermal`, vrstici `Power supply` in `Heat limit` se morata mirno preskočiti |
| Dnevniki | `src/boot.py`, `mlsk watch` | Armbian ima lahko `/var/log` v pomnilniku in zram. Ali je prepoznava izpada napajanja pravilna, če dnevnika prejšnjega zagona ni? |
| Uporabnik | `src/setup_config.py` | Prvi zagon poteka kot root in šele nato ustvari uporabnika. UID mora biti 1000 |
| Odstranitev | `src/snapshot.py` | Armbian ima svoje časovnike in datoteke, ki lahko v `snapshot diff` povzročijo šum |

## Vrstni red

### Armbian, Debian 13 minimal (poln test)

1. V Tailscale Admin izbrišem staro napravo in stari Split DNS. Slika, kabel, uporabnik `rpi`, posodobitve, časovni pas `Europe/Ljubljana`.
2. Izpis stanja **pred** vsem drugim, glej »Začni tako«.
3. Klon in `bash install.sh snapshot` **pred prvim** `bash install.sh`.
4. Namestitev: ntfy and Telegram, **Latest versions**, `[2]` statični naslov melSanKel, kopije lokalno in na Sambo. V koraku 5 namerno potrdim Split DNS, preden ga vnesem.
5. Nova seja SSH, `doctor`, `selftest --notify`, `sudo mlsk watch`.
6. Ponovni zagon in izpad napajanja: storitve, naslov, obvestili.
7. Aplikacija `whoami`, bot, posodobitev prek WUD.
8. Kopija na oba cilja, `verify`, `test --source samba`.
9. Uninstall prek neposredne seje (Tailscale na mojem računalniku izklopljen), reboot, `reset`, `snapshot diff`.

### Osrednje storitve, vidno šele na novi namestitvi

Te nastavitve nastanejo samo pri novi namestitvi, zato do čiste namestitve na Raspberry Pi OS (glej odločitev na začetku) niso preizkušene. Na Armbianu jih preveri po koraku 7. Obnova stare kopije jih ne pokaže, ker vrne datoteke iz kopije.

| Kaj | Kako | Kaj mora biti vidno |
|---|---|---|
| Naslov strežnika | korak 5 namestitve | pod datoteko tudi opozorilo o usmerjevalniku |
| Homepage | odpri stran | procesor, pomnilnik, disk; povezave do usmerjevalnika, Tailscale in ponudnika domene |
| Beszel | ime strežnika, Network Monitors | ime z naslovom, dve vrstici (usmerjevalnik in internet) |
| Imena naprav | `docker exec mlsk-pihole pihole-FTL --config dns.revServers` | nastavitev samo, če usmerjevalnik pozna imena, sicer `[]` |
| Obvestila v brskalniku | nastavitve v ntfy | vklop obvestil v ozadju, sporočilo pride ob zaprti strani |
| Alarm od zunaj | `sudo mlsk outage-alarm setup`, nato strežnik ugasni za 15 minut | zunanja storitev piše |
| Telefoni | `sudo mlsk vault push`, odjava in prijava v aplikaciji | sprememba je takoj na telefonu |
| Pošta naprav | `sudo mlsk mail-devices on`, sporočilo s tiskalnika ali z drugega računalnika na vrata 1025, nato `off` | sporočilo v Mailpit, po `off` povezava ni mogoča |
| Posodobitev Vaultwardna | ko je na voljo | v `vaultwarden/data` nastane `db_*.sqlite3`, stara slika izgine |

### Armbian, Ubuntu 26.04 minimal (krajši test)

Koraki 1 do 6, ena kopija z `verify` in korak 9.

## Na kaj paziti

- Kopija z Raspberry Pi OS se na Armbianu lahko obnovi samo, če se ujemajo sistem, domena, uporabnik, UID in LAN IP. Obnova `bash install.sh restore` je tu dober neobvezen preizkus.
- Let's Encrypt: 5 enakih certifikatov na teden na domeno. 24. 12. 2026 sta bila za isto domeno izdana vsaj dva. Armbian porabi še dva. Če so bile na isti domeni ta teden tudi VM, uporabi novo domeno.
- Če usmerjevalnik napravam pošilja kot strežnik DNS naslov tega strežnika, to pred novo namestitvijo vrni na privzeto. Sicer sveža naprava za DNS vpraša samo sebe in ne prenese ničesar, brez DNS pa ostane tudi vse ostalo v omrežju.
- Rezervacija naslova v usmerjevalniku je pri nekaterih mogoča samo znotraj območja DHCP. Naslov strežnika naj bo zato v območju in rezerviran, preden se naprava prvič zažene.
- Druge naprave z melSanKel morajo biti ugasnjene ali odstranjene (isti Telegram bot, ista domena).
- Pi je brez hladilnika in ventilatorja, zato je opozorilo o temperaturi pričakovano.
- Na oddaljenem share so mape prejšnjih namestitev. Ne briši jih brez mojega dovoljenja.

## Pravila

- Odgovori kratko in v slovenščini. Nikoli ne uporabljaj dolgih pomišljajev, tudi ne v kodi, dokumentih in besedilih.
- Povej mi točne ukaze, pričakovan rezultat in kaj naj ti pošljem.
- Ko najdeš napako: ponovi jo s testom, popravi, poženi vse teste, šele nato commit in push. En popravek na commit, brez force push.
- Avtor commitov: GlacialPigeon <GlacialPigeon@users.noreply.github.com> (prek `git -c`). Opozorila stop hooka o avtorju ignoriraj.
- Peskovnik teče kot root in nima omrežja do naprave. Testi morajo delati tudi za navadnega uporabnika, v terminalu z 80 stolpci, na napravi s pravo konfiguracijo, v obeh načinih različic in ko gre izpis skozi cev.
- Po vsakem popravku na napravi: `git pull && bash install.sh refresh-cli`.
- Nova angleška besedila za uporabnika naštej na koncu odgovora.
- Nikoli ne zahtevaj gesel, žetonov ali obnovitvenega ključa. Ne predlagaj ukazov, ki izpišejo geslo WiFi (profili NetworkManager, netplan datoteke z `wifis`, `nmcli --show-secrets`).
- Uporabnikovih Compose datotek ne spreminjaj. Združljivosti s starimi različicami do 1.0.0 ni.
- Če delo traja dlje, vmes na kratko sporoči, kaj delaš.
- Predaja za naslednji chat gre vedno na GitHub kot `docs/plan/handoff-IME.md` (npr. `handoff-amd64.md`), ne kot lokalna datoteka. V dokument ne piši domen, naslovov IP, žetonov ali gesel, ker bo repo nekoč javen.

## Začni tako

Preveri vejo in zadnji commit ter poženi teste. Nato mi daj ta ukaz za svež Armbian, še pred posnetkom:

```bash
cat /etc/os-release
cat /etc/armbian-release
cat /proc/device-tree/model; echo
id; dpkg --print-architecture; uname -r
systemctl is-active NetworkManager systemd-networkd
ls /etc/netplan /boot /boot/firmware
cat /sys/fs/cgroup/cgroup.controllers
findmnt /; findmnt /var/log
ip -br -4 addr
timedatectl | grep "Time zone"
command -v vcgencmd
```

Izpis primerjaj s tabelo zgoraj, šele nato mi daj ukaze za posnetek in namestitev. Kode ne spreminjaj, dokler ne najdeva napake.
