# melSanKel: načrt do izdaje 1.0.0

Stanje: 26. 12. 2026. Vsa koda je na veji `main`, druge veje so izbrisane (odločitev lastnika). Faze 0 do 7 so narejene, faza 8 (naprave) teče. Vsaka naloga ima oznako (npr. 1.3), odločitve so v točki "Odločitve" spodaj. Stari zapisi v tem dokumentu še omenjajo izbrisane veje in dokumente.

Pravila dela: slovenski kratki odgovori, brez skrivnosti, avtor commitov GlacialPigeon, `execution_enabled:false` pomeni, da se nič ne izvede, uporabnikove Compose datoteke se nikoli ne spreminjajo. Do 1.0.0 ni združljivosti za nazaj.

## Izhodišče in veje

- Edina trajna veja je `main`. Manjše spremembe gredo naravnost nanjo, večje na kratko vejo, ki se po združitvi izbriše.
- Push na `main` požene samo `quick`. Polne preverbe ročno: `gh workflow run config-checks.yml --ref main` in `gh workflow run lint.yml --ref main`.
- Naslednje: dolgotrajna uporaba na Raspberry Pi, `mlsk self-update` (7.10), Armbian, pravi amd64, pini, dokumentacija, 1.0.0.
- Najprej se prebere ta dokument, naloge se odkljukajo v istem commitu, ki jih konča.

## Odločitve (zaklenjene)

| # | Odločitev |
|---|-----------|
| D1 | Prostor (8 GiB podatki, 2 GiB sistem, 8 GiB zunanji disk) je opozorilo, ne blokada. Če je prostor pod nekdanjim pragom blokade, ena potrditev. |
| D2 | **Čista namestitev je vedno zahtevana (final).** Obstoječ Docker ali kontejnerji namestitev ustavijo. Obvoza ni. |
| D3 | Ustavitve ostanejo: zasedena vrata 53, 80, 443 na IP-ju strežnika, nepodprt procesor ali 32-bitni sistem, nepodprta družina sistema, RAM pod 1 GiB, nečist gostitelj. |
| D4 | Čisto pomeni brez kontejnerjev, slik in volumnov katerega koli runtime-a. Paket `podman` je dovoljen. `podman-docker`, `moby-engine` in `docker.io` so konflikt. Preverba je na samem začetku, pred vprašanji. |
| D5 | DuckDNS je edini ponudnik domene. Koda ima vmesnik ponudnika, nov ponudnik je ena nova datoteka. |
| D6 | IPv6: preveri in opozori, ne podpiramo. |
| D7 | En zunanji disk za podatke. Opozorilo, če je lokalna kopija na istem disku kot podatki. |
| D8 | Plugin arhitektura: nov ponudnik, storitev, obvestilni kanal, cilj kopij ali ukaz bota je ena nova datoteka `.py`. Vsak modul svoj `.py`. Pokvarjen plugin ustavi zagon z imenom datoteke. |
| D9 | Testi: ena testna datoteka na modul ali področje, poleg tega pogodbeni testi `dev/tests/test_contract_*.py`. |
| D10 | `labctl.py` se razdeli v `src/cli/` po področjih, seznam pomoči se ustvari iz deklaracij ukazov. |
| D11 | Samodejnega razvrščanja aplikacij ni. Vrstni red je `order:` v odgovorih. |
| D12 | Odgovori so YAML (`answers.yaml`, `secrets.yaml`), mapa aplikacij `--apps DIR`. |
| D13 | ntfy je enosmeren. Upravljanje je samo v Telegram botu. Privzeti kanal v wizardu je `both`. |
| D14 | Stari ukazi `mlsk app` (image, draft-image, draft-compose, check, ready, add, edit, plan, prepare, start-plan, batch-check, batch-prepare, install) se skrijejo pod `mlsk internal`. Ne brišejo se. |
| D15 | Uninstall: register (`_lab`) se ne ohranja, mape aplikacij ostanejo. `mlsk app adopt` jih znova registrira. Podatke aplikacij izbriše samo izrecno vprašanje (privzeto ohrani). |
| D16 | Fedora in Arch sta odložena brez roka (odločitev lastnika 26. 12. 2026). Nista del 1.0.0 in ju ne načrtujemo, dokler lastnik sam ne reče drugače. |
| D17 | Pini: naredi jih lastnik na testirani različici ob vsaki izdaji, ločeno po distribuciji. Slike po arhitekturi, paketi po distribuciji. Na Archu so pini samo zapis, ne prisila. |
| D18 | Do 1.0.0 brez združljivosti. Od 1.0.0 semantične različice, številke formatov, migracije. |
| D19 | Dokumentacija se napiše ročno ob koncu. Opombe za README so zbrane v razdelku na koncu. |
| D20 | Kopije aplikacij: `backup: {include, exclude}` v `melsankel.yaml`. |
| D21 | Kopija: jedro skupaj, uporabniške aplikacije zaporedno (ustavi, arhiviraj, zaženi, naslednja). Namesto praga v GB je opozorilo na ocenjenem izpadu (privzeto 15 minut). Nalaganje na cilje teče po ponovnem zagonu, kot zdaj. Predkopiranje med delovanjem je možna kasnejša nadgradnja, ne za prvo izdajo. |
| D22 | Google Drive ni več cilj kopij (skupni rclone dostop ima omejitev prijav, lasten odjemalec zahteva projekt v Google Cloud). Ostaneta lokalna mapa in Samba. Odločeno 2026-12-22 med testom na Debian VM. |
| D23 | Posodobitev melSanKel je en ukaz (`mlsk self-update`), uporabnik ne pozna `git pull` ne `refresh-cli`. Pred njo se vedno naredi kopija. Osveži tudi nastavitve storitev jedra in ob napaki vrne prejšnjo različico. Aplikacij uporabnika se ne dotakne. Vedno jo sproži uporabnik. Naredi se po pregledu izpisov in pred prvo javno izdajo. Odločeno 25. 12. 2026. Datoteko jedra, ki jo je uporabnik spremenil sam, pusti pri miru in jo na koncu našteje (26. 12. 2026). |

## Faza 0: preverjanja pred delom

Vsaka naloga je kratko branje ali poskus, rezultat se zapiše v ta dokument.

- [x] 0.1 (WUD `POST /api/containers/watch`, po spominu na izvorno kodo; GitHub ni bil dosegljiv; `wud_api.check_now`; potrditev na napravi v fazi 8) Ali WUD API omogoča takojšnje preverjanje novih različic (za `/check_updates`).
- [x] 0.2 (da: `mlsk watch` že pošilja tedenski povzetek, `summary.day` in `summary.time`; privzeto zdaj nedelja 09:00) Ali `mlsk watch` že redno pošilja povzetek stanja.
- [x] 0.3 (da: `/restart` in `/update` sta imela gumbe že prej; zdaj vsi ukazi z imenom, tudi `/logs`, `/start`, `/stop`) Ali `/update`, `/restart` imajo gumbe za izbiro storitve.
- [x] 0.4 (da: `tailscale dns status` našteje poti Split DNS, tudi pri izklopljenem Tailscale DNS na strežniku; potrjeno na Raspberry Pi 24. 12. 2026; bereta ga `mlsk watch` in korak 5) Ali je Split DNS prek Tailscale preverljiv iz strežnika.
- [x] 0.5 (installer ne spreminja požarnega zidu; Docker objavlja vrata prek lastnih pravil, ki so običajno pred ufw, zato je ufw samo opozorilo z ukazi; firewalld spada v fazo 9) Ali obstaja požarni zid na strežniku (ufw ali nftables) in kaj dela.
- [x] 0.6 (`tailscale status --json`: `Self.KeyExpiry`, prazno, kadar iztek ključa ni vklopljen; že uporablja `diagnose`, `selftest` in `report`) Ali `tailscale status --json` vsebuje datum izteka ključa.
- [x] 0.7 (Android: ntfy ima en kanal obvestil na prioriteto, v sistemskih nastavitvah kanala za najvišjo prioriteto se vklopi preglasitev Ne moti; iPhone: preglasitve ni brez Apple Critical Alerts, svet je Focus s seznamom dovoljenih aplikacij in Telegram kot drugi kanal; zapisano v `scripts/phones.sh`; potrditev na napravi v fazi 8) Preglasitev "Ne moti" za kritična obvestila ntfy na iPhone in Android.
- [x] 0.8 (privzeto 12 ur; `NTFY_CACHE_DURATION` in `NTFY_CACHE_FILE` sta nastavljena in preživita ponovni zagon; priponke so izklopljene, ker `attachment-cache-dir` ni nastavljen, kar ustreza smislu: obvestila nimajo priponk) Privzeto hranjenje sporočil in priponke v ntfy.
- Odloženo (D16): 0.9 Sveža Fedora: ali je Podman nameščen privzeto, ali je Docker CE za zadnjo različico na voljo.
- [x] 0.10 Preizkus `docs/branch-dev/tests/12-app-manager.md` na Debian VM: napak ni bilo (21. 12. 2026, sporočil lastnik).

## Faza 1: plugin arhitektura in razdelitev `labctl.py`

Najprej, ker vse naslednje (Fedora, Arch, novi ukazi bota) postane ena nova datoteka namesto 10 do 26.

- [x] 1.1 (v `dev/plugins.md`: ponudnik domene, storitev, obvestilni kanal, cilj kopij, ukaz `mlsk`; ukaz bota pride v fazi 5) Opisati vmesnik za vsako področje: ponudnik domene, jedrna storitev, obvestilni kanal, cilj kopij, ukaz bota, ukaz `mlsk`. Kratek dokument s funkcijami, ki jih plugin mora imeti.
- [x] 1.2 Nalagalnik: poišče module v mapi, preveri vmesnik, pokvarjen plugin ustavi zagon z imenom datoteke in razlogom.
- [x] 1.3 (narejeno: ponudnik, storitev, obvestilni kanal, cilj kopij, ukaz `mlsk`; ukaz bota pride v fazi 5) Pogodbeni testi `dev/tests/test_contract_*.py` za vsako področje.
- [x] 1.4 Ponudnik DuckDNS v `src/providers/duckdns.py`. Zdaj je v 11 datotekah (`setup_config.py`, `labctl.py`, `duckdns-cert.sh`, `continue.sh`, `common.sh`, `core.sh`, `phase_state.py`, `install_status.py`, `uninstall.py`, `host_dns.py`, `install.sh`). Bash skripte kličejo samo splošen ukaz (npr. `provider issue-cert`).
- [x] 1.5 (narejeno: Compose, skupina Homepage, poverilnice, pričakovani status, vrstni red, korak namestitve in ustavitev pri kopiji so v datoteki storitve, izpis je enak kot prej; ostane izven datoteke: enkratna nastavitev Kuma/ntfy/Beszel in monitorji, ker jih še nobena druga storitev ne rabi) Jedrne storitve v `src/services/`, ena datoteka na storitev (Pi-hole, NPM, Vaultwarden, Kuma, AutoKuma, ntfy, WUD, Beszel, Homepage, Mailpit). Zdaj je Beszel v 12 datotekah, ntfy v 26, Mailpit v 9. Preimenovati `catalogue.py` v ime, ki ustreza vsebini.
- [x] 1.6 (narejeno: cilj kopij Samba v `src/backup_targets/`, obvestilni kanali ntfy in Telegram v `src/notifiers/`; namestitev kanala in prejemna stran Telegrama ostaneta, ukazi bota so faza 5) Obvestilni kanali v `src/notifiers/` (ntfy, Telegram) in cilji kopij v `src/backup_targets/` (lokalno, Drive, Samba).
- [x] 1.7 `labctl.py` (2187 vrstic) v `src/cli/`: `main.py`, `services.py`, `backup.py`, `apps.py`, `diagnostics.py` (doctor, selftest, report), `telegram.py`, `proxy.py`, `vault.py`. Vsak modul deklarira svoje ukaze in opise. Seznam pomoči se ustvari iz deklaracij. Postopno, po vsakem koraku vsi testi gredo.
- [x] 1.8 Odstraniti ostanke kataloga: `_media`, `_downloads` v `backup_inventory.py` in `backup_configure.py`.
- [x] 1.9 CI: `ruff` samo s pravili za napake (F), `shellcheck` za bash skripte, matrika Python 3.13 in najnovejši. Brez pravil za stil.

Preizkus faze: vsi obstoječi testi gredo, `bash install.sh test` je PASS, dodajanje poskusnega ponudnika ali storitve je ena datoteka.

## Faza 2: odgovori, staging, suhi tek

Vsak test na napravi je zdaj 30 do 60 minut tipkanja. Ta faza naredi preizkuse ponovljive.

- [x] 2.1 (`ask(key=)` in izbire menijev; ključi: `src/answers.py` SPECS; preverjevalnik je `check`, skrivnost je `secret`) `interaction.ask` in `choice` dobita neobvezen ključ. Vsako vprašanje ima ključ, preverjevalnik in oznako skrivnosti.
- [x] 2.2 (zapis v `docs/answers.md`; čarovnik hrani izbire kot prej v `setup-progress.json`; datoteko bere lasten bralnik podmnožice YAML, ker PyYAML pred korakom 2 ni nameščen) `answers.yaml`: `version: 1`, komentarji dovoljeni, neznan ključ je napaka. Prepolni obstoječo shrambo `setup-progress.json`. Delna datoteka je veljavna.
- [x] 2.3 `secrets.yaml` (pravice 0600, lastnik uporabnik, sicer zavrnjeno) ali spremenljivke okolja. Skrivnosti se ne izpišejo in ne zapišejo v dnevnike.
- [x] 2.4 `bash install.sh --answers FILE`, `--secrets FILE`, `--check` (samo preveri), `--save-answers FILE` (zapiše uporabljene nesenzitivne odgovore).
- [x] 2.5 Uničujoče izbire (formatiranje diska) zahtevajo `confirm_erase: ID_NAPRAVE`, ki se mora ujemati z `/dev/disk/by-id/...`. Sicer namestitev vpraša.
- [x] 2.6 (seznam v `docs/answers.md`) Ostane ročno: prijava v Tailscale in odobritev poti in ključa, računi Vaultwarden in Kuma, Telegram `/start`, prikaz obnovitvenega ključa, potrditve tipa "ali si odobril pot".
- [x] 2.7 (`src/apps_folder.py`; `backup: {include, exclude}` pride v fazi 4) `--apps DIR`: vsaka podmapa je aplikacija (`compose.yaml`, `.env`, konfiguracijske datoteke, neobvezen `melsankel.yaml`). Po uspešnem jedru po abecedi ali po `order:`. Ugotovitve morajo biti naštete v `accept_findings`, sicer ostane `prepared`. Napaka ene ne ustavi ostalih. Že nameščene se preskočijo. Izvirne datoteke se ne spreminjajo.
- [x] 2.8 `mlsk app apply DIR` isto na delujočem sistemu.
- [x] 2.9 (NPM dobi `LE_STAGING=true`; na prvi napravi preveri, da je certifikat iz staging CA, faza 8) `tls: staging` v odgovorih: certifikat iz Let's Encrypt staging, ne porabi omejitve 5 na teden.
- [x] 2.10 `bash install.sh --plan`: izpiše, kaj bi spremenil, ne spremeni nič.
- [x] 2.11 (`dev/tests/test_answers.py`, `test_setup_answers.py`, `test_apps_folder.py`) Testi: delna datoteka, neznan ključ, napačna vrednost, skrivnost v glavni datoteki, napačne pravice, `confirm_erase` ujemanje in neujemanje, `--check` ne spremeni nič, `--save-answers` da datoteko, ki jo `--answers` sprejme z istim rezultatom, `--apps` z dvema aplikacijama (ena z nesprejeto ugotovitvijo, ena z napako), ponovni zagon preskoči nameščeno.

## Faza 3: preverbe in opozorila

- [x] 3.1 (`host_checks.early_check()` v `_setup_once`, takoj po preverbi sistema, pred vsemi vprašanji; preflight v koraku 1 jo ponovi kot root in pozna Docker, ki ga je namestil melSanKel) Preverba čistega gostitelja prestavljena na sam začetek, pred vprašanja wizarda (zdaj je v koraku 1 po vprašanjih).
- [x] 3.2 (skupina `conflict`: `podman-docker`, `moby-engine`, `docker.io`; `podman` brez kontejnerjev, slik in volumnov (rootless uporabnik oziroma root) je dovoljen, skupaj z `runc` in mapo `/var/lib/containers`; ostalo še vedno ustavi) Konfliktni paketi `podman-docker`, `moby-engine`, `docker.io`: ustavitev z razlago in ukazom za odstranitev. Paket `podman` brez kontejnerjev, slik in volumnov je dovoljen.
- [x] 3.3 (preflight: opozorilo in ena potrditev, ali `accept_low_space: yes` v odgovorih; povzetek čarovnika isto kot opozorilo) Prostor: opozorila namesto blokad (D1), s tekstom, koliko je prostega in koliko je priporočeno.
- [x] 3.4 (javni naslov na vmesniku strežnika; zasebni `fc00::/7`, začasni in zastareli se ne štejejo; v povzetku čarovnika in v preflightu) IPv6: globalni naslov na vmesniku strežnika, opozorilo, da ni podprt.
- [x] 3.5 (`check_address`, samo opozorilo z `mlsk repair dns`) `mlsk watch`: sprememba IP-ja strežnika, samo opozorilo z ukazom za popravilo.
- [x] 3.6 (`check_tailscale_key` z nastavitvama `tailscale.warning` 30 in `tailscale.critical` 7 dni; `check_split_dns` prebere `tailscale dns status` in je preskočen, kjer te različice ne prikažejo poti) `mlsk watch`: iztek ključa Tailscale (če podatek obstaja, 0.6) in preverba Split DNS (če je izvedljivo, 0.4).
- [x] 3.7 (namizje = privzeti cilj `graphical.target`; varno je le, če so vsi štirje cilji spanja maskirani; v preflightu in v `mlsk watch`) Namizne izdaje (Ubuntu Desktop, Debian z namizjem, Fedora Workstation, KDE): opozorilo, če spanje ali ugasnitev ob neaktivnosti ni izklopljena.
- [x] 3.8 (`backup_inventory.same_disk`, v `ask_local`) Lokalna kopija na istem disku kot podatki: opozorilo.
- [x] 3.9 (samo opozorilo: ufw z `deny (incoming)` in nftables z `policy drop` na vhodu; melSanKel ne spreminja pravil) Požarni zid: preverba in opozorilo glede na 0.5.
- [x] 3.10 (privzeti kanal `both` je v meniju označen kot priporočen in opis pove zakaj; pravilo 49 (Enter ne izbere ničesar) ostane) Opis izbire kanala obvestil v wizardu pove, zakaj je privzeto `both`.

## Faza 4: App Manager, popravki in dopolnitve

- [x] 4.1 (`backup_selection.included`, `backup_inventory.plan` ga bere) **Napaka:** izbira "Include it in the full backup" nima učinka, `backup_inventory` je ne bere. Popraviti.
- [x] 4.2 (`backup_selection`, `apps_folder.check_backup`) `melsankel.yaml`: `backup: {include: true|false, exclude: [poti]}`. Poti relativne na mapo aplikacije, brez `..`, brez simbolnih povezav, brez nadomestnih znakov.
- [x] 4.3 (`app_wizard._ask_backup`) Wizard: vprašanje o kopiji postane tri izbire (vse / vse razen izbranih map / nič).
- [x] 4.4 (`backup_estimate`, `backup.downtime` (15 min) v `mlsk config set`, opozorilo ne ustavi kopije) Pred kopijo izpis velikosti po aplikacijah (informacija, brez praga v GB) in ocenjen izpad po aplikaciji. Ocena = velikost / izmerjena hitrost zadnje kopije (`stopped_s`); pred prvo kopijo previdna privzeta hitrost, ki se izrecno napiše. Opozorilo, če bi ena aplikacija stala dlje kot 15 minut (nastavljivo z `mlsk config set`).
- [x] 4.5 (`backup_restore_missing`) Obnova aplikacije z izključenimi potmi: stanje `prepared`, obvestilo, katere poti manjkajo.
- [x] 4.6 (`app_risk`, visoko tveganje ima lastno potrditev) Ugotovitve tveganja v Compose: `privileged`, `/var/run/docker.sock`, `pid` in `ipc: host`, `cap_add`, `devices`, `security_opt`. Zdaj samo `network_mode: host`. Stopnja "visoko tveganje" zahteva ločeno potrditev, v odgovorih izrecno ime ugotovitve v `accept_findings`.
- [x] 4.7 (`cli/apps_tools.py`, `mlsk internal app-tools ...`) Stari ukazi `mlsk app` pod `mlsk internal` (D14). Kratka pomoč: `wizard`, `list`, `deploy`, `remove`, `recover`, `inspect`, `apply`, `adopt`.
- [x] 4.8 (`app_adopt`) `mlsk app adopt`: znova registrira mapo aplikacije iz njenega `manifest.json`.
- [x] 4.9 (`uninstall_apps`) `mlsk uninstall`: predogled našteje aplikacije, zaustavi njihove kontejnerje, odstrani zapise v NPM, Homepage in Kumi, mape ostanejo. Eno vprašanje za izbris podatkov, privzeto ohrani, izbris po vpisu imena aplikacije. Izpis pove, kako mape znova uporabiš.
- [x] 4.10 (`kuma_api.delete_monitor`; klic `deleteMonitor` je treba potrditi na napravi (faza 8)) `mlsk app remove --delete-data`: poskusi izbrisati tudi zaustavljen monitor v Kumi (zdaj ostane z opozorilom).
- [x] 4.11 (`backup_groups`, `backup_session`, `backup_sequence`; ena datoteka arhiva (verzija 4, v delih)) Zaporedna kopija uporabniških aplikacij (D21). Jedro se kopira skupaj kot zdaj (podatki so majhni, kopija je skladna). Ko se jedro vrne, za vsako uporabniško aplikacijo po vrsti (abecedno ali po `order:`): ustavi, arhiviraj, zaženi, preveri, da teče, nato naslednja. Vsak projekt (vsi njegovi kontejnerji skupaj) je skladen. Če se aplikacija ne vrne, se zaporedje ustavi in pride kritično obvestilo. Obvestilo ob začetku našteje aplikacije z ocenjenim izpadom. Izpad po aplikaciji se zapiše v `backup-result.json` in je viden v `/backups`. Zaklep `operation_lock` in `_lab` ostaneta kot zdaj.
- [x] 4.12 (`test_backup_sequence`, `test_backup_restore_apps`) Testi zaporedne kopije: ena aplikacija se ne vrne (zaporedje se ustavi, obvestilo), prekinitev (Ctrl+C) vrne vse zaustavljene aplikacije, izpad velike aplikacije ne zadene ostalih, obnova iz kopije z več aplikacijami, lažen gostitelj kot pri `app_engine`.

## Faza 5: Telegram in ntfy

Vsi ukazi gredo v prvo različico, da se testira naenkrat. Vsak ukaz je en modul v `src/bot_commands/`.

Obstaja: `/help /status /services /alerts /backup /disk /cert /updates` (branje), `/backup_now /restart /update` (dejanja).

- [x] 5.1 (`bot_commands/{check_updates,watch,logs,apps,app,net,backups,history,dns}.py`; `/check_updates` in `/dns` potrebujeta potrditev na napravi v fazi 8: pot WUD in API Pi-hole v6) Branje: `/check_updates` (glede na 0.1), `/watch`, `/logs SERVICE` (skrivnosti skrite z `redact.py`), `/apps`, `/app SLUG`, `/net`, `/backups` (velikost po aplikacijah), `/history` (200 zapisov ali 90 dni), `/dns` (Pi-hole statistika).
- [x] 5.2 (`bot_commands/{mute,signups,start,stop,selftest}.py`, `notify_mute.py`; mute ne velja za sporočila WUD in Kuma, ker ju pošiljata ta programa) Dejanja: `/mute 2h` (kritična obvestila ostanejo, razen `/mute 2h all`; velja za oba kanala), `/signups 1h` (1 do 24 ur), `/start` in `/stop SERVICE`, `/selftest`.
- [x] 5.3 (`KIND = 'danger'`, ukaz `mlsk telegram bot danger enable|disable`, `reboot`, `update_all` samo patch, `/stop pihole|nginx-proxy-manager`; vse z drugim potrdilom) Stopnja danger z lastnim stikalom in dodatnim potrdilom: reboot, stop Pi-hole in NPM, `/update_all` samo za patch.
- [x] 5.4 (`Bot.choose`, `Bot.resolve`, `bot_text.split_message`) Gumbi namesto tipkanja pri `/update`, `/restart`, `/logs` (glede na 0.3). "Ali misliš ...?" pri neznanem imenu. Razdelitev izpisa nad 4096 znakov.
- [x] 5.5 (`watch_settings`: `summary.day` sun, `summary.time` 09:00; gre na oba kanala) Tedenski povzetek: nedelja 09:00 po časovnem pasu uporabnika, Telegram in ntfy (glede na 0.2).
- [x] 5.6 (spoštovano: ukazov ni) Ne dodamo: `/app_deploy`, `/app_remove` (wizard potrebuje terminal).
- [x] 5.7 (`notifications.default_link`, `SHOWS_COMMAND`, `watch.COMMAND_FOR`, WUD ntfy besedilo `On Telegram: /update NAME`) ntfy: povezava ob vsakem obvestilu (storitev, Kuma, naslov uporabniške aplikacije). V besedilu ukaz za Telegram (npr. "Posodobi: /update vaultwarden"). Gumbov za izvedbo ni.
- [x] 5.8 (`sudo mlsk ntfy-rotate`: novo geslo bralca in nov žeton, WUD, Kuma, Vaultwarden; stari žetoni se odstranijo šele nazadnje) ntfy: uporabniški ukaz za zamenjavo žetona izdajatelja in gesla bralca (zdaj samo `mlsk internal ntfy-init`).
- [x] 5.9 (`scripts/phones.sh`) Navodila za telefone: Tailscale mora biti vključen, da ntfy deluje zunaj doma. Preglasitev "Ne moti" glede na 0.7.
- [x] 5.10 (`dev/tests/_fake_servers.py`, `test_bot_servers.py`, `test_bot_contract.py`, `test_notify_mute_history.py`) Testi: lažna Telegram in ntfy strežnika (prava zanka brez interneta). Pogodbeni test vsakega ukaza: lastnik, tujec, dejanja izklopljena, zaklep varnostne kopije, napačen argument, dolg izpis, skrivnost v izpisu. Test dogodek x stopnja x kanal.

## Faza 6: selftest in obnova

- [x] 6.1 (`selftest.user_apps_check`, `app_health.problems`: kontejnerji, DNS in HTTPS za vsako nameščeno aplikacijo; shranjene, pripravljene in namerno ustavljene so preskočene; vrstica `core only` ne šteje več uporabniških kontejnerjev za tujce; `watch.check_apps` uporablja isti `app_health`) `mlsk selftest`: vrstice za uporabniške aplikacije.
- [x] 6.2 (`dev/tests/test_backup_restore_apps.py`: po obnovi so vse datoteke aplikacij bajt za bajtom enake, pin slike `@sha256` je pisan od uporabnika, `compose.yaml` ni spremenjen, stanje `deployed`, manifesti enaki) Preizkus obnove kopije z uporabniško aplikacijo: stanje `deployed`, pini slik, izvirne datoteke nespremenjene.
- [x] 6.3 (`selftest.TEST_LEVELS`: info, recovery, warning, critical na vsak izbrani kanal; utišano sporočilo je preskočeno, ne napaka; mrtev kanal se poskusi enkrat; `dev/tests/test_selftest_notify.py` tudi s pravima lažnima strežnikoma) `mlsk selftest --notify` pošlje po eno obvestilo vsake stopnje na izbrane kanale.
- [x] 6.4 (v oblačnem okolju ne more teči; `bash install.sh test` zdaj v povzetku našteje preskočene teste, `unittest discover` pokaže skip namesto napake; na napravi z `age` in `rclone` zaženi `bash install.sh test`, vrstica `Skipped` mora izginiti; potrditev v fazi 8) `test_backup_targets` na napravi z `age` in `rclone` (v oblačnem okolju ne teče).
- [x] 6.5 (`backup_verify.py`: vsakih `backup.verify_days` (7) se najnovejša kopija vsakega cilja prebere nazaj in primerja s kontrolno vsoto, v lastni enoti `systemd-run`, da `mlsk watch` ne čaka; `mlsk backup verify` ročno; poln testni izvoz zahteva ključ, ki ni na napravi, zato `mlsk watch` vsakih `backup.test_days` (90) le opomni na `sudo mlsk backup test`) Redno preverjanje, da je kopija berljiva (občasen testni izvoz).

## Faza 7: različice, izdaja, udobje

- [x] 7.1 (`cli/versioning.py`, `release.py`: `mlsk version` shows the version, the commit and the format numbers) `mlsk version` (različica melSanKel in številke formatov).
- [x] 7.2 (`formats.py` is the register of all stored files, `migrations.py` the migrations; a test refuses a raised number without a migration from 1.0.0) Številke formatov za vsako shranjeno datoteko, migracije od 1.0.0.
- [x] 7.3 (`self_update.py`: `mlsk self-update [--check]`, refuses without a migration; `release_check.py` and the watch notice of a new release) `mlsk self-update` (zavrne posodobitev brez migracije) in obvestilo o novi različici.
- [x] 7.4 (`dev/release.md`, `release_notes.py`, `.github/workflows/release.yml`; 0.x releases are marked as pre-release) Postopek izdaje: oznake (0.x za testne izdaje), CHANGELOG, opombe ob izdaji.
- [x] 7.5 (`boot.py`, `melsankel-boot.service` (written by `watch-timer.sh`): Pi-hole first, notice after the restart; marker of a clean shutdown) Vrstni red zagona po izpadu elektrike (Pi-hole prvi). Obvestilo po ponovnem zagonu.
- [x] 7.6 (`log_rotation.py`: 5 MiB, three copies, called by the host checks) Rotacija dnevnikov melSanKel.
- [x] 7.7 (`completion.py` and `scripts/mlsk.bash-completion` (to `/etc/bash_completion.d/mlsk`); `mlsk help NAME or TOPIC`; `NO_COLOR` in `terminal_format.py`) Dopolnjevanje ukazov v bashu (imena storitev). `mlsk help TEMA`. `NO_COLOR` in izpis brez terminala.
- [x] 7.8 (section ADVANCED in the registry: `kuma-setup`, `kuma-channels`, `autokuma-login`, `ntfy-test`, `cert-check`, `validate` stay callable, `mlsk help advanced` lists them) Skrivanje ukazov za napredne (`kuma-setup`, `autokuma-login`, `ntfy-test`, `validate` in drugi).
- [x] 7.9 (`SECURITY.md`, `LICENSE` (MIT, the owner must confirm), `CONTRIBUTING.md`, `.github/ISSUE_TEMPLATE/`, pull request template, badges in the README) `SECURITY.md`, licenca, `CONTRIBUTING`, predloge za prijavo napak, značka CI.
- [ ] 7.10 `mlsk self-update` po odločitvi D23. Zdaj zamenja samo kodo `mlsk` in formate datotek, na pravi novejši izdaji še ni bil preizkušen. Manjka:
  - zaslon pred posodobitvijo: nova in sedanja različica, kaj je novega (iz CHANGELOG), katere storitve se ponovno zaženejo, koliko časa traja, `Update now` in `Not now`;
  - kopija pred posodobitvijo; če ne uspe, se nič ne spremeni;
  - nove nastavitve storitev jedra (`compose.yaml`, `.env`, enote systemd, monitorji AutoKuma, vnosi Homepage); ponovno se zaženejo samo storitve, ki so se spremenile;
  - preverba po posodobitvi in vrnitev prejšnje različice, če kaj ne dela, z jasnim sporočilom;
  - datoteka jedra, ki jo je uporabnik spremenil sam, ostane, kot je; na koncu se našteje, katere niso posodobljene (odločeno 26. 12. 2026);
  - preizkus na napravi z dvema pravima izdajama 0.x, tudi z namerno pokvarjeno drugo.

## Faza 8: preizkus na napravah

- [ ] 8.1 Test dokument s tabelo: vsak ukaz bota, vsako obvestilo, vsak kanal. Kaj vpišeš, kaj mora priti nazaj, stolpec PASS ali FAIL.
- [ ] 8.2 Vrstni red: samodejni testi, Debian VM, Ubuntu VM, pravi amd64 (Ubuntu, Debian), Pi.
  - Debian 13 VM: opravljeno 23. 12. 2026, način Latest, zapis v `dev/device-dev/tests/debian-13-vm.md`. Ubuntu Server 26.04 VM: opravljeno 23. 12. 2026, način Latest, zapis v `dev/device-dev/tests/ubuntu-26.04-vm.md`. Raspberry Pi 4: opravljeno 24. 12. 2026, način Latest, WiFi in kabel, zapis v `dev/device-dev/tests/raspberry-pi.md`. Najprej čiščenje izpisov in besedil na čistem Raspberry Pi OS, predaja v `dev/plan/handoff-output.md`. Nato Armbian na Raspberry Pi 4 (Debian 13, nato Ubuntu 26.04), predaja v `dev/plan/handoff-armbian.md`. Nato pravi amd64, predaja v `dev/plan/handoff-amd64.md`.
- [ ] 8.5 Potrditi na napravi: `tls: staging` pri `mlsk app apply`. (Klic `deleteMonitor` v Kumi 2 deluje, potrjeno na Ubuntu VM in Raspberry Pi.)
- [ ] 8.6 Po pinih za izdajo: namestitev v načinu Verified versions, posodobitev storitve jedra prek WUD ali `/update`, nato uninstall in prazen `snapshot diff`. Do pinov se testira samo Latest versions.
- [ ] 8.7 Na sistemu z namizjem (amd64, GNOME ali KDE): `mlsk watch` opozori na spanje, po `systemctl mask` opozorilo izgine. Doslej sta bila preizkušena samo strežnika brez namizja.
- [ ] 8.3 `snapshot diff` po vsakem testu uninstall mora biti prazen.
- [ ] 8.4 Vsaka namestitev na novi domeni DuckDNS (omejitev 5 certifikatov na teden). Z `tls: staging` se omejitev ne porablja.

## Faza 9: pini, dokumentacija

- Odloženo (D16): 9.1 Fedora (Server, Workstation, KDE Plasma Desktop, amd64): Docker CE iz `download.docker.com/linux/fedora`, SELinux vklopljen (mape z oznako `:z`), firewalld odpre 53, 80, 443 za LAN, NetworkManager za statični naslov, `dnf versionlock`. Seznam v `supported_systems.json`, nova različica se doda, ko jo Docker podpira.
- Odloženo (D16): 9.2 Arch (amd64): Docker iz uradnih repozitorijev, tekoč (rolling), delnih posodobitev ni, pini samo kot zapis testiranih različic z datumom.
- [ ] 9.3 Pini: slike po arhitekturi, paketi po distribuciji in različici. Lastnik zažene `pin-images` na testirani različici in zapiše datum in testno napravo. Pred označitvijo izdaje ni nepreverjenih vnosov.
- [ ] 9.4 Python mora iti na 3.13 in najnovejši (CI matrika iz 1.9).
- [ ] 9.5 Dokumentacija (veja 12): README od začetka (stari dokumenti in README so izbrisani 26. 12. 2026), referenca ukazov ročno. Opcija: test, ki javi, če ukaz iz seznama pomoči ni omenjen v dokumentaciji.
- [ ] 9.6 Označitev 1.0.0.
- [x] 9.7 Javen repozitorij od 26. 12. 2026, z novim začetkom brez stare zgodovine (ta je imela e-naslov in domene). Pravilo: v repozitorij ne gredo domene, javni naslovi IP, e-naslovi, imena računalnikov, žetoni ali gesla. Minute za GitHub Actions so v javnem repozitoriju brezplačne. `LICENSE`, `SECURITY.md` in `CONTRIBUTING.md` se uredijo pred izdajo, README je lastnikov.
- Mape: `docs/` je za uporabnika, `dev/` je vse, česar program za delovanje ne potrebuje: `dev/tests`, `dev/device-tests` (ena datoteka na napravo), `dev/plan`, `dev/plugins.md`, `dev/release.md`.
- Testi na GitHubu: push zažene samo `quick` (okrog 3 minute), sprememba samo v `docs/` ničesar. Polna preverba je ročna, na koncu kroga in pred združitvijo: `gh workflow run config-checks.yml --ref main` in `gh workflow run lint.yml --ref main`. Januarja: `supported-systems` potrebuje Docker CLI z Compose, nato se odstrani `continue-on-error`; do takrat zelena polna preverba ne pomeni, da sta Debian 13 in Ubuntu 26.04 preizkušena.

## Odločitve med testom na Raspberry Pi (24. 12. 2026)

- Obnova na novi napravi ne potrebuje več polne namestitve: `bash install.sh restore` na čistem sistemu. Zamenja dogovor, da se obnavlja samo po polni namestitvi. `sudo mlsk backup restore` ostane za že nameščen sistem.
- Obnova zahteva isti sistem, uporabnika, UID, domeno in LAN IP. Ime gostitelja, omrežna kartica in različica sistema so lahko drugačni.
- Uporabniška aplikacija, ki se ne zažene, obnove ne ustavi.
- Zgodovina obvestil in utišanje nista v kopiji: datoteka, ki se med kopiranjem spremeni, bi ustavila celotno kopijo.
- En share Samba je dovolj, dveh hkrati ne bo. `rclone` ostane in se namesti vedno, ker ga potrebujeta Samba in obnova.
- `mlsk app list` izpiše tabelo, JSON samo z `--json`.
- Naprava, ki je imela podatke na ločenem disku, se obnovi po polni namestitvi z `sudo mlsk backup restore`.

## Opombe za README

- Raspberry Pi: melSanKel v `/boot/firmware/cmdline.txt` doda `cgroup_enable=memory cgroup_memory=1`, da Beszel vidi porabo kontejnerjev. Uninstall vzame ven samo to.
- Izgubljen telefon: odstrani ga v Tailscale in poženi `sudo mlsk ntfy-rotate`.
- Tailscale na telefonu mora biti vključen, da ntfy deluje zunaj doma. Telegram deluje brez tega in je rezervni kanal.
- Namestitev ne odpira vrat na usmerjevalniku.
- Če izdaja certifikata v koraku 6 vedno znova ne uspe, ga lahko uporabnik zahteva na spletni strani NPM: `ssh -L PORT:127.0.0.1:PORT UPORABNIK@NASLOV` (`HOST_PORT` iz `/opt/stacks/nginx-proxy-manager/.env`), nato `http://127.0.0.1:PORT` v brskalniku in `bash install.sh continue`. Namestitev tega ne izpiše več.
- Računalnik z Linuxom doseže strežnik prek Tailscale šele po `sudo tailscale set --accept-routes`. Namestitev tega ne omenja.
- Če žeton bota za Telegram uide: v @BotFather pošlji `/revoke`, nato `mlsk telegram rotate`. Namestitev tega ne izpiše več.
- Kdor želi, lahko botu prepreči dodajanje v skupine: v @BotFather pošlji `/setjoingroups`, izberi bota in `Disable`. Ni nujno, ker bot odgovarja samo lastniku v zasebnem pogovoru.
- Korak 10 ne izpiše več podrobnosti, zato sodijo v README:
  - Naslov strežnika: če ga je nastavil melSanKel, ga rezerviraj tudi v usmerjevalniku, če ta to zna. Usmerjevalnik zanj ne ve in ga lahko dodeli drugi napravi.
  - Naprava brez Tailscale, ki tudi nima Pi-hole za strežnik DNS, ne najde storitev.
  - Blokiranje oglasov: ko usmerjevalnik kaže na Pi-hole in strežnik ne dela, se doma ne odpre nobena spletna stran. Tailscale sam oglasov ne blokira, ker Pi-holu pošilja samo imena domene. Namesto v usmerjevalniku se Pi-hole lahko nastavi samo na eni napravi ali kot globalni strežnik DNS v Tailscale. Drugi strežnik DNS na napravi obide Pi-hole. Med polno kopijo Pi-hole nekaj minut ne dela, takrat ne dela tudi DNS.
  - Zunanja strežnika DNS, ki ju sprašuje Pi-hole: pokaže ju `mlsk config show`, spremeni se `FTLCONF_dns_upstreams` v `/opt/stacks/pihole/.env`, nato `mlsk repair dns`.
  - Uptime Kuma: stran stanja za druge (`/manage-status-page`), brez prijave. Dvostopenjske prijave v Kumi ne vklopi, ker se AutoKuma prijavi samo z geslom in potem ne dela več.
  - Vaultwarden: če želi potrditev e-pošte, je sporočilo v Mailpitu (prijava je v Vaultwardnu, vnos Mailpit). Skrbniška stran je izklopljena, vklopi jo `sudo mlsk vault admin enable [MINUTES]`, po 1 uri se izklopi sama, žetona ni treba shraniti.
  - Kdor je izbral samo ntfy, lahko Telegram doda pozneje: `mlsk telegram setup`, nato `mlsk internal wud-setup`.
  - Kje so kopije (mapa na disku in na deljeni mapi), kako se preverijo z obnovitvenim ključem (`sudo mlsk backup test`) in kako se spremenijo (`mlsk backup configure`).
  - Pred ponovnim zagonom ali izklopom pride sporočilo, po njem še eno, ko vse spet dela. Po izpadu elektrike sporočilo to pove.
  - Dopolnjevanje ukazov s tipko Tab deluje v novem terminalu.
  - Preverjanje vsega: `sudo mlsk selftest`. Nova izdaja: `mlsk self-update --check`.
- Vse je samo v angleščini.
- Vse posodobitve so ročne.
- Telegram bot teče kot root. Omejitev: en uporabnik, en zasebni pogovor, fiksni ukazi.
- Obnova in preverjanje: `mlsk selftest`, `bash install.sh snapshot`.
- Pripravljeni odgovori, testni certifikat in aplikacije iz mape: `docs/answers.md`.
- Windows 10: priporočamo Windows Terminal (Microsoft Store). Staro okno PowerShell s privzeto pisavo namesto `✓` in `✗` pokaže okvirček z vprašajem. Namestitev kljub temu deluje pravilno.

## Znane omejitve App Managerja (iz zadnje veje)

- Soglasje za odvisnosti je grobo (zdaj ima vsaka ugotovitev prikazano vrstico, ki jo povzroča).
