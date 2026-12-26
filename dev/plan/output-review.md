# Pregled izpisov in besedil (faza 8, pred Armbianom)

Pregled poteka zaslon po zaslon med čisto namestitvijo na Raspberry Pi. Spreminja se samo izpis, ne delovanje.

## 1. Splošna pravila

Potrdil lastnik 24. 12. 2026. Pravila preverja `dev/tests/test_output_rules.py`.

| # | Pravilo | Kje v kodi | Commit |
|---|---|---|---|
| 1 | Ob robu so samo naslovi. Besedilo in rezultati imajo zamik 2, ukazi 4. Dolga vrstica se nadaljuje pod svojim besedilom, ne pod znakom. | `terminal_format.py`, `terminal.sh` | `605e1a2` |
| 2 | Kar se je pravkar zgodilo, dobi znak (`✓`, `!`, `✗`). V tabeli je na začetku vrstice beseda. Preverbe: `OK`, `WARNING`, `FAILED`, `SKIPPED`; `watch` ima še `INFO` in `CRITICAL`. | `terminal_format.table` | `34d3733` |
| 3 | Ena storitev je ena vrstica, na koncu v pretekliku. Več storitev je en seznam: `Stopping services ...`, pod njim samo imena. Kopiranje je med seznamoma, ločeno s prazno vrstico. | `cli/base.py` (`service_list`, `one_line`), `cli/backup.py`, `backup_sequence.py` | `9a8b1cb` |
| 4 | V besedilu je ime (`Uptime Kuma`), v ukazu identifikator (`uptime-kuma`). Velja tudi za ntfy in Telegram. | `app_registry.names`, `app_registry.spoken` | `9a8b1cb` |
| 5 | Prazna vrstica je samo med vsebinskimi sklopi, pred naslovom in za njim, nikoli dve skupaj. Naslov, ki ga uporabnik odpre v brskalniku, ima prazno vrstico nad seboj in pod seboj. Vse se izpiše pravilno pri 80 stolpcih. | `terminal_format.help_rows`, `web_address`, `install.sh` | `a0e37c5` |
| 6 | Trajanje je v oklepaju, od 1 s naprej, brez decimalk (`4 s`, `2 min 58 s`). Končan korak je v pretekliku. `Took` se ne izpiše, kadar čas vključuje čakanje na uporabnika ali ga vrstica že pove. | `terminal_format.done_text`, `steps.py`, `continue.sh` | `c5248e4` |
| 7 | Čas je krajevni, `2027-03-24 19:02`. Starost je `just now`, `12 min ago`, `3 h ago`, `5 days ago`. | `terminal_format.format_time`, `format_age` | `d5aed4a` |
| 8 | Izpis sistemskih orodij je ob uspehu skrit. Ob napaki ostane zadnjih 20 vrstic. | `system_command.quiet`, `run_step --done` | `6c05d03` |
| 9 | Vprašanje je samo svoje besedilo, brez `Enter:` in `(required)`. Označeno je le, kar sme ostati prazno `(optional)` ali se med tipkanjem ne vidi `(hidden)`. | `interaction.ask` | `2b5b560` |
| 10 | Zaslon pove samo, kar uporabnik potrebuje zdaj. Kako kaj narediti, razloži korak, ki to potrebuje. Brez kopičenja informacij. | vsebina zaslonov | |
| 11 | Podatki stojijo v poravnanih stolpcih: ena vrednost na vrstico, sorodne stvari skupaj pod svojim naslovom. Težave so prve, vse dobro je ena vrstica na skupino. Nič se ne izgubi: vse podrobnosti kaže isti ukaz z `--all`. | `terminal_format.columns` | `97811d2` in naslednji |
| 12 | Napaka, ki jo uporabnik lahko popravi, ga ne vrže iz ukaza. Ukaz pove, kaj preveriti, in na istem mestu ponudi ponoven poskus. Kar je mogoče nadaljevati brez tega, se nadaljuje. Ponovni zagon je samo za tistega, ki sam izbere, da bo nadaljeval pozneje. | `scripts/phones.sh` | `c8e7a81` |

Nespremenjeno: zapisane vrednosti v datotekah, izhodne kode, izpis `--json`, imena ukazov, stopnje obvestil.

## 2. Zasloni

Stanje: čaka, pregledano (brez sprememb), spremenjeno.

| # | Zaslon | Stanje | Commit |
|---|---|---|---|
| 1 | Čarovnik: SYSTEM, STORAGE, SETTINGS, SERVER ADDRESS, NOTIFICATIONS, SERVICE VERSIONS, SUMMARY, HAVE READY | spremenjeno | `e36d412`, `d9ca7dd`, `c38626b`, `0708406`, `ccb7c09`, `21b6274` |
| 1.1 | CHANGE SETTINGS (`[2] Change settings`, `bash install.sh settings`) | spremenjeno | `8499b5b` |
| 2.1 | Korak 1: preverba strežnika | spremenjeno | `46073a5` |
| 2.2 | Korak 2: namestitev sistema, obvestilo o ponovni prijavi | spremenjeno | `b5d1b61` |
| 2.3 | Korak 3: Tailscale | spremenjeno, preverba na napravi deluje | `a1b395d`, `bf43f7a` |
| 2.4 | Korak 4: DNS in proxy | spremenjeno, izpis na napravi potrjen (vrstica `Configuration of ...` čaka na čisto namestitev) | `d6d75d5` |
| 2.5 | Korak 5: omrežje | spremenjeno, izpis, stalni naslov in preverba Split DNS na napravi potrjeni | `2a7b1fd`, `d3c360a` |
| 2.6 | Korak 6: certifikat | spremenjeno, na napravi potrjeno (napačen žeton, ponovni vnos, certifikat v 2 min 15 s) | `ebf821d`, `5b3a3e4` |
| 2.7 | Korak 7: storitve jedra | spremenjeno, na napravi še ni preverjeno | `99822d1` |
| 2.8 | Korak 8: računi | spremenjeno, na napravi potrjeno (račun, prijava, gesla, napačen žeton, Telegram) | `fd7fd9d`, `e4252d9` |
| 2.8 | Korak 8: del NTFY (naslov, prijava, temi v računu, poskusno sporočilo) | spremenjeno, na napravi potrjeno | `src/cli/notify.py` `ntfy_ready`, `src/notifications.py` `subscribe_ntfy` |
| 2.9 | Korak 9: kopije | na napravi potrjeno (ključ brez ločenega zaslona, ponujena zadnja deljena mapa in uporabnik, obe kopiji, časovnika) | `8f6978a`, `144648e`, `249e1da`, `7429762`, `a9c0d4b` |
| 2.10 | Korak 10 in INSTALLATION COMPLETE | na napravi pregledano; zadnji popravki besedil (oglasi, Telegram, storitev, ki ne teče) na napravi še niso preverjeni | `df4bb68`, `0a4bc28`, `d689f6f`, `02bc874` |
| 4 | `mlsk help`, `list`, `doctor`, `selftest`, `watch`, `version`, `report` | spremenjeno (krogi 1, 2 in 8) | glej spodaj |
| 5 | `mlsk start`, `stop`, `restart`, `app wizard`, `app list`, `app remove`, `app deploy` | spremenjeno (kroga 3 in 7) | glej spodaj |
| 6 | `backup now`, `verify`, `test`, `configure`, `rotate-key`, `restore`, `RESTORE.txt` | spremenjeno (kroga 6 in 9) | glej spodaj |
| 7 | ntfy: vsaka vrsta obvestila | spremenjeno, na napravi še ni pregledano | `03e2845` |
| 8 | Telegram: obvestila, `/help`, vsak ukaz bota, potrditve in zavrnitve | spremenjeno, na napravi še ni pregledano | `03e2845` |
| 9 | Napake: napačen vnos, Ctrl+C, nedosegljiv cilj kopij, zavrnjen uninstall prek Tailscale | spremenjeno, na napravi še ni pregledano | `26a9d31`, `33d3fd4` |
| 10 | `uninstall --dry-run`, `uninstall`, `reset` | spremenjeno, na napravi še ni pregledano | `dbc8b66` |

### Vrstni red pregleda ukazov

| Krog | Ukazi | Stanje |
|---|---|---|
| 1 | `mlsk help`, `list`, `version`, `updates`, `config show`, `doctor`, `watch`, `sudo mlsk selftest` | spremenjeno (kratek izpis, vse z `--all`) in na napravi pregledano; nato preurejeno po pravilu 11 in potrjeno; `doctor --all` in `watch --all` v zadnji obliki brez pripomb; `88fafa6` do `ed57c7f`, `97811d2` do `879e836` |
| 2 | `bash install.sh help` (s temami), `status`, `settings`, `check` (prej tudi `verify` in `permissions`), `detect`, `preflight` | spremenjeno in na napravi potrjeno; `help answers` ima po pripombi primer namesto imena dokumenta; `89368e1` do `cb0f815`, `770a612` |
| 3 | `mlsk stop`, `start`, `restart`, `logs`, `repair proxy, dns, kuma, homepage, files`, `clean --dry-run`, `clean` | spremenjeno in na napravi potrjeno; `abca22b` do `bfe8aed` |
| 4 | `mlsk notify`, `ntfy-test`, `selftest --notify`, `telegram bot status, enable, actions, danger`, ukazi bota, `telegram setup, rotate`, `ntfy-rotate`, `bash install.sh phones` | terminal: `notify`, `selftest --notify`, `telegram bot status` in `phones` spremenjeni (`f089d20` do `30da028`); stikala bota, `telegram setup`, `ntfy-rotate` in `notify` na napravi potrjeni; `phones` po pravilu 12 na napravi potrjen (besedilo o Wi-Fi nato popravljeno, `d813cc7`), nova oblika `selftest` potrjena; `telegram rotate` in vsa sporočila so spremenjena (`03e2845`), na napravi še niso pregledana |
| 5 | `mlsk vault sync`, `vault signups open, close`, `vault admin enable, disable` | spremenjeno in na napravi potrjeno (`19d86d3` do `f8849b3`); tudi obvestila ob odprtju in zaprtju (`7af398e`); še ni preverjeno besedilo pomoči pri `sync` (`cd25e8f`); napaka ob dveh hkratnih spremembah je popravljena (`166145c`), na napravi še ni preverjena |
| 6 | `mlsk backup now, verify, test, configure, targets, rotate-key`, `RESTORE.txt` | `now` potrjen brez sprememb; `verify`, `test` in `targets` spremenjeni in na napravi potrjeni (`4df9c7b`, `97c56cf`); menjava ključa na napravi uspela; `configure`, besedilo `rotate-key` in `RESTORE.txt` spremenjeni in na napravi pregledani (`bf11a23`, `3585bb5`, `3dec615`); `0` za omejitev prostora (`bae07e3`) na napravi potrjena; imena v `RESTORE.txt` se ne lomijo več (`c350139`) |
| 7 | `mlsk app list, inspect, wizard, deploy, remove, adopt, recover, apply` | spremenjeno, na napravi še ni pregledano (`2437f40`, `c9cf63b`) |
| 8 | `mlsk report`, `self-update --check`, `cert-check`, `validate`, `config set`, `kuma-setup`, `kuma-channels`, `autokuma-login`; `bash install.sh report`, `refresh-cli`, `pin-images`, `--check`, `--plan`, `--save-answers`, `--apps` | spremenjeno, na napravi še ni pregledano (`b52c059`) |
| 9 | `uninstall --dry-run`, `uninstall`, `reset`, `bash install.sh restore`, `sudo mlsk backup restore` | spremenjeno, na napravi še ni pregledano (`dbc8b66`, `33d3fd4`) |

Ukazi za razvijalce (`test`, `release-check`, `release-notes`, `snapshot`) in `mlsk internal` niso del pregleda.

## 3. Za odločitev

Odločitve lastnika 26. 12. 2026:

- `mlsk self-update` pusti datoteko jedra, ki jo je uporabnik spremenil sam, pri miru. Posodobi vse ostalo in na koncu pove, katere ni posodobil (D23, naloga 7.10).
- Fedora in Arch sta odložena brez roka. Dokler lastnik sam ne reče drugače, ju nihče ne načrtuje in ne omenja.
- Ko se aplikacija ustavi takoj po zagonu, se pred razveljavitvijo izpišejo zadnje vrstice njenega dnevnika. Čarovnik ponudi vrata iz datoteke Compose. Besedili sta najprej pri lastniku.
- `snapshot` pogleda tudi `/boot/firmware/cmdline.txt`, ker ga namestitev na Raspberry Pi spremeni.

Še odprto:

- `release.REPOSITORY` je zapisan z malimi črkami, repozitorij pa je `GlacialPigeon/melSanKel`. Uredi se z javnim repozitorijem (naloga 9.7).

## 4. Ugotovitve o delovanju

- CHANGE SETTINGS `[5]` je samo izbrisal shranjene nastavitve in izpisal ukaz. Zdaj vprašanja začne takoj (odločitev lastnika 24. 12. 2026, `523e6ae`).
- Korak 3 je izbiri `Route approved, continue` verjel brez preverbe, zato se je namestitev nadaljevala brez odobrene poti in z vklopljenim potekom ključa. Zdaj obe nastavitvi prebere iz `tailscale status --json` in čaka, dokler nista urejeni; obvoza ni (odločitev lastnika 24. 12. 2026). Enako velja pri obnovi na čistem sistemu.
- Korak 5 je o stalnem naslovu vprašal še enkrat, čeprav je izbran v čarovniku. Zdaj ga nastavi brez vprašanja in vpraša samo, če ne uspe; izbira usmerjevalnika se takrat tudi shrani (odločitev lastnika 25. 12. 2026).
- Korak 5 je dovolil nadaljevanje brez Split DNS. Obvoza ni več, ker brez njega računalnik ne najde Vaultwardna v koraku 8 (odločitev lastnika 25. 12. 2026).
- `Ctrl+C` pri vprašanju o naslovu je izpisal napako Pythona. Zdaj je to premor kot drugje.
- Če se je seja SSH prekinila, ko je bil naslov že nastavljen, korak pa še ne zabeležen, je `bash install.sh continue` javil, da datoteka že obstaja in ni od melSanKel. Zdaj sprememba teče do konca tudi brez terminala, ponovni zagon pa jo prepozna.
- Korak 6 se je ob neuspehu ustavil. Zdaj lahko uporabnik žeton takoj vpiše znova ali namestitev prekine; pred novim zahtevkom se preveri, ali je certifikat medtem že izdan (odločitev lastnika 25. 12. 2026).
- Pri zavrnjenem certifikatu je bil izpisan začetek vsega, kar je napisal certbot (opozorila Pythona), pravi razlog pa odrezan. Zdaj se pogosti razlogi prepoznajo (žeton, omejitev Let's Encrypt, zapis DNS) in povejo z enim stavkom, neznan razlog je ena vrstica.
- Če DuckDNS ni dosegljiv, lahko certbot v dnevnik NPM zapiše naslov zahtevka, v katerem je žeton. `mlsk logs` zdaj žetone in gesla znane oblike skrije, tako kot `mlsk report` (odločitev lastnika 25. 12. 2026, `64aafcf`).
- Korak 8: prijave storitev se v Vaultwarden shranijo takoj po ustvarjenem računu, šele nato je Telegram (želja lastnika 25. 12. 2026; prej je bil Telegram vmes). Vprašanje o prejetem preizkusnem sporočilu je odpadlo.
- `mlsk telegram rotate` je pri žetonu drugega bota svetoval `mlsk telegram setup`, ki drugega bota ne poveže. Zdaj `setup` pri delujoči povezavi vpraša, ali ohrani bota ali poveže drugega. Novega dobijo tudi What's Up Docker, Uptime Kuma in bot, stari ostane povezan, dokler novi ni pripravljen (odločitev lastnika 25. 12. 2026, `1bdc980`). Zamenjava bota je na napravi s pravim Telegramom uspela.
- Vaultwarden je ob vsakem zagonu čakal minuto, ker njegova slika stanje prvič preveri po 60 s. Pi-hole in What's Up Docker sta iz istega razloga čakala 30 s. Vse tri storitve imajo zdaj začetno obdobje, v katerem Docker preverja vsakih 5 s (odločitev lastnika 25. 12. 2026), vidno po novi namestitvi.
- Napačen žeton bota je namestitev ustavil z napako. Zdaj ga lahko uporabnik takoj vpiše znova, pri nedosegljivem Telegramu pa poskusi še enkrat (odločitev lastnika 25. 12. 2026).
- Korak 9 je imel pri dveh ciljih 14 vprašanj, zdaj jih je 6. En cilj ali oba se izbereta z enim vprašanjem, ključ pride takoj zatem, vsak cilj se preizkusi po vnosu. Urnik, število kopij in omejitev prostora imajo privzete vrednosti in se spremenijo z `mlsk backup configure`; domena Sambe se vpiše kot `DOMENA\uporabnik` (odločitev lastnika 25. 12. 2026). Prekinjen korak se začne znova, zato je mogoče izpustiti cilj, ki ne deluje.
- Dnevno preverjanje certifikata (`melsankel-cert-check.timer`) je odstranjeno: certifikat preverja `mlsk watch` vsakih 5 minut in opozori 14 in 7 dni pred potekom, dnevni pregled pa ni obvestil nikogar (`ef4d98a`).
- Obnovitveni ključ se je pokazal na ločenem zaslonu. Windows Terminal je po potrditvi v zgodovini pustil naslov in prazno stran (ključa ne). Zdaj se ključ izpiše pod ostalim besedilom, po odgovoru pa se zbrišejo samo njegove vrstice. Ločen zaslon ostane samo za zelo majhen terminal (odločitev lastnika 25. 12. 2026).
- Ponovni vnos deljene mape Samba ponudi zadnjo mapo in uporabniško ime, gesla ne (odločitev lastnika 25. 12. 2026).
- Kadar v koraku 10 kaj ni v redu, se izpiše samo razlog z ukazom. Prej je bil med vsemi napotki in se je izgubil.
- Nadaljevanje končane namestitve je na Raspberry Pi pred korakom 10 stalo 30 s brez izpisa: približno 50 zagonov Pythona za vprašanja, kaj je končano, nato preverjanje vsake faze posebej. Zdaj se oznake preberejo naenkrat, vse končano se preveri na začetku z eno vrstico `Steps 1 to N are finished`, storitve pa po štiri hkrati (odločitev lastnika 25. 12. 2026). Na napravi preverjanje zdaj traja 6 s. Pri tem se preverita tudi Pi-hole in Nginx Proxy Manager, ki sta bila prej preverjena šele v koraku 10.
- Ukazi za pregled so bili predolgi in so se prekrivali. Privzeto zdaj pokažejo najprej težave, vse dobro pa v eni vrstici na skupino. Nič ni izgubljeno: vse podrobnosti kaže isti ukaz z `--all`, vse ukaze pa `mlsk help all`. `mlsk status` (surova tabela Dockerja) je odpadel, njegovi podatki so v `mlsk list --all` (odločitev lastnika 25. 12. 2026).
- `mlsk doctor` je preveril samo, ali vsebnik teče. Zdaj upošteva tudi njegovo stanje (`healthy`), tako kot `mlsk list`.
- `mlsk watch` je o najnovejši kopiji trdil, da je preverjena, čeprav je bila preverjena prejšnja. Besedilo zdaj govori o kopijah ob zadnjem branju.
- `mlsk watch` brez `sudo` certifikata ni preveril. Zdaj ga prebere pri proxyju, ki ga kaže vsem.
- `mlsk config set` potrebuje `sudo`, pomoč in nasveti tega niso povedali.
- `bash install.sh preflight` na nameščenem strežniku pravi, da je na njem drug Docker (`ctr`), in svetuje odstranitev. Ukaz `ctr` pride s paketom `containerd.io`, ki ga namesti melSanKel, na seznamu lastnih ukazov (`OURS_COMMANDS`) pa ga ni. Isto preverjanje bi ustavilo tudi nadaljevanje namestitve, ki je bila prekinjena v koraku 2 po namestitvi Dockerja. Popravljeno (`89368e1`, odločitev lastnika 25. 12. 2026).
- `refresh-cli` je samo za razvoj, zato ga uporabnik v kratki pomoči ne vidi več. Kako teče posodobitev melSanKel, je dogovorjeno v `dev/plan/pre-release-plan.md` (D23, naloga 7.10).
- Neznano ime storitve je svetovalo `mlsk list`, ki kaže ime (`What's Up Docker`), ukazi pa poznajo samo identifikator (`wud`). Zdaj napaka našteje identifikatorje in predlaga najbližjega.
- `mlsk repair dns` je samo zagnal Pi-hole. Zdaj ga vpraša še za naslov storitve in javi napako, če ne vodi na strežnik (odločitev lastnika 25. 12. 2026, `100dfd8`).
- `mlsk clean` je vprašal tudi takrat, ko ni bilo ničesar za brisanje. Zdaj to samo pove (odločitev lastnika 25. 12. 2026, `bfe8aed`).
- `mlsk repair files` je v načinu Latest trdil, da so digesti pravilni, čeprav se tam ne preverjajo. Besedilo zdaj govori samo o datotekah.
- Ukaz, preusmerjen v `head` (`mlsk help | head`), izpiše `Broken pipe`. Zdaj se vsi ukazi `mlsk` takrat končajo tiho (odločitev lastnika 25. 12. 2026, `2db4a36`).
- `bash install.sh phones` je ob `Pause installation` svetoval `bash install.sh continue`, ki ne vodi k telefonom. Zdaj vsak `Not now` in konec vnosa vodita nazaj na `bash install.sh phones` (`30da028`).
- Beszel na Raspberry Pi za kontejnerje ni pokazal ničesar in je vsako minuto zapisal `bad memory stats`, ker ima jedro štetje pomnilnika izklopljeno. Korak 2 zdaj doda `cgroup_enable=memory cgroup_memory=1` v `/boot/firmware/cmdline.txt` in zahteva ponovni zagon, uninstall vzame ven samo dodano (odločitev lastnika 25. 12. 2026, `9b47dcb`). Ročni preizkus na napravi je uspel, samodejni čaka na čisto namestitev.
- `sudo mlsk ntfy-rotate` se je vedno ustavil pri Vaultwardnu, ker ta zavrne `sudo`. Star žeton je zato ostal veljaven, novo geslo za telefone pa ni prišlo v Vaultwarden, ker `mlsk vault sync` obstoječega vnosa ni spremenil. Zdaj se najprej odstrani star žeton, vnos `ntfy (phones)` pa se posodobi kot navaden uporabnik (odločitev lastnika 25. 12. 2026, `3ac0ac6`).
- ntfy ima dve prijavi za človeka: lastno za brskalnik in `reader` za telefone, ki lahko temi samo bere. Ostaneta ločeni, ker je tako varneje (odločitev lastnika 25. 12. 2026).
- Hitro preklapljanje stikal bota je sprožilo omejitev systemd, bot ni tekel, ukaz pa je izpisal uspeh. Bot nastavitve bere sam, zato ga stikala ne zaženejo več znova; če ne teče, ukaz to pove (odločitev lastnika 25. 12. 2026, `86bde94`).
- `mlsk telegram setup` je trdil, da je bot vklopljen, tudi ko je bil izklopljen. Zdaj preveri, ali res teče (`86bde94`).
- `bash install.sh phones` za že povezan telefon ni pokazal navodil. Zdaj jih pokaže vsakič in si ničesar ne zapomni, zato deluje tudi za drugi telefon iste vrste (odločitev lastnika 25. 12. 2026, `f401186`).
- Aplikacija ntfy temi brez privzetega strežnika išče na javnem `ntfy.sh`, uporabnik sam ni dovolj. `phones` zdaj najprej nastavi `Default server`, zato pri temah ni treba tipkati naslova; na telefonu preizkušeno (odločitev lastnika 25. 12. 2026, `0028b76`).
- `bash install.sh phones` se je ob `No` končal, zato drugi telefon ni prišel na vrsto. Zdaj pove, kaj preveriti, pošlje sporočilo znova ali telefon preskoči in nadaljuje (pravilo 12, odločitev lastnika 25. 12. 2026, `c8e7a81`).
- `selftest` je odprto opozorilo strežnika izpisal kot ključ (`Checks, checks: 1 open: units (critical)`). Zdaj ga pove s stavkom (`f4015fa`).
- Bot, ki se ni mogel zagnati, je v systemd ostal označen kot `failed` tudi po izklopu, zato bi `mlsk watch` javljal kritično napako za nekaj, kar je izklopljeno. Izklop zdaj to oznako pobriše (`4046a1f`).
- `ntfy-rotate` ima povsod eno prazno vrstico, ukaz na koncu `telegram setup` stoji posebej (`1ac42ca`).
- Beszel po vklopu štetja pomnilnika na Raspberry Pi kaže procesor, pomnilnik in omrežje vseh 11 kontejnerjev (potrjeno na napravi 25. 12. 2026). Vrata imata samo Pi-hole in Nginx Proxy Manager; ostale storitve so dosegljive samo prek proxyja, kar je namen.
- Skrbniška stran Vaultwardna je ostala vklopljena, dokler je uporabnik ni izklopil sam, na to pa ga ni nič opozorilo. Zdaj se izklopi po 1 uri (`sudo mlsk vault admin enable [MINUTES]`, od 1 do 240), zato žetona ni treba shraniti. Prva različica je čakala na redni pregled in je bila ob preizkusu na napravi 3 minute po izteku še vklopljena; zdaj jo izklopi lasten časovnik do sekunde, redni pregled je za rezervo (odločitev lastnika 25. 12. 2026, `6e80cdf`). Izklop ob uri je na napravi potrjen, obvestilo pa je prišlo dobro minuto pozneje, ker je ukaz čakal, da je Vaultwarden spet pripravljen; če ta ni bil pripravljen pravočasno, se je obvestilo izgubilo. Zdaj gre takoj, ob napaki pa se izklop ponovi (`f8849b3`). Tudi registracija se zapre do sekunde.
- `mlsk vault sync` se je po treh napačnih geslih končal. Zdaj ponudi ponoven poskus. Pri znanem računu znova vpraša samo za geslo, pri prvi prijavi tudi za e-pošto, ker je lahko napačna (pravilo 12, `19d86d3`).
- `mlsk backup verify` in tedenska preverba sta poškodovano najnovejšo lokalno kopijo preskočila in za starejšo izpisala uspeh. Zdaj javita, da je poškodovana, in povesta, ali je prejšnja cela (`4df9c7b`). Tudi `mlsk backup test` opozori, kadar najnovejše kopije ne more uporabiti (`97c56cf`).
- O odprti registraciji in skrbniški strani Vaultwardna je prišlo samo tiho sporočilo ob samodejnem izteku. Zdaj pride opozorilo z zvokom, ko se kaj od tega odpre (do kdaj, kdo, kako zapreti), in potrditev, ko se zapre. Žetona v sporočilu ni. Kar odpre bot, pove v pogovoru sam, zato gre takrat sporočilo samo v ntfy (odločitev lastnika 25. 12. 2026, `7af398e`).
- Po `Ctrl+C` med odpiranjem registracije ali skrbniške strani je ta ostala odprta brez konca in brez časovnika. Zdaj dobi oboje tudi takrat (`7af398e`).
- `mlsk backup configure` je geslo za `sudo` zahteval ob vsakem ogledu urnika. Zdaj ga samo, kadar časovnik na napravi še ni tak kot nastavitve (odločitev lastnika 25. 12. 2026, `bf11a23`).
- Omejitve prostora za kopije ni bilo mogoče odstraniti, ker je Enter ohranil staro vrednost. Zdaj jo odstrani `0` (odločitev lastnika 25. 12. 2026, `bae07e3`).
- `sudo mlsk vault admin enable` se je na napravi končal z `No such container`, ker je med čakanjem na Vaultwarden potekel čas registracije in je časovnik zamenjal kontejner. Stran je bila vklopljena, žeton pa ni bil izpisan; ob uri se je izklopila sama. Zdaj gredo spremembe nastavitev Vaultwardna ena za drugo, čakanje pa sledi novemu kontejnerju; ponovljeno in preverjeno v testnem okolju (`166145c`).
- `mlsk vault signups open` je konec časa shranil šele, ko je bil Vaultwarden pripravljen (na tej napravi po eni minuti). Če se je seja SSH vmes prekinila, je registracija ostala odprta brez konca in brez obvestila. Zdaj se konec shrani pred odprtjem, enako pri skrbniški strani (`166145c`).
- `mlsk app apply` aplikacije s tveganjem, ki ga je treba potrditi, ni mogel dodati nikoli: ob prvem zagonu jo je shranil, po potrditvi pa je bila shranjena različica v napoto. Zdaj pred potrditvijo ne shrani ničesar (`c9cf63b`).
- Aplikacija, ki je bila dodana brez zagona, je za zagon potrebovala notranji ukaz `mlsk internal app-tools`. Zdaj jo zažene `sudo mlsk app deploy IME` (`2437f40`).
- `mlsk validate` se je ustavil pri prvi napačni storitvi. Zdaj pokaže vse (`b52c059`).
- Obnova se je po treh napačnih ključih končala. Zdaj ponudi nov poskus (pravilo 12, `33d3fd4`).
- Bot je ponujal `/signups` od 1 do 24 ur, `mlsk vault signups open` pa dovoli največ 4 ure, zato `/signups 5h` ni uspel. Zdaj ponudi od 1 do 4 ure (`03e2845`).
- Sporočilo po ponovnem zagonu, pri katerem se kakšna storitev ni zagnala, je za Telegram svetovalo `mlsk start ...`, ki ga bot ne pozna. Zdaj svetuje `/services`, ukaz za strežnik pa je v besedilu; test preveri, da bot pozna vsak ukaz iz sporočil (`03e2845`).
- Bot ponovi zadnjo vrstico ukaza. Po novi obliki `vault signups open` bi zato odgovoril z ukazom za zaprtje namesto z izidom. Zdaj vzame vrstico z oznako uspeha ali napake (`03e2845`).
- Ob nepopolni kopiji je sporočilo ime cilja ponovilo in govorilo o prejšnji kopiji, čeprav je ena od novih dobra. Zdaj pove, kje kopija je (`03e2845`).
- Konec vnosa pri ukazu, ki ni del namestitve (na primer `mlsk app wizard`), je izpisal `Installation paused`. Zdaj piše `Stopped.` (`26a9d31`).
- Polna preverba na GitHubu je zelena, čeprav opravili `supported-systems` (Debian 13 in Ubuntu 26.04) padeta: v njunih kontejnerjih ni ukaza `docker compose`, zato se testi ustavijo pri štirinajstem, napako pa skrije `continue-on-error`. Enako je bilo že pred tem krogom. Popravek: v opravilo dodati Docker CLI z Compose in odstraniti `continue-on-error`. Preloženo na januar zaradi omejitve minut (odločitev lastnika 25. 12. 2026).
- `mlsk list` in `mlsk doctor` sta za What's Up Docker kazala `ERROR`, čeprav je delal: `sudo mlsk ntfy-rotate` je `wud/notifications.env` zapisal kot root, ukazi brez `sudo` je zato niso mogli prebrati. Enako bi se zgodilo pri `telegram rotate` in pri `telegram.json`. Datoteke zdaj ostanejo last lastnika mape (`dfd8ac0`). Na napravi potrjeno: datoteka je bila last roota, po popravku lastnika so vse storitve `RUNNING`.
- Pri tem je `mlsk doctor` pošiljal v dnevnik storitve, v katerem razloga ni. Zdaj pove, da nastavitev ni mogoče prebrati brez `sudo`, in svetuje `sudo mlsk repair files`, ki popravi tudi lastnika te datoteke (odločitev lastnika 25. 12. 2026, `306a91e`).
- Zgodovina sporočil (`/history`) se je izbrisala, ko je sporočilo poslal ukaz brez `sudo`, ker datoteke roota ni mogel prebrati. Tak ukaz tudi ni vedel za `/mute`. Datoteki zdaj ostaneta last lastnika mape, neberljiva zgodovina pa se nikoli ne prepiše (odločitev lastnika 25. 12. 2026, `6132e9f`).
- Telegram, povezan šele po namestitvi samo z ntfy, so dobila le sporočila melSanKel. Zdaj ga dobita tudi Uptime Kuma in What's Up Docker (odločitev lastnika 25. 12. 2026, `8c4a11c`; na napravi ni preizkušeno, ker je bila nameščena z obema kanaloma).
- Telegram konča ukaz pri presledku, zato je klik na `/signups 1h` poslal samo `/signups`. Bot zdaj sprejme `_` namesto presledka (`/signups_1h`, `/mute_off`, `/watch_all`, `/app_uptime_kuma`) in v besedilih kaže samo to obliko; `/signups` in `/mute` brez dodatka pokažeta gumbe enega pod drugim, kot `/restart` (odločitev lastnika 25. 12. 2026, `6162972`).
- `/status` je pri `Last message` upošteval samo sporočila preverjanj. Zdaj vzame zadnje poslano iz zgodovine (`6162972`).
- `/watch`, `/watch_all`, `/backup`, `/help`, `/history` in `mlsk notify` med utišanjem imajo krajšo obliko (odločitev lastnika 25. 12. 2026, `6162972`, `6660ae5`).
- Bot je pri `/selftest` pokazal samo zadnjih 12 vrstic, napake pa stojijo na začetku, zato si videl le `1 failed`. Zdaj pove, kateri test je padel (odločitev lastnika 25. 12. 2026).
- Zapiranje že zaprte registracije, izklop že izklopljene skrbniške strani, `/mute_off` brez utišanja in zagon storitve, ki že teče, so javili uspeh. Zdaj povejo, da je bilo tako že prej. `/start_service` ponudi samo ustavljene storitve, `/stop_service` samo tiste, ki tečejo, `/signups` najprej pove stanje (odločitev lastnika 25. 12. 2026).
- `/logs` pokaže zadnjih 20 vrstic brez imena kontejnerja, urejene po času; ukazi za strežnik v odgovorih bota se kopirajo s klikom (odločitev lastnika 25. 12. 2026).
- Obvestilo o posodobitvi je bilo v eni vrstici, na ntfy pa je svetovalo `/update whoami-app-1`. Zdaj ima vsaka stvar svojo vrstico, začne pa se z `/update` ali v brskalniku. Obstoječa besedila se zamenjajo z `sed -i '/_SIMPLEBODY=/d' /opt/stacks/wud/notifications.env && mlsk internal wud-setup` (odločitev lastnika 25. 12. 2026).
- `mlsk app inspect` je za dodano aplikacijo pokazal različico iz prvotne datoteke in svetoval, naj se doda. Zdaj pokaže različico, ki teče, in stanje (odločitev lastnika 25. 12. 2026).
- Čarovnik ne vpraša več o kopiji, kadar slika nima mape s podatki (odločitev lastnika 25. 12. 2026).
- Posodobitev aplikacije prek bota na napravi uspela; sporočilo What's Up Docker pride na oba kanala, posodobljena različica po `remove` in `deploy` ostane, lastnik datoteke se ohrani (na napravi potrjeno z `ls -l`).
- `mlsk uninstall` in `mlsk uninstall --dry-run` brez `sudo` nista delala: klicala sta `cli/labctl.py`, ki ne obstaja. Najdeno na napravi 25. 12. 2026, popravljeno s testom, ki datoteko poišče v nameščeni kopiji (`5da2fd1`). `bash install.sh uninstall` je delal ves čas.
- Kdor je pri namestitvi izbral samo ntfy in Telegram povezal pozneje, je imel v `bash install.sh status` korak 8 nedokončan. Zdaj ga konča shranjena povezava (odločitev lastnika 25. 12. 2026, `5f1ecfc`).
- Prava obnova prek delujoče namestitve (`sudo mlsk backup restore`) je na napravi uspela, bot in urnik kopij sta se vrnila.
- Besedila, potrjena 25. 12. 2026: obnova pove, da programi manjkajo in se prenašajo, samo kadar je kaj za prenesti (`e48e732`); odstranitev pri Dockerju našteje samo to, kar je tam, in po imenih, sistemske datoteke pa pove z besedami (`f027e90`). `--json` je nespremenjen.
- Prava odstranitev na Raspberry Pi 25. 12. 2026 je uspela, `reset` tudi, `snapshot diff` brez razlik. V izpisu najdeno in popravljeno (`0b99f2e`):
  - med odstranjevanjem ni bilo ničesar na zaslonu; zdaj ima vsak del svojo vrstico
  - povzetek je imena storitev in ponudnika domene bral iz mape, ki je bila že izbrisana (`autokuma`, `domain provider`); zdaj jih prebere pred brisanjem
  - v povzetku so zdaj tudi Docker in kopije, ki ostanejo, koraki so oštevilčeni po vrsti, z `cd` v mapo namestitve; kar velja samo ob dokončnem slovesu, je na koncu
  - predogled pri paketih našteje tudi tiste, ki jih je apt namestil zraven
- Sporočilo, da seja teče prek Tailscale, zdaj pove naslov, s katerega prihaja, in `tailscale down`. V Windows `Exit` v meniju povezavo lahko pusti vklopljeno (`0b99f2e`).
- Obnova na čist sistem na Raspberry Pi 25. 12. 2026 je uspela (kopija s Sambe, nov Tailscale, 10 storitev, prva kopija preverjena na obeh mestih). Najdeno in popravljeno:
  - seja, ki je bila odprta med obnovo, še nima dostopa do Dockerja; `mlsk doctor` je zato naštel 15 težav z napačnimi nasveti, `status` pa `does not answer`. Zdaj vsi ukazi, ki rabijo Docker, povedo samo to in kako naprej (`49948c2`)
  - opozorila v `mlsk doctor` imajo naslov, nasvet je en sam; v `selftest` je vsako v svoji vrstici (`5d14abc`)
  - takoj po obnovi je prišel lažni alarm `A backup is overdue`. Zdaj pride šele eno uro po prvi načrtovani kopiji, če te ni (`d5963ba`)
  - zadnji zaslon obnove ima oštevilčene korake, imena storitev se ne prelomijo na sredini (`cb909a4`); konec `reset` pove tudi za obnovo (`99f8791`)
- Po obnovi na Raspberry Pi je potreben še ponovni zagon (štetje pomnilnika), a tega ni nihče povedal. Zdaj je to prvi korak na zadnjem zaslonu obnove (odločitev lastnika 26. 12. 2026). Na preizkusni napravi sta možnosti v `/boot/firmware/cmdline.txt` ostali od ročnega preizkusa pred to namestitvijo, zato ju obnova ni dodala; Beszel pomnilnik kaže.
- Obnova vrne tudi datoteke Compose iz kopije. Hitrejši zagon (`44678e2`) je zato viden šele pri namestitvi, ne po obnovi starejše kopije.

## 5. Skupni pregled na napravi (drugi krog)

Priprava: `cd ~/melSanKel && git pull && bash install.sh refresh-cli`. Pri vsakem izpisu velja običajni način: predlog prej in potem, potrditev, šele nato koda. Zadnji del izbriše namestitev, zato je na koncu.

| Del | Ukazi | Kaj mora biti vidno |
|---|---|---|
| 1. Pregled (25. 12. 2026 v redu po popravku lastnika datoteke) | `mlsk list`, `mlsk doctor`, `mlsk watch`, `mlsk watch --all`, `sudo mlsk selftest` | brez težav, `server` namesto `device` |
| 2. Vaultwarden (25. 12. 2026 uspešno, obe obvestili ob odprtju in zaprtju pravočasni na ntfy in Telegramu) | `sudo mlsk vault signups open 1`, takoj zatem `sudo mlsk vault admin enable 5` | drugi ukaz počaka na prvega in izpiše žeton (ne pošiljaj ga); obe obvestili ob odprtju in zaprtju |
| 3. Aplikacije (25. 12. 2026 uspešno, tudi posodobitev prek bota) | `sudo mlsk app wizard` (Docker image, `traefik/whoami:v1.10.3`, vrata 80, `Yes, I will start it later`), `mlsk app list`, `sudo mlsk app deploy whoami`, `mlsk app list`, `mlsk app inspect /opt/stacks/whoami`, `sudo mlsk app remove whoami`, `sudo mlsk app deploy whoami`, `sudo mlsk app remove whoami --delete-data` | najprej `NOT STARTED`, po zagonu naslov; prvi `remove` pusti mapo, drugi izbriše vse. `adopt` pride na vrsto po odstranitvi, `apply` samo po želji |
| 4. Orodja (25. 12. 2026 uspešno; `--plan` na nameščenem strežniku zdaj pove, da je vse končano) | `mlsk report`, `mlsk cert-check`, `mlsk validate`, `sudo mlsk config set disk.warning 85`, `sudo mlsk config set disk.warning default`, `mlsk self-update --check`, `bash install.sh --plan`, `bash install.sh --check` | en izid na vrstico, brez surovih izpisov |
| 5. Bot | `/help`, `/status`, `/services`, `/apps`, `/app`, `/alerts`, `/watch`, `/watch_all`, `/backup`, `/backups`, `/disk`, `/cert`, `/updates`, `/net`, `/dns`, `/history`, `/logs`, `/mute_30m`, `/mute_off`, `/signups_5h`, `/signups_1h`, `/signups_close`, `/restart`, `/selftest`, `/backup_now` | ena vrednost na vrstico, težave najprej; `/signups_5h` zavrne. 25. 12. 2026 pregledano; nova oblika `/selftest`, `/logs`, `/backups`, `/restart`, `/start_service`, `/stop_service` in `/signups` na napravi še ni potrjena |
| 6. Žeton bota | `sudo mlsk telegram rotate`, prvič napačen vnos; `sudo mlsk telegram setup` z izbiro `Connect another bot` | vpraša znova na istem mestu, na koncu našteje, kdo uporablja nov žeton ali novega bota |
| 7. Ponovni zagon (25. 12. 2026 prek bota uspešno, obe sporočili na obeh kanalih) | `/reboot` ali `sudo reboot` | sporočili `The server is restarting` in `The server started again` |
| 8. Obnova prek delujoče namestitve (25. 12. 2026 uspešno, izvedena do konca) | `sudo mlsk backup restore`, konec z Enter pri potrditvi | razlike v stolpcih, nič ni spremenjeno |
| 9. Odstranitev (25. 12. 2026 uspešno, `snapshot diff` brez razlik) | `mlsk uninstall --dry-run`, `mlsk uninstall`, `bash install.sh reset`, `bash install.sh snapshot diff` | kaj gre in kaj ostane po imenih; `snapshot diff` brez razlik |
| 10. Obnova na čist sistem (25. 12. 2026 uspešno, napačen ključ vpraša znova) | `bash install.sh restore` | trikrat napačen ključ ponudi nov poskus; po obnovi vse deluje |

## 6. Osrednje storitve (odločitve lastnika 26. 12. 2026)

Načelo: melSanKel ne podvaja tega, kar storitev že zna sama. Namenjen ni samo lastniku, zato velja najboljši kompromis za vse; Vaultwarden bo uporabljala tudi družina. Vsaka naloga ima enega lastnika:

| Kdo | Za kaj |
|---|---|
| Uptime Kuma | ali storitev deluje |
| Beszel | obremenitev strežnika, usmerjevalnik, internet, po želji alarm od zunaj |
| What's Up Docker | nove različice in posodobitve |
| Homepage | začetna stran in stanje za družino |
| `mlsk watch` | kopije, vročina, disk, Tailscale in ostalo na strežniku |

Prvi sklop, narejeno:

- Z najnovejšimi slikami obvestil o posodobitvah osrednjih storitev ni bilo, ker se oznaka `latest` ne spremeni. Zdaj pridejo, z različicama, ki ju povesta sliki. Enako v `mlsk updates` in v botu. Pri preverjenih različicah ostane, kot je bilo. Stara slika se po uspešni posodobitvi izbriše (`5a00fa9`).
- Vaultwarden pred posodobitvijo kopira svojo bazo, ker vrnitev stare slike ne vrne tudi baze. Če kopija ne uspe, se posodobitev ne začne. Kopije, starejše od 30 dni, se brišejo. Koš se prazni po 30 dneh (`21d0061`).
- Čarovnik vpraša za skupino in ikono na Homepage. Privzeta skupina je `Applications` (prej `Other`). Za mapo z aplikacijami sta to vrstici `group:` in `icon:` v `melsankel.yaml` (`ea91364`).
- Beszel strežnik poimenuje z imenom in naslovom ter vsako minuto preveri usmerjevalnik in internet. Beszel do 0.21 pri teh dveh preverjanjih pokaže naslov, ker imen še nima (`e0fcd59`).
- Homepage pokaže procesor, pomnilnik in disk ter povezave do usmerjevalnika, Tailscale in ponudnika domene (`930ffe5`).
- Obvestilo o naslovu strežnika pride šele, ko ga ni pri dveh preverjanjih zapored. Prej ga je sprožil že kabel, izklopljen za trenutek (`86813cc`).
- Trije testi so se končali pred svojimi zadnjimi primeri, zato ti niso nikoli tekli. Zdaj tečejo in uspejo (`40c0ddd`).

Nastavitve osrednjih storitev so vidne šele pri novi namestitvi, ker obnova vrne datoteke iz kopije. Na Armbianu preveri: obvestilo o posodobitvi, posodobitev Vaultwardna (v `data` nastane `db_*.sqlite3`), Homepage in Beszel.

Drugi sklop, narejeno (besedila potrjena 26. 12. 2026):

- Čarovnik pred vprašanjem za ikono pove, kje je seznam ikon z imeni (`14c059a`). Skupina in ikona sta na napravi potrjeni.
- Bot: `/blocking` ustavi blokiranje v Pi-hole za nekaj časa, vklopi se samo. `/allow` pokaže nazadnje blokirana imena kot gumbe, sprejme pa tudi ime ali naslov strani. Oboje gre prek vmesnika Pi-hole (`4ebea25`).
- Kadar naslov nastavi strežnik sam, korak 5 pove, da ga usmerjevalnik ne sme dati drugi napravi (`f4cb0ce`). Nekateri usmerjevalniki (Telekom Slovenije) rezervacije zunaj območja DHCP ne dovolijo. Tam velja druga možnost iz besedila: območje se začne za naslovom strežnika, rezervacija pa ni potrebna.
- Pi-hole pokaže imena naprav, kadar jih usmerjevalnik pove. Namestitev ga vpraša sama, brez vprašanja uporabniku. Nastavitev je v Pi-hole, zato jo tam lahko spremeniš (`b1754a0`).
- `sudo mlsk outage-alarm setup`: zunanja storitev piše, ko strežnik ugasne ali ostane brez interneta. Kliče jo Beszel vsako minuto in o strežniku ne pošlje ničesar. Naslov preverjanja se preizkusi, preden se shrani, v poročilih je zakrit. Odstranitev na koncu opozori, da je treba preverjanje izbrisati tudi tam (`9d28c66`).
- `sudo mlsk ntfy-device add IME`: naprava dobi svoj žeton, z njim lahko samo pošilja v `lab-info`. Ntfy pošilja obvestila tudi v brskalnik, ko jih kdo tam vklopi (`0c474b6`).

`outage-alarm`, obvestila v brskalniku in imena naprav delujejo šele pri novi namestitvi. Na Armbianu preveri: alarm (izklopi strežnik za 10 minut), brskalnik v nastavitvah ntfy, `docker exec mlsk-pihole pihole-FTL --config dns.revServers`.

Tretji sklop, narejeno (besedila potrjena 26. 12. 2026):

- Aplikacija, ki se takoj po zagonu ustavi: pred razveljavitvijo se preberejo njene zadnje vrstice in stojijo pod razlogom, brez gesel (`69790a9`). Prej jih ni bilo mogoče videti, ker so bili kontejnerji že odstranjeni.
- Čarovnik ponudi vrata iz datoteke Compose, kadar so tam ena sama (`491cfdc`). Po zagonu pove, kaj vpisati, da aplikacija lahko pošilja pošto (`fd97117`).
- Prijava v dveh korakih v Nginx Proxy Manager: sporočilo pride takoj in pove, kaj izklopiti. Prej je ukaz čakal 4 minute in trdil, da storitev ni dosegljiva (`694241f`).
- Čarovnik zna tudi napravo v omrežju (NAS, tiskalnik): naslov s HTTPS in po želji nadzor ter povezava na Homepage. Zapisana je v `_lab/devices.json`, ki gre v kopijo. Kaže jo `mlsk app list`, odstrani `sudo mlsk app remove IME`. Naprava, ki ne odgovori, se ne zavrne, čarovnik ponudi popravek naslova (`0fe9499`).
- `sudo mlsk vault push`: sprememba je takoj na vseh telefonih. ID in ključ se preverita pri Bitwardnu, regijo (ZDA ali EU) melSanKel najde sam (`c18776c`).
- `sudo mlsk mail-devices on`: tiskalnik ali kamera pošlje pošto v Mailpit. Privzeto je izklopljeno, vrata so takrat samo na strežniku. Uporabniško ime pošiljatelja se v Mailpit pokaže kot oznaka.

`vault push` in `mail-devices` delujeta šele pri novi namestitvi. Na Armbianu preveri oboje.

Potrjeno na napravi 26. 12. 2026: `ntfy-device add`, sporočilo z žetonom, `list` in `remove`; `/blocking` in `/allow` v botu; dve preverjanji v Beszel; prazna skupina na Homepage izgine; zadnje vrstice aplikacije, ki se ustavi; naprava v omrežju od dodajanja do odstranitve. Pri tem najdeno in popravljeno:

- Ikona `Router` se na Homepage ni pokazala: stran z ikonami piše ime z veliko začetnico, datoteka pa je `router`. Zdaj velja ime, kot ga kaže stran, ali povezava do ikone. Ime, ki ga ni, pove že vprašanje (`8309c51`; na napravi potrjeno 26. 12. 2026).
- Čarovnik vpraša še za kratek opis, ki ga Homepage pokaže pod imenom, enako kot pri osrednjih storitvah. Velja za aplikacije in naprave, v `melsankel.yaml` je to `description:` (odločitev lastnika 26. 12. 2026, `f8d5280`).
- Docker aplikacijo, ki se ustavi, zaganja znova, zato je bil med zadnjimi vrsticami konec prejšnjega poskusa. Zdaj so samo vrstice zadnjega zagona (`aafef2f`).
- Pri usmerjevalniku kot napravi je pisalo, naj se njegov naslov rezervira v usmerjevalniku (`04c698c`).

Lasten naslov strežnika (besedilo potrjeno 26. 12. 2026): pri `Set it on this server` lahko lastnik vpiše drug naslov. Zamenja se pred korakom 1, ker ga Tailscale in Pi-hole uporabljata od koraka 3 naprej (`src/server_address.py`). Naslov usmerjevalnika, naslov iz drugega omrežja in zaseden naslov so zavrnjeni že pri vprašanju. Če usmerjevalnik z novega naslova ni dosegljiv, se strežnik vrne na starega. Usmerjevalnik vpraša, ali bi izbrani naslov dal drugi napravi (`src/dhcp_probe.py`): če bi ga, lastnik izbere rezervacijo ali drug naslov, če ga ne bi, korak 5 usmerjevalnika ne omenja več. Kadar v omrežju ni DHCP, vprašanja o rezervaciji ni. Na usmerjevalniku lastnika je preizkus vprašanja dal pravilne odgovore za osem naslovov. V datoteki z odgovori je to `static_ip`. Pri obnovi te izbire ni, ker mora naslov ostati isti kot v kopiji.

Ne naredimo: usmerjevalnik, internet in stran stanja v Uptime Kuma, tihe ure, dodatni seznami za Pi-hole, številke Pi-hole in What's Up Docker na Homepage, storitve systemd in diski v Beszel, slike v ntfy, HSTS, DHCP in Unbound v Pi-hole.
