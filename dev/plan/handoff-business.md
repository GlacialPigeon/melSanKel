# melSanKel: predaja za nov chat, poslovna različica na napravah

Ena predaja za vse naprave. Kaj se testira na posamezni napravi in kaj se je pokazalo, je v njeni datoteki spodaj. V novem chatu lastnik pove, katera naprava je na vrsti.

Stanje 2. 1. 2027.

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
| Debian 13 VM | `dev/device-tests/business-debian-13-vm.md` | krog končan 2. 1. 2027; VM ostane ugasnjen za 117, 118 in 127 ob naslednji odstranitvi ali obnovi |
| Ubuntu 26.04 VM | `dev/device-tests/business-ubuntu-26.04-vm.md` | **na vrsti** |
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

## Kje sva zdaj (2. 1. 2027)

- Krog na Debian 13 VM z domeno, ki je že v uporabi, je končan do odstranitve (U1 do U11 v `dev/device-tests/business-debian-13-vm.md`, koda `2c6076c` do `b397b37`). Štirje prvotni zapisi domene so bili ves čas nespremenjeni.
- V kodi so popravki vseh najdb tega kroga (67, 97 do 116). Obnova s Sambe s to kodo (`33b59aa`) je uspela, 1. 1. 2027.
- Krog U1 do U12 je končan, tudi 129 in 130 sta potrjena na VM (`c3c35bc`). Ob naslednji odstranitvi in obnovi preveri še 117, 118 in 127. Najdbe 131 do 135 (računalniki v UrBackup) so v kodi od `6eecf77`.
- CI: P16 (samo AMD64, na ARM64 ni KVM) je na `93cb907` uspel v celoti, tudi obnova na novem strežniku (1. 1. 2027). Na `c3c35bc` je vse delalo, tudi 130; padla je samo primerjava zgodovine v preizkusu, ki še ni poznala novih vrstic o geslih, in je popravljena. P16 je na `6eecf77` uspel v celoti (2. 1. 2027). P17 in P18 uspela 1. 1. 2027, P18 tudi v navideznem Debianu 13. Za drugi strežnik P16 jemlje slike iz kopije pri Googlu, ker Docker Hub skupnemu naslovu GitHuba omeji prenose.
- 137 do 140 so v kodi od `3dcb680`; P14, P18 in P19 uspeli, na napravah potrjeno 2. 1. 2027 (138 na Raspberry Pi: strežnik je brez kabla čakal 7 minut in nato sam zagnal vse storitve). P16 s to kodo je 2. 1. 2027 uspel v celoti (`99f54d8`, tek 53273763731). Po njem je v kodi še 141 (samo besedilo o pomnilniku), polni CI na `7ce9152` uspel. Nato 142 in 143 (diske pripravi uporabnik, B50): polni CI na `921cf3b` uspel. P16 na njem (tek 53283997459): namestitev, novi seznam diskov s pravim praznim diskom, kopija, obnova in nov strežnik so uspeli; padel je preizkus lastne aplikacije, ker Docker Hub GitHubu ni dal slike `traefik/whoami`, in zaradi tega še preverjanje praznega `/opt/stacks`. Ponovitev 2. 1. 2027 je uspela v celoti.
- **V teku: Ubuntu 26.04 VM**, brez domene, samo domače omrežje. Priprava, posnetek in Checkpoint so narejeni 2. 1. 2027, namestitev se še ni začela. Najdbe 141 do 143 so v kodi. Dve namestitvi: prva s podatki na sistemskem disku, druga kratka s podatki na disku 30 GB (E1). Podatki, priprava in dodatne točke so v datoteki naprave. Po Ubuntuju še krog na Raspberry Pi.
- VM je na WiFi gostitelja, zato rezervacija v usmerjevalniku zanj ne deluje (datoteka naprave, 8 in 10). Naslov je nastavljen na strežniku.
- Raspberry Pi in VM lahko tečeta hkrati, ker imata različni domeni in različna bota.
- P7 na GitHubu pada, ker Cloudflare za začasni naslov `trycloudflare.com` ne naredi zapisa DNS. Predor in storitev delata, vzrok ni v najini kodi. Pravi predor uporablja domeno lastnika in ga preveri vrstica D3.
- Potrjeno 2. 1. 2027 na Ubuntu VM, najdba 150 (datoteka naprave), popravek po koncu kroga: v P7 je Nginx Proxy Manager zasebni ključ naloženega potrdila izpisal v svoj dnevnik. Preveri pri načinu brez domene (Ubuntu VM), kjer melSanKel potrdilo naloži sam. `bash install.sh report` tega dnevnika ne vključi.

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
