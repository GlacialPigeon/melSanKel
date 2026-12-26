# Test na napravi: Ubuntu Server 26.04 VM

| Polje | Vrednost |
|---|---|
| Datum | 23. 12. 2026 |
| Sistem | Ubuntu Server 26.04.1 LTS, minimalna namestitev (brez `ping` in `ufw`), jedro 7.0, Python 3.14 |
| Naprava | VM v Hyper-V, External switch, 6 jeder, 5,3 GiB pomnilnika, disk 124 GB, amd64 |
| Omrežje | netplan z `systemd-networkd`, ena žična kartica |
| Veja | `feature/versions-release`, od `406d0e5` do `32212f6` |
| Izbire | ntfy and Telegram, Latest versions, statični naslov nastavi melSanKel, kopije lokalno in na Sambo |
| Testiral | lastnik; ukaze in popravke pripravil Claude |
| **Rezultat** | **PASS**, vse najdene napake popravljene in ponovno preizkušene, razen kjer piše drugače |

Stolpec Dokaz: »izpis« pomeni, da je bil izpis z naprave pregledan; »lastnik« pomeni, da je lastnik sporočil uspeh brez izpisa.

## 1. Rezultati

### Priprava in namestitev

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 1.1 | Čist sistem: brez Dockerja in Podmana, vrata 80 in 443 prosta, 53 samo na 127.0.0.x (`systemd-resolved`) | PASS | izpis |
| 1.2 | `bash install.sh snapshot` | PASS, a narejen po shranjenih nastavitvah (glej 3) | izpis |
| 1.3 | Statični naslov prek netplan (Subiquity: `match` po MAC in `set-name`) | FAIL na `406d0e5` (ni `ping`), PASS na `578fcf3` | izpis |
| 1.4 | Razveljavitev ob neuspeli spremembi naslova: datoteka odstranjena, naslov isti, časovnik preklican | PASS | izpis |
| 1.5 | Namestitev do konca, 10 od 10 korakov, prva kopija `VERIFIED` na obeh ciljih | PASS | izpis |
| 1.6 | `mlsk version`, `mlsk doctor` | PASS | izpis |
| 1.7 | `mlsk selftest --notify`, vse štiri stopnje na ntfy in Telegramu | PASS, razen lažnega opozorila o spanju (popravljeno v `9b9ff44`) | izpis, lastnik |

### Telegram bot

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 2.1 | `bot enable`, `actions enable`, `danger enable` | PASS | izpis |
| 2.2 | `mlsk telegram bot status` brez `sudo` | FAIL na `98268c0` (pisal `off`), PASS na `c1b02ad` | izpis |
| 2.3 | Branje: help, status, services, alerts, backup, disk, cert, updates, check_updates, watch, logs, apps, app, net, backups, history, dns | PASS | lastnik |
| 2.4 | Dejanja: restart (Cancel in Confirm), stop_service, start_service, mute, signups, selftest | PASS | lastnik |
| 2.5 | reboot in cancel_reboot | PASS | lastnik |
| 2.6 | update za uporabniško aplikacijo | PASS | izpis bota |

### Ponovni zagon in izpad

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 3.1 | Ponovni zagon prek bota: obvestilo pred zagonom in po njem | PASS | lastnik |
| 3.2 | Po zagonu: statični naslov, `/etc/hosts` nespremenjen, bot teče, `36 passed, 0 failed` | PASS | izpis |
| 3.3 | Izpad (`Stop-VM -TurnOff`): obvestilo o izgubi napajanja, storitve tečejo | PASS | lastnik |

### Uporabniške aplikacije

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 4.1 | Wizard s sliko (`traefik/whoami:v1.10.3`) in namestitev | PASS | izpis |
| 4.2 | Wizard z mapo Compose (`nginx:1.27`, `.env`, volumen), prikaz ugotovitev, izvirne datoteke nespremenjene | PASS | izpis |
| 4.3 | `mlsk app list` brez `sudo` | FAIL na `083b3ca`, PASS na `c2b0317` | izpis |
| 4.4 | `app remove`, nato ponovni `app deploy` | FAIL na `c2b0317`, PASS na `8169c15` | izpis |
| 4.5 | `app remove --delete-data` s pravilnim imenom: mapa, registracija in monitor izbrisani | PASS | izpis |
| 4.6 | `mlsk stop` in `mlsk start` brez `sudo`, seznam aplikacij, ki naj tečejo, pravilen | PASS na `8169c15` | izpis |
| 4.7 | Posodobitev prek WUD in bota, `v1.10.3` na `v1.12.0`, `compose.yaml` nespremenjen, stanje `deployed` | PASS | izpis |

### Kopija in obnova

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 5.1 | `backup now` na lokalno mapo in Sambo, z uporabniško aplikacijo | PASS | izpis |
| 5.2 | `backup verify` | PASS (vrstici prikazani v izpisu kopije) | izpis |
| 5.3 | `backup test` in `backup test --source samba` | PASS | izpis |
| 5.4 | Obnova iz arhiva, prenesenega s Sambe: oznaka v mapi aplikacije vrnjena, `whoami` na `v1.12.0`, bot teče, `39 passed, 0 failed` | PASS | izpis |
| 5.5 | Po obnovi v Uptime Kumi ni aktivnega vzdrževanja, monitorji zeleni | PASS | lastnik |

### Testi in odstranitev

| # | Preizkus | Rezultat | Dokaz |
|---|---|---|---|
| 6.1 | `bash install.sh test` na napravi z `age`, `rclone` in Dockerjem | PASS, 148/148 | izpis |
| 6.2 | `python3 -m unittest discover -s tests` skozi cev | FAIL na `6b66f38` (3 od 3), PASS na `c848915` (6 od 6) | izpis |
| 6.3 | `uninstall --dry-run`: paketi po imenih, uporabniška aplikacija ni tuja | PASS na `c848915` | izpis |
| 6.4 | Uninstall iz lokalne konzole (`/dev/tty1`), vsi paketi odstranjeni, status `COMPLETE` | PASS | izpis |
| 6.5 | Po ponovnem zagonu: netplan samo izvirna datoteka, naslov prek DHCP, lokalna kopija ostala | PASS | izpis |
| 6.6 | `reset` in `snapshot diff` | brez ostankov melSanKel; edina razlika so stare nastavitve (glej 3) | izpis |

## 2. Najdene napake

| Commit | Napaka | Popravek |
|---|---|---|
| `578fcf3` | Statični naslov ni uspel, ker minimalni Ubuntu nima `ping` | Brez `ping` se usmerjevalnik preveri z ARP |
| `9b9ff44` | Strežnik prepoznan kot namizje, ker tudi Ubuntu Server zaganja `graphical.target` (enako velja za Debian brez namizja) | Namizje mora imeti tudi prijavni zaslon |
| `eaf125c` | Obarvana vrstica ob prelomu izgubi zamik | Barvna koda se ne šteje več v zamik |
| `c1b02ad` | `bot status` in `doctor` brez `sudo` bota kažeta kot izklopljenega | Datoteka s stikali (brez skrivnosti) je berljiva za vse |
| `083b3ca` | Pomoč in namigi za `mlsk app ...` brez `sudo`, čeprav ga zahtevajo | Povsod dodan `sudo` |
| `c2b0317` | Datoteke aplikacij je lahko bral samo root: `app list` pade, `mlsk stop` bi pozabil druge aplikacije | Datoteke pripadajo lastniku mape, nečitljiv seznam se ne prepiše |
| `8169c15` | Po `app remove` ponovni `deploy` ni mogoč, ker ostane monitor | `remove` izbriše tudi monitor (odločitev lastnika), njegova zgodovina se izgubi |
| `1d4e968` | V lokalni konzoli bi uninstall pustil vse pakete (najdeno z branjem kode) | Prijava se prebere iz `loginctl`; neznana seja se ustavi pred prvo spremembo |
| `ee837e0` | Predogled: `manual review: 32` in lastna aplikacija označena kot tuja | Paketi po imenih, aplikacije niso tuje |
| `c848915` | Test za `--over-tailscale` obstane, ko gre izpis skozi cev (napaka testa, ne programa) | Medpomnilnik se izprazni pred zagonom terminala |
| `5ef056c` | `snapshot diff` šteje časovne oznake apt in stanje snapd | Dodano med izjeme |
| `6ec8460` | Uninstall svetuje izbris DHCP rezervacije, čeprav je naslov nastavil melSanKel | Nasvet samo, ko je naslov rezerviran v usmerjevalniku |

`5ef056c` je bil potrjen na napravi. Besedilo iz `6ec8460` na napravi še ni bilo prikazano, ker je nastalo po uninstallu.

## 3. Ugotovitve

- **Posnetek pred prvim `install.sh`.** Tu so bile nastavitve shranjene že pred posnetkom, zato `snapshot diff` kaže odstranjeno mapo `~/.config/melsankel`. To ni ostanek.
- **Trajanje kopije.** Jedro je stalo 161 s pri 22 MiB. Čas gre za ustavljanje in zagon, ne za kopiranje.
- **Časovni pas.** Ubuntu Server ostane na `Etc/UTC`, zato so urnik kopij in ure v sporočilih bota v UTC. Pas nastavi pred namestitvijo.
- **Naslovi uporabniških aplikacij na samem strežniku** kažejo na javni IP, ker jih ni v `/etc/hosts`. Drugih naprav to ne zadeva.
- **`selftest` bere stanje zadnjega samodejnega teka**, zato lahko do pet minut kaže opozorilo, ki je že odpravljeno.
- **cloud-init** na tem sistemu ne upravlja `/etc/hosts`.

## 4. Ni preizkušeno

- način Verified versions in posodobitev storitve jedra prek WUD (8.6 v planu, po pinih)
- `/update_all` in `/backup_now` prek bota
- `app remove --delete-data` z napačno vpisanim imenom (v izpisu ni bilo prikazano)
- `uninstall --over-tailscale` in uninstall iz seje prek Tailscale
- `cloud-init` predloga za `/etc/hosts`
- `tls: staging` pri `mlsk app apply`, `mlsk self-update` na novejšo izdajo
- obnova na povsem novi napravi (na vrsti na Raspberry Pi)
- opozorilo o spanju na sistemu z namizjem
- Ubuntu na pravem računalniku in na ARM64
