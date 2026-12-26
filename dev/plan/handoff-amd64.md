# melSanKel: predaja za nov chat, test na pravem amd64 (faza 8)

> Pred tem testom pride Armbian: `dev/plan/handoff-armbian.md`.

Stanje 24. 12. 2026. Debian 13 VM, Ubuntu Server 26.04 VM in Raspberry Pi 4 so zaključeni. Na vrsti sta prava računalnika amd64, Ubuntu in Debian, vsaj eden z namizjem.

## Stanje

- Repo: GlacialPigeon/melSanKel (javen), veja `main`, drugih vej ni.
- Plan: `dev/plan/pre-release-plan.md`, faza 8 teče. Fazo 9 začneva samo, ko rečem.
- Repo dodaj s push dostopom in ga kloniraj. Preberi plan (faza 8 in odločitve med testom na Raspberry Pi) in `dev/device-dev/tests/raspberry-pi.md`.
- Rezultati so v `dev/device-dev/tests/`, ena datoteka na napravo. Za vsak računalnik amd64 naredi novo datoteko po isti predlogi, npr. `ubuntu-amd64.md` in `debian-amd64.md`.
- Testi: `bash install.sh test` brez napak, `python3 -m unittest discover -s dev/tests` = OK. V peskovniku za polne teste namesti `age` in `rclone`.

## Kaj je novo od Raspberry Pi

- `bash install.sh restore`: obnova na čistem sistemu brez polne namestitve. Ob vsaki kopiji nastane `RESTORE.txt`.
- Vsaka namestitev ima svojo mapo kopij `melSanKel_backups/IME_ID`, lokalno in na Sambi. Share je lahko podan z imenom računalnika Windows.
- Obnovitveni ključ se pokaže na ločenem zaslonu in po potrditvi izgine.
- Korak 5 prebere Split DNS iz Tailscale. Korak 8 preveri, ali račun Vaultwarden obstaja, in napačno geslo vpraša znova.
- V kopiji in obnovi so tudi volumni Docker. Ena uporabniška aplikacija ne ustavi več kopije ali obnove vsega drugega.
- Po odstranitvi z obdržanimi mapami aplikacij `reset` deluje, mapo znova prevzame `mlsk app adopt`.
- Ukazi počakajo na petminutni pregled naprave, bot po prekinjeni povezavi ne ostane zaseden.

## Izbire

- ntfy and Telegram, **Latest versions**, `[2]` statični naslov melSanKel, kopije lokalno in na Sambo (en share).
- Verified se testira šele po pinih za izdajo (8.6). Pinov še ni.
- Druge naprave z melSanKel morajo biti ugasnjene ali odstranjene (isti Telegram bot, ista domena).
- Let's Encrypt: 5 enakih certifikatov na teden na domeno. Pred vsako namestitvijo preštej, koliko jih je bilo ta teden, po potrebi uporabi novo domeno. Obnova uporabi certifikat iz kopije.

## Predlagan vrstni red za vsak računalnik

1. Čist sistem, posodobitve, časovni pas `Europe/Ljubljana`, brez Dockerja in Podmana. Zapiši model, disk, omrežno kartico in različico.
2. Klon in `bash install.sh snapshot` **pred prvim** `bash install.sh`.
3. V Tailscale Admin izbriši staro napravo in stari Split DNS.
4. Namestitev do konca, nato nova seja SSH, `doctor`, `selftest --notify`, `sudo mlsk watch`.
5. Ponovni zagon in izpad napajanja.
6. Bot, `whoami`, posodobitev prek WUD, aplikacija z volumnom.
7. Kopija na oba cilja, `verify`, `test`, `test --source samba`.
8. Vsaj na enem računalniku: nov čist sistem in `bash install.sh restore`.
9. Uninstall prek neposredne seje (Tailscale na računalniku, s katerega se povezuješ, izklopljen), reboot, `reset`, `snapshot diff`.

## Na amd64 posebej preveri

- **Namizje** (GNOME ali KDE): `mlsk watch` opozori na spanje, po `systemctl mask` opozorilo izgine (8.7). Na nobeni napravi še ni bilo preizkušeno.
- SMART na notranjem disku SATA ali NVMe: vrstica `Disk health` mora biti prebrana, ne preskočena.
- Temperatura na procesorju Intel ali AMD. Vrstici `Power supply` in `Heat limit` sta samo za Raspberry Pi.
- Omejitve pomnilnika veljajo (na Piju je cgroup izklopljen).
- Statični naslov: Ubuntu Server prek netplan, namizje prek NetworkManager, Debian strežnik prek ifupdown.
- UEFI z več diski: izbira podatkovnega diska in opozorilo, če je lokalna kopija na istem disku.
- Uninstall na namizju: omrežje in spanje ostaneta, kot sta bila.

## Še samo s testi, na napravi še ne videno

- Korak 5: opozorilo ob manjkajočem Split DNS. Preizkus: potrdi, preden ga vneseš.
- En sam zapis o premoru po Ctrl+C.
- Razlog neuspele kopije v obvestilu in v `mlsk watch`. Preizkus: ugasni računalnik s share in poženi `backup now`.
- Vprašanje za prvo kopijo na koncu `bash install.sh restore`.
- `mlsk watch` v isti seji SSH po namestitvi brez dostopa do Dockerja.
- Čakanje ukaza na pregled naprave in obnašanje bota ob prekinjeni povezavi.
- `does not run, only copied` v predogledu kopije (aplikacija po `app remove`).

## Odprto

- Posodobitev storitve jedra prek WUD v načinu Verified, nato uninstall (8.6, po pinih).
- `tls: staging` pri `mlsk app apply` (8.5) in `mlsk self-update` na pravo novejšo izdajo.
- Testni dokument 8.1.
- `backup now` ustavi jedro za približno 160 do 180 s tudi pri malo podatkih. Samo opažanje.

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
- Predaja za naslednji chat gre vedno na GitHub kot `dev/plan/handoff-IME.md` (npr. `handoff-amd64.md`), ne kot lokalna datoteka. V dokument ne piši domen, naslovov IP, žetonov ali gesel, ker je repo javen.

## Začni tako

Preveri vejo in zadnji commit, poženi teste, vprašaj me, kateri računalnik je prvi in ali ima namizje, nato mi daj korake 1 do 4 s točnimi ukazi. Kode ne spreminjaj, dokler ne najdeva napake.
