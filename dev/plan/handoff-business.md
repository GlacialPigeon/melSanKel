# melSanKel: predaja za nov chat, poslovna različica na napravah

Ena predaja za vse naprave. Kaj se testira na posamezni napravi in kaj se je pokazalo, je v njeni datoteki spodaj. V novem chatu lastnik pove, katera naprava je na vrsti.

Stanje 30. 12. 2026.

Za začetek zadostujeta ta datoteka in datoteka naprave. Starejši dokumenti v projektu na claude.ai so zgodovina; če se razlikujejo, velja ta.

## Cilj

Oseba, ki postavlja strežnike malim podjetjem, odgovori na vprašanja in dobi delujoč strežnik: gesla, datoteke, dokumenti, kopije računalnikov, računi zaposlenih, pravice in dostop od zunaj. Isto mora ostati uporabno doma.

Zdaj sva pri zadnjem koraku pred 1.0: dokazati na pravih napravah, da namestitev, uporaba, obnova na praznem strežniku in odstranitev delajo. Novih funkcij med testi ne dodajaj. Ideje samo zapiši.

Vrstni red do cilja:

1. Testi na napravah (zdaj).
2. Podpisani paketi `.deb` z lastne domene (B32), poskusna obnova z zagonom storitve.
3. Različica 1.0.
4. Šele nato ločen, zaseben projekt za upravljanje več strežnikov. Njegovi načrti ne sodijo v ta repo.

## Odločeno, ne odpiraj znova

- melSanKel deluje samostojno, brez obveznega plačila ali računa (B29).
- Dostop od zunaj je izbira: nič, Tailscale ali Cloudflare. Domena je DuckDNS, lastna v Cloudflare ali nobena.
- Vsaka storitev ima svoje račune, brez enotne prijave. Osebe in pravice ureja `mlsk people`.
- Nextcloud, Paperless in UrBackup so neobvezni.
- Vse posodobitve so ročne.
- Napaka ene storitve ne sme ustaviti kopije ali preverjanja drugih.
- Nova koda ne sme predpostavljati, da ima podjetje samo en strežnik.
- Licenca je PolyForm Shield (B31). O Nuitki se odloči pred 1.0, po testih.

## Kje je kaj, odpri šele, ko potrebuješ

| Vprašanje | Datoteka |
|---|---|
| Zakaj je nekaj tako narejeno (B1 do B34) | `dev/plan/business.md`, najprej poišči številko ali besedo, ne beri celotne |
| Kako je razdeljena koda, nova storitev ali ponudnik | `dev/plugins.md` |
| Kaj je bilo narejeno in kaj še manjka iz osnovne različice | `dev/plan/pre-release-plan.md` |
| Kaj se testira na napravi in kaj se je pokazalo | datoteka naprave spodaj |

## Naprave

| Naprava | Datoteka | Stanje |
|---|---|---|
| Raspberry Pi 4 | `dev/device-tests/business-raspberry-pi.md` | krog končan, vse PASS; popravki 1 do 21 so v kodi; E5 je zaključen brez kode |
| Debian 13 VM | `dev/device-tests/business-debian-13-vm.md` | **na vrsti**: nameščen 30. 12. 2026, sledijo dostop od zunaj, pošta in obnova |
| Ubuntu 26.04 VM | `dev/device-tests/business-ubuntu-26.04-vm.md` | čaka |
| Pravi računalnik, Debian 13 | `dev/device-tests/business-debian-13-pc.md` | čaka |
| Pravi računalnik, Ubuntu 26.04 | `dev/device-tests/business-ubuntu-26.04-pc.md` | čaka |

Predlagana razdelitev (lastnik je še ni potrdil). 1. krog na Debian VM (DuckDNS, Tailscale) odpade, ker ga je opravil Raspberry Pi (B34). Vsaka naprava ima svojo kombinacijo in eno obnovo, da se isto ne testira petkrat:

| Naprava | Domena | Od zunaj | Zakaj prav tu |
|---|---|---|---|
| Debian 13 VM | lastna v Cloudflare | Cloudflare, na koncu še Tailscale | Checkpoint omogoča več krogov |
| Ubuntu 26.04 VM | brez, samo to omrežje | nič | `systemd-resolved` na vratih 53, potrdilo na napravah |
| Raspberry Pi 4 | DuckDNS | Tailscale | arm64, ključ USB za kopije, izpad elektrike |
| Pravi Debian | lastna v Cloudflare | Cloudflare | najbližje strežniku pri stranki |
| Pravi Ubuntu | lastna v Cloudflare | Tailscale | kombinacija, ki je drugje ni |

## Kje sva zdaj (30. 12. 2026)

- Na vrsti je Debian 13 VM, 2. krog: lastna domena in Cloudflare, najnovejše različice (`Latest versions`). 1. krog odpade (B34).
- Namestitev na Debian VM je končana (koda `2c7bac5`, na VM `6474201`), vključno s prvo kopijo. D1 do D4, E1 do E7, F1, F3 in H1 do H4 so opravljeni (pri E3 manjka potrditev aplikacije Bitwarden, deljenje znotraj skupine se preveri še po obnovi). G1 do G4 (obnova) so opravljeni. H5, H6 in I1 do I3 so opravljeni (pri I1 manjka iskanje po besedilu). J1 do J7 so opravljeni, strežnik je odstranjen. Vse najdbe iz namestitve so v kodi, tudi navodila za začetnike v Cloudflare (13); odprta ostane samo 60 (besedila obvestil). P16 na AMD64 je 31. 12. 2026 uspel na `ca6cb1f`. Nova namestitev na VM je 31. 12. 2026 uspela (`b11b695`, zdaj posodobljena na `741786f`), seznam petih oseb in pošta prek Cloudflare delata. Naslednje: `mlsk people apply`, Vaultwarden, Nextcloud, Paperless, `mlsk access`, UrBackup, obnova, odstranitev. P14 je 30. 12. 2026 enkrat padel na AMD64, 31. 12. 2026 je uspel na obeh procesorjih, vzrok padca ni znan. Homepage ostane brez prijave (64). 6, 8, 19 in 31 (domena, ki je že v rabi, B41, `src/shared_domain.py`) so v kodi; 31 s pravim Cloudflare še ni preizkušena. Brez kode ostane samo 13 (navodila za začetnike v Cloudflare). Mailpit ima odslej `mailpit.DOMENA`. Potrjeni popravki do 38 so v kodi `8f8f7a8`, 40 do 48 in 50 v `8a10d90`; na VM ostane `6474201` do J7, zato tam brez `git pull`, nato nova namestitev z vsemi popravki. Čakajo še 6 do 9, 13, 15, 18, 19, 21, 25, 31 in 52. V kodi, a na napravi še ne preizkušeno: 39 do 51 in 53 do 58. Obvestila (Telegram, ntfy) lastnik uredi, ko vse drugo dela. **Med namestitvijo in obnovo na VM ne delaj `git pull` in ne spreminjaj kode.** Kar najdeva, zapiši v datoteko naprave, popravki so po obnovi.
- VM je na WiFi gostitelja, zato rezervacija v usmerjevalniku zanj ne deluje (datoteka naprave, 8 in 10). Naslov je nastavljen na strežniku.
- Zapise v Cloudflare je naredila namestitev.
- Mape: `/mnt/backup` za kopije računalnikov (UrBackup), `/mnt/server-backup` za kopije strežnika, poleg nje še Samba. Neobvezne storitve: Nextcloud, Paperless in UrBackup. Pri Paperless izberi samo slovenščino, ker več jezikov izgubi šumnike.
- Raspberry Pi in VM lahko tečeta hkrati, ker imata različni domeni in različna bota.
- Na VM prvič preveri popravke 1 do 4 in 9 do 11 (datoteka Raspberry Pi), ker se vidijo samo ob novi namestitvi.
- Stanje CI za `9d15ec2`: polni pregled uspešen. P16 je nazadnje uspel na `f0e32e4` (AMD64 in ARM64), pred popravki 17 do 21.
- P7 na GitHubu pada, ker Cloudflare za začasni naslov `trycloudflare.com` ne naredi zapisa DNS. Predor in storitev delata, vzrok ni v najini kodi. Pravi predor uporablja domeno lastnika in ga preveri vrstica D3.
- Odprto, ni potrjeno za namestitev: v P7 je Nginx Proxy Manager zasebni ključ naloženega potrdila izpisal v svoj dnevnik. Preveri pri načinu brez domene (Ubuntu VM), kjer melSanKel potrdilo naloži sam. `bash install.sh report` tega dnevnika ne vključi.

## Stanje kode

- Repo GlacialPigeon/melSanKel, veja **`feat/business`**. Dodaj ga s push dostopom in kloniraj to vejo.
- **`main` se ne dotikaj.** Združitev samo na izrecen ukaz lastnika.
- `handoff-amd64.md` in `handoff-armbian.md` sta starejša in veljata za `main`.
- `mlsk self-update` (7.10) počaka na pakete `.deb`.
- GitHub ob vsaki večji spremembi preveri celotno namestitev, kopijo in obnovo s pravimi vsebniki (P16, `dev/experiments/p16_everything.py`). Tam ni mogoče preveriti: Raspberry Pi, pravi Cloudflare, Tailscale in DuckDNS, Telegram, Samba, telefoni, Windows, prava pošta, pravi diski. Zato so testi na napravah.

## Pred vsako namestitvijo

- Dva strežnika z isto domeno ne smeta teči hkrati, ker zapis domene vodi samo na enega. Prejšnjega odstrani ali ugasni.
- Enega Telegram bota lahko posluša samo en strežnik. Za vsako napravo nov bot ali prejšnji strežnik ugasnjen.
- Let's Encrypt izda največ 5 enakih certifikatov na teden. Preštej, koliko jih je bilo ta teden za isto domeno. Obnova uporabi certifikat iz kopije in ne porabi novega.
- V Tailscale Admin izbriši staro napravo in stari Split DNS.
- DNS v usmerjevalniku ostane, kot je, ker isti internet uporabljajo tudi drugi.
- Kopija za obnovo mora biti zunaj naprave (Samba), ker se naprava pred obnovo izprazni.
- Posnetek `bash install.sh snapshot` je vedno pred prvim `bash install.sh`.
- Med krogom se koda na veji ne spreminja, da imata namestitev in obnova isto različico.
- Ko bo repo spet zaseben, `git clone` in `git pull` na napravi brez prijave ne delata.

## Kako delava

- Odgovori kratko, v slovenščini, na koncu eno vprašanje. Nikoli dolgih pomišljajev, tudi ne v kodi, dokumentih in besedilih.
- Povej po vrsti, kaj je treba: oštevilčeni koraki, točni ukazi, pričakovan rezultat in kaj naj pošljem. Ne ugibaj. Če se da preveriti na napravi, daj ukaz.
- Kodo naenkrat popravlja samo en chat, ker vsi delajo na isti veji. Pred delom `git pull`.
- Napaka: ponovi jo s testom, popravi, poženi vse teste, šele nato commit in push. En popravek na commit, en push na sklop, nato počakaj na CI. Brez force push.
- Napako, ki jo najdeš sam, zapiši in vprašaj. Podobna mesta potrjenega popravka popravi zraven.
- Nova ali spremenjena besedila najprej v chatu kot PREJ in POTEM, koda šele po potrditvi. Nova angleška besedila naštej na koncu odgovora.
- Besedila razume tudi nekdo, ki ne pozna Dockerja. Česar storitev že zna sama, ne podvajaj.
- Ena stvar, ena datoteka: sistemi, ponudniki in storitve so ločeni, brez naštevanja posebnosti po kodi (`dev/plugins.md`).
- Uporabnikovih datotek Compose ne spreminjaj. Združljivosti s starimi različicami do 1.0.0 ni.
- Avtor commitov: GlacialPigeon <GlacialPigeon@users.noreply.github.com> (prek `git -c`). README je lastnikov.
- Testi: `bash install.sh test`. Delati morajo tudi za navadnega uporabnika, pri 80 stolpcih, skozi cev, z `NO_COLOR` in brez UTF-8. V peskovniku ni Dockerja in ni omrežja do naprave; za polne teste namesti `age`, `rclone` in `restic`.
- Polni CI na veji: `gh api -X POST repos/GlacialPigeon/melSanKel/actions/workflows/config-checks.yml/dispatches -f ref=feat/business`. Samo P16: `gh workflow run experiments.yml --ref feat/business -f only=p16_everything` (približno ena ura).
- Po popravku na napravi, ki je že nameščena: `git pull && bash install.sh refresh-cli`.
- Od lastnika prosi samo za konec izpisa, kadar vse uspe. Celoten izpis samo pri napaki.

## Da se nit ne izgubi

Kar je samo v chatu, naslednji chat ne ve. Zato po vsakem končanem krogu pošlji na GitHub:

1. rezultate v datoteko naprave (PASS, FAIL, dokaz) in popravke v njeno tabelo na koncu,
2. novo odločitev lastnika v `dev/plan/business.md` z naslednjo številko B,
3. stanje v tabeli naprav v tej datoteki in, kaj je naslednji korak,
4. idejo, ki ni napaka, v `dev/plan/business.md` med odloženo, ne v kodo.

Če pogovor zaide drugam, na koncu odgovora povej, pri katerem koraku testa sva ostala.

## Varnost

- Nikoli ne zahtevaj gesel, žetonov ali obnovitvenega ključa.
- Ne predlagaj ukazov, ki izpišejo geslo WiFi (profili NetworkManager, netplan datoteke z `wifis`, `nmcli --show-secrets`).
- V dokumente ne piši domen, naslovov IP, e-naslovov, imen računalnikov, žetonov ali gesel. Za domeno uporabi `example.com`. `~/melSanKel-changes.txt` nima gesel, ima pa domeno in naslov, zato ga v repo ne kopiraj.

## Začni tako

Preveri vejo, zadnji commit in stanje CI. Preberi datoteko naprave, nato mi daj samo korake do prvega Checkpointa ali posnetka, s točnimi ukazi. Kode ne spreminjaj, dokler ne najdeva napake.
