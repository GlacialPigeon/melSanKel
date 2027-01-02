# melSanKel: načrt za podjetja (veja `feat/business`)

Stanje: 26. 12. 2026. Preizkusi P1 do P3 so uspeli (`dev/experiments/`), G2 in G2a sta končana. Veja `main` se ne spreminja, združitev je samo na izrecen ukaz lastnika.

Cilj: oseba, ki postavlja strežnike malim podjetjem, klonira repozitorij, odgovori na vprašanja in dobi delujoč strežnik z gesli, datotekami, dokumenti, kopijami računalnikov, računi za zaposlene in pravicami. Isto mora ostati uporabno doma. Raspberry Pi je podprta naprava, ni pa merilo za zasnovo.

Pravila: v tem dokumentu ni pravih domen, naslovov, imen in žetonov (repozitorij je javen). Primeri uporabljajo `example.com`. Besedila zaslonov se pred kodo potrdijo v pogovoru (PREJ / POTEM). Fedora in Arch nista del načrta (D16).

## 1. Odločitve

Potrjene 26. 12. 2026:

| # | Odločitev |
|---|-----------|
| B1 | Vloge so `owner`, `it` in `user`. Oseba ima lahko več vlog. Poleg vlog so skupine (oddelki) s pravicami. |
| B2 | Vsaka aplikacija ima svoje račune. Enotne prijave (SSO) ni. |
| B3 | Nextcloud, Paperless-ngx in UrBackup so neobvezni. Izberejo se v čarovniku ali dodajo pozneje. |
| B4 | Vsakega novega člana v Vaultwardenu potrdi `owner` s svojim glavnim geslom. Geslo se ne shrani. |
| B5 | Brez urejanja pisarniških dokumentov v brskalniku v prvi različici. |
| B6 | Naprave v lokalnem omrežju najdejo storitve prek javnega zapisa DNS, ki kaže na lokalni naslov strežnika. Pi-hole kot DNS za vso hišo je možnost, ne pogoj. |
| B7 | Tailscale ni več korak namestitve. Dostop od zunaj je vprašanje v čarovniku (Cloudflare, Tailscale, pozneje) in korak 8, dodaja se z `mlsk access`. |
| B8 | Pravice so v datoteki, ureja jih meni `mlsk people`. Spletna stran za pregled in urejanje pravic je odložena, dokler vse drugo ne deluje. Brala in pisala bo isto datoteko. |
| B9 | Program ureja samo tisto, kar je sam ustvaril. Ročnih dodatkov ne briše. `mlsk people check` pokaže razlike. |
| B10 | 2FA je obvezna za `owner` in `it`, kjer aplikacija to omogoča, za ostale priporočena. |
| B11 | Ob odhodu se računi takoj zaprejo. Podatki ostanejo do izrecnega izbrisa ali prenosa na drugo osebo. |
| B12 | Mapa v skupni rabi samo za skener, privzeto izklopljena. |
| B13 | Hramba kopij Nextclouda in Paperlessa: 7 dnevnih, 4 tedenske, 12 mesečnih. Mesečni preizkus obnove nekaj datotek. |
| B14 | Čarovnik posebej vpraša za disk podatkov in disk kopij računalnikov. Isti disk je opozorilo, ne blokada. |
| B15 | Program ostane angleški. Za jezik Nextclouda ne vpraša, ker ga vsakdo dobi iz svojega brskalnika. Jezike dokumentov v Paperlessu človek vpiše, zraven je povezava na uradni seznam Tesseracta. |
| B16 | Obnovitveni ključ hrani `owner`. |
| B17 | `mlsk handover` izpiše list za predajo stranki, brez gesel. |
| B18 | Cloudflare Tunnel je neobvezen dodatek po namestitvi, objava je po posameznih storitvah. |
| B19 | Objaviti je mogoče samo Nextcloud, Paperless, Vaultwarden in ntfy. Upravljalne strani nikoli. |
| B20 | Zasebni dostop prek aplikacije Cloudflare One je druga možnost poleg Tailscale, če preizkus P5 uspe. |
| B21 | Strežnik, ki kaj objavlja, dobi celo ločeno domeno, ne poddomene (razlog v 3.4). |
| B22 | SFTP je dodaten cilj kopij za napravo na drugi lokaciji. Dostop do te naprave uredi njen lastnik na svoji strani. melSanKel potrebuje samo naslov, vrata, uporabnika, mapo in ključ. Samba ostane za lokalno omrežje in VPN. |
| B23 | Obnova in kopija ene storitve: kopija je vedno popolna, del (vse, podatki, nastavitve) se izbere pri obnovi (razdelek 6). |
| B24 | Ena stvar je v eni datoteki, skupna koda ne vpraša po imenu (razdelek 7a). |
| B25 | Lastna aplikacija (na primer Gitea) je lahko dostopna od zunaj prek domene. Lastnik to vklopi za vsako posebej in pred tem vidi opozorilo. Upravljalne strani melSanKel ostanejo zaprte (dopolni B19). |
| B26 | Seznam oseb in pošta sta neobvezna in se lahko dodata kadarkoli po namestitvi. Pošta ima svojo skupino ukazov `mlsk mail`, sporočila gredo samo osebam s seznama. |
| B27 | Vse, kar zadeva ljudi (račun, pravica, potrditev, odhod, prenos, izbris), ima popolno zgodovino. Ločen dnevnik hrani vse spremembe na strežniku. Oba sta del melSanKel (razdelek 9b). Dodano 27. 12. 2026. |
| B28 | Upravljalnik več strežnikov je ločen projekt in ni del kode melSanKel. Odloženo, tu se ne dela. Bral bo dnevnika iz B27. Dodano 27. 12. 2026. |
| B29 | melSanKel deluje samostojno. Nikoli ne zahteva računa ali plačila, in kar je brezplačno, tako ostane. Dodano 27. 12. 2026. |
| B30 | Pred ločenim projektom za več strežnikov se dokončajo: pokvarjena aplikacija ne ustavi kopije, `mlsk status` z `--json`, napoved polnega diska, podpisane izdaje, poskusna obnova z zagonom storitve. Potrjeno 27. 12. 2026. |
| B31 | Licenca za naprej je PolyForm Shield 1.0.0 z izrecnim dovoljenjem za plačano namestitev in vzdrževanje pri strankah. Prejšnje objave ostanejo pod MIT. Ali bo izdaja prevedena in zapakirana (na primer Nuitka v paketu za Debian), se odloči po intenzivnem testiranju. |
| B32 | Izdaje so podpisani paketi `.deb` z naslova na lastni domeni, zato se lahko mesto datotek pozneje zamenja, ne da bi to stranke opazile. Podpis pokriva tudi podpisane izdaje. Stran ne teče na domačem strežniku. Posodobitve ostanejo ročne, z enim ukazom. Repo ostane na GitHubu javen do konca testov na napravah, nato je zaprt in služi samo za teste, kopija kode je v Gitei doma. Paket mora biti za uporabnika enak, naj bo v njem Python ali prevedena koda, zato odločitev o Nuitki (B31) počaka. Potrjeno 28. 12. 2026. |
| B33 | Nameserver v Tailscale (Split DNS) ostane potreben samo, kadar javni DNS ne vodi na strežnik. Korak 8 pove, da ni potreben, navodila za omrežja, ki skrivajo zasebne naslove, izpiše `mlsk access dns`. Dodano 28. 12. 2026. |
| B34 | Debian VM začne z lastno domeno in Cloudflare. Krog z DuckDNS in Tailscale na njem odpade, ker ga je v celoti opravil Raspberry Pi. Potrjeno 29. 12. 2026. |
| B35 | Glavni račun storitev je `mlsk-admin` (kjer je potreben e-naslov, `mlsk-admin@DOMENA`), ne ime uporabnika sistema; uporabnik za SSH in lastnik datotek se ne spremeni. Ustvarjena gesla imajo 24 znakov, skener 12 lahko berljivih. Velja za nove namestitve, obnova ohrani imena in gesla iz kopije. Nadomesti `USER@DOMAIN`. Potrjeno 30. 12. 2026. |
| B36 | Program ne navaja cen, paketov in pogojev drugih podjetij, ker se spremenijo in bi bile informacije napačne; za to je odgovoren uporabnik. Nadomesti zahtevo, da program pove, za kaj velja brezplačni paket Tailscale. Lastnik, 30. 12. 2026. |
| B37 | Pošta ima tri enakovredne poti: predal podjetja na njegovi glavni domeni (`Another provider`), pošiljanje z domene strežnika in Gmail za dom ali majhno ekipo. Strežnik ima lahko svojo domeno (`domena1.si`), pošta pa ostane na glavni (`domena.si`); urejenih predalov podjetja se program ne dotika. Lastnik, 30. 12. 2026. |
| B38 | Prijave strežnika vidi samo `owner`, v zbirki `Server`. Oseba `it` vidi samo svoje prijave in tisto, kar `owner` namenoma deli, in ne more delovati v imenu druge osebe: v Nextcloud je navaden uporabnik, v Paperless ureja samo polja in poti shranjevanja. Orodja za upravljanje za zdaj nimajo osebnih računov. Spremeni stolpec `it` v razdelku 2, koda sledi po obnovi na Debian VM. Lastnik, 30. 12. 2026. |
| B39 | Strežnik je za podjetje, zato po odhodu osebi ne ostane niti osebni trezor. `mlsk people remove` račun zaklene, `mlsk people delete` ga trajno izbriše. Lastnik, 30. 12. 2026. |
| B40 | `owner` v Nextcloud vidi mape vseh skupin, a jih ne spreminja; za delo v mapi ga dodaš v skupino. Osebnih datotek ne vidi. `mlsk people` to pove ob novi skupini. Lastnik, 30. 12. 2026. |
| B41 | Domena je samo za strežnik (priporočeno) ali pa jo podjetje že uporablja za spletno stran ali pošto. V drugem primeru melSanKel doda samo imena svojih storitev in vsega drugega ne spremeni (`src/shared_domain.py`). Mailpit ima `mailpit.DOMENA`. Lastnik, 31. 12. 2026. Ali je v taki domeni Vaultwarden odprt navzven, odloči strogo uporabnik: program pove, da brskalniki njegovo prijavno stran včasih označijo kot nevarno in da opozorilo lahko dobi tudi spletna stran podjetja, privzete izbire in priporočila ni (lastnik, 1. 1. 2027). |
| B42 | **Vloga `it` dobi izbrane storitve jedra** (potrjeno 31. 12. 2026, dopolni B38). Pri osebi z vlogo `it` program vpraša `Which services may NAME manage?`: Pi-hole, Beszel, Uptime Kuma, UrBackup (opozorilo: obnovi datoteke vsakega računalnika), Nginx Proxy Manager (opozorilo: vsak naslov lahko pelje drugam), What's Up Docker (opozorilo: nadzira cel strežnik), vse ali nič. Privzeto nič. Vsaka oseba svojo izbiro. Dobi skupno prijavo v Vaultwarden samo za izbrane storitve; drugih ne vidi. Nikoli v ponudbi: administrator v Vaultwarden, Nextcloud in Paperless ter Mailpit, ker bi tam videl podatke ali pošto drugih. Ko odide ali izgubi storitev, geslo še pozna: program ga zamenja ali vsaj izpiše, katera je treba zamenjati. Enako v `mlsk people edit` in pri uvozu iz CSV. Gradi se po krogu testov na Debian VM, pred 1.0 Dopolnjeno 31. 12. 2026 (potrdil lastnik): opis v meniju `Looks after the services that you choose. Does not see the files, documents and passwords of others.`; izbira ima tudi `All of them` in `None of them`, prazen odgovor ne velja, pri spremembi piše `Now: Pi-hole, Beszel`. Ko oseba odide ali izgubi storitev: `NAME knew the passwords of ...`, `[1] Change them now (recommended)`, `[2] I will do it myself`. Vrstni red: oseba izgubi dostop, geslo se zamenja v storitvi in povsod, kjer ga uporablja melSanKel, nato se posodobi en skupni vnos v Vaultwarden, zato ga upravičeni vidijo takoj. **Poenostavljeno 31. 12. 2026 zvečer (velja namesto vprašanja `Change them now`):** v 1.0 program ob odhodu ali izgubi storitve izpiše, katera gesla je oseba poznala, in opomni, da se njena naprava odstrani iz Tailscale. Samodejno zamenja samo gesla, pri katerih bi ročna menjava pokvarila povezave melSanKel; to se preveri za vsako storitev posebej **Izbira storitev je v kodi 1. 1. 2027** (`manages` v `people.yaml`, zbirka `service-SLUG`), P15 uspel na obeh arhitekturah. Pregled kode: melSanKel sam uporablja geslo vseh šestih storitev iz `.env`, zato bi ročna menjava povsod nekaj pokvarila; samodejna menjava čaka na potrditev lastnika Samodejna menjava za vseh šest in ukaz `mlsk password change SERVICE` (potrdil lastnik 1. 1. 2027) sta v kodi, preizkus P17 Pred zamenjavo se skrbnik prijavi v Vaultwarden, da so nova gesla takoj tudi tam; če to ne gre, izbere, ali jih vseeno zamenja. Dokler niso shranjena, na to spomnijo `mlsk status`, `mlsk selftest` in po eni uri obvestilo (lastnik, 1. 1. 2027, 130). |
| B43 | **Kaj je `owner`** (potrjeno 31. 12. 2026). Človek, ki vodi podjetje: vidi vse skupne dokumente, mape in gesla in dobi vse prijave strežnika (zbirka `Server`), torej je superadmin storitev, ne pa strežnika (SSH). `mlsk-admin` je tehnični račun programa, ne oseba. Opis v meniju: `Runs the company. Sees everything that is shared and gets all logins of this server.` `mlsk people apply` nove lastnike pokaže posebej (`! New owner: NAME`, `An owner sees every shared document and password, and all logins of this server.`, `[1] Yes, make this person an owner`, `[2] Cancel`), pred vsako spremembo; velja tudi za `edit` in CSV. Vsak nov `owner` sproži obvestilo na Telegram in ntfy. Navodila priporočajo dva lastnika. Gradi se skupaj z B42 Potrditev pokaže tudi e-naslov in vrstico `Owners now: ...` (31. 12. 2026). Obvestilo: `New owner on SERVER`, `NAME, EMAIL, added by USER.`, `Not expected? Check it on the server: mlsk people`. **V kodi 31. 12. 2026**, na napravi še ni preizkušeno; vpraša tudi pri prvem lastniku. Izvedba je zdaj v `src/accounts_work.py` brez vprašanj in izpisov, načrt sprememb pa se da prebrati kot podatek (`Plan.as_data`, B49) |
| B44 | **Vloga `guest` je črtana** (lastnik, 31. 12. 2026; prej potrjena isti dan). Nextcloud zunanje sodelavce pokrije sam z deljeno mapo in povezavo. melSanKel nastavi samo, da povezava navzven vedno zahteva geslo in privzeto poteče po 30 dneh, zaposleni datum lahko spremeni. Kopiranja in pošiljanja datotek melSanKel ne preprečuje: kdor potrebuje to, uporablja zaprt sistem. Cilj so ločene skupine, da nekdo ne spremeni ali izbriše tujega. Opis za README **V kodi, P15 na obeh arhitekturah 1. 1. 2027:** povezava brez gesla je zavrnjena, privzeti konec je čez 30 dni. |
| B45 | **Varna prijava SSH** je del jedra in pride pred 1.0 (lastnik, 31. 12. 2026). Opis in pogoji so v razdelku 9 |
| B46 | **Paperless, deljenje in meniji** (lastnik, 31. 12. 2026). Dokument se s skupino deli z oznako z imenom skupine; za izjeme ostane `Permissions`. Zato vsi vidijo imena oseb in skupin, in s tem tudi meni `Users & Groups`, samo za branje: Paperless ima za oboje isto pravico. Skrivanje menija s posegom v Paperless je zavrnjeno, ker bi se ob posodobitvah kvarilo. `Workflows` se `user` in `it` ne pokaže. Vsak shrani svoje nastavitve vmesnika. Odstranjena oznaka dostopa sama ne vzame. Za README: `Paperless shows the page Users & Groups to everybody, because sharing needs the same permission. Only owners can change something there.` |
| B47 | **Oddelki in projekti** (lastnik, 31. 12. 2026). Oddelek je skupina, ki jo naredi skrbnik z `mlsk people`. Projekt naredi vsak zaposleni sam v Nextcloud: naredi mapo in jo deli s sodelavci, tudi iz drugih oddelkov, ali s povezavo navzven. Za to ni potreben skrbnik. Posebna pravica vodje skupine je zato črtana (prej predlagana isti dan). V P15 preveri, ali sodelavci deljeno mapo vidijo tudi po odhodu tistega, ki jo je naredil (`mlsk people delete` s predajo). Za README: oddelke naredi skrbnik, projekte vsak sam z deljeno mapo. Pravica skupine pri datotekah je zato privzeto in priporočeno `Look, change and share`, z razlago `Its people can invite others to a folder, also from other groups.` (potrjeno 31. 12. 2026); gesla in dokumenti ostanejo, kot so. P15 preveri tudi podmapo skupine, deljeno z nekom iz druge skupine P15 1. 1. 2027 (Nextcloud 35): mapa in podmapa skupine, deljeni z osebo iz druge skupine, delata in ta vidi samo njiju; po predaji (`delete`) delata naprej. **Najdeno:** med `remove` in `delete` sodelavcem izgineta, ker Nextcloud skrije deljenja izklopljenega računa (`files_sharing hide_disabled_user_shares`, privzeto `yes`). Po predaji spet veljajo tudi povezave navzven, ki jih je naredila odstranjena oseba; predlog lastniku: `no` in izbris njenih povezav navzven ob odhodu Potrjeno 1. 1. 2027 in v kodi: deljeno ostane vidno (`no`), `remove` pa izbriše povezave navzven, ki jih je naredila oseba, in izpiše, koliko jih je bilo Omejitev Nextcloud 35 (P15, 1. 1. 2027): povezava navzven, ki jo je do iste mape naredil sodelavec, po predaji datotek neha delati (401) in jo mora narediti znova; vzrok v Nextcloud ni raziskan. Za README |
| B48 | **Skupine in lastne aplikacije, dopolnitve** (potrdil lastnik, 31. 12. 2026, pred 1.0). (1) V mapi `Company` vsi gledajo, dodajajo, spreminjajo in delijo, brišejo pa samo lastniki; zdaj lahko vsak izbriše vse. Preveri, ali Nextcloud brez pravice brisanja dovoli tudi preimenovanje in premikanje, in povej lastniku. (2) Seznam gesel, ki jih je oseba poznala, se izpiše tudi, ko zapusti skupino, ne samo ob odhodu iz podjetja. (3) Nova izbira `Rename a group`, ki ohrani mapo, dokumente in gesla. (4) Ob odstranitvi skupine: `The folder NAME stays in Nextcloud. Only owners can open it.` (5) Ob odhodu osebe opomnik za lastne aplikacije: `These applications have their own accounts. Remove NAME there too, if he has one:` (besedilo brez spola) in seznam z naslovi. Za README: skupno delo sodi v mapo oddelka, ker do osebne mape odsotnega sodelavca ne more nihče P15 1. 1. 2027, mapa `Company` brez brisanja: dodajanje, spreminjanje in preimenovanje delajo, premik v podmapo, premik ven in brisanje so zavrnjeni; čaka na odločitev lastnika Lastnik je 1. 1. 2027 izbral, da ostane tako: v `Company` pospravljajo in brišejo samo lastniki Točke 2 do 5 so v kodi 1. 1. 2027. Besedilo o geslih (potrjeno 1. 1. 2027): `NAME is not in GROUP any more, but may still remember its shared passwords.`, `Change them on the websites where they are used, then in Vaultwarden:`; enako ob odhodu (`NAME may still remember these shared passwords.`) in ko kdo ni več `owner` ali `it`. Skupina se v storitvah vodi pod prvim imenom (`was` v `people.yaml`), zato preimenovanje ne spremeni nobenega računa |
| B49 | **Pripravljenost na mPanel** (lastnik, 31. 12. 2026): melSanKel se gradi tako, da mPanel pozneje ne zahteva nove različice programa. Pravila za novo kodo: (1) kar program naredi, je ločeno od vprašanj in izpisov v `src/cli/`, da isto delo lahko sproži drug program; (2) kar se spremeni, se da najprej prebrati kot podatek (načrt sprememb), šele nato izvede; (3) stanje, seznami in zgodovina imajo `--json` s številko različice; (4) osebe in skupine imajo stalen `id`, ime ni ključ; (5) nič ne predpostavlja enega samega strežnika; (6) vsaka sprememba je v zgodovini z imenom tistega, ki jo je naredil. Vmesnik za oddaljeno upravljanje se zdaj ne gradi. Ločen projekt ostane (B28), melSanKel dela tudi brez njega |
| B50 | **Diske pripravi uporabnik** (lastnik, 2. 1. 2027). melSanKel ne formatira, ne deli in ne priklaplja diskov in ne piše v `/etc/fstab`. Disk je pripravljen, ko je ext4, priklopljen v mapi pod `/mnt` ali `/media` in zapisan v `/etc/fstab` (najbolje z `nofail`). En seznam (`host_storage.pick`) je za podatke storitev, UrBackup in kopije strežnika: pokaže prostor, kaj je že na disku in pri nepripravljenem disku točno, kaj manjka; disk se lahko pripravi v drugem oknu in preveri znova. Ponovnega zagona zaradi diska ni več. Nadomesti pripravo diska v namestitvi (2.5 v `pre-release-plan.md`, `confirm_erase`). Odprto pred 1.0: `bash install.sh restore` zavrne kopijo strežnika, ki je imel podatke na ločenem disku. |

## 2. Vloge in pravice

| Storitev | `owner` | `it` | `user` |
|---|---|---|---|
| Vaultwarden | lastnik organizacije, zbirka `Server` | svoj trezor, skupne zbirke, zbirke skupin, zbirka IT | svoj trezor, skupne zbirke, zbirke skupin |
| Nextcloud | `Company`, `Management`, mape skupin samo za ogled | svoje datoteke, mape skupin | svoje datoteke, mape skupin |
| Paperless | vsi dokumenti | svoji dokumenti, dokumenti skupin, polja in poti shranjevanja | svoji dokumenti, dokumenti skupin |
| UrBackup | da | ne | obnova svojega računalnika prek odjemalca, brez spletnega računa |
| Pi-hole, NPM, Kuma, WUD, Beszel, Mailpit | da | ne | ne |
| Strežnik in `mlsk` | da | ne | ne |

Omejitev, ki jo mora stranka poznati: kdor ima `root`, lahko pride do datotek v Nextcloudu in Paperlessu. Vsebina trezorjev v Vaultwardenu je šifrirana in je tudi `it` ne more prebrati.

Stopnje pravic skupin in kaj pomenijo:

| Stopnja | Nextcloud (skupna mapa) | Paperless | Vaultwarden (zbirka) |
|---|---|---|---|
| `none` | ni dostopa | ni dostopa | ni dostopa |
| `view` | branje | ogled | ogled, tudi gesla |
| `edit` | branje, pisanje, brisanje | ogled in urejanje | urejanje |
| `manage` | kot `edit` in deljenje | kot `edit` | upravljanje zbirke |

Datoteka je `_lab/people.yaml` v mapi podatkov (0600, v varnostni kopiji, nikoli v repozitoriju, brez gesel). Eno osebo se doda v meniju, več oseb naenkrat v datoteki z `mlsk people edit`, ki pred shranjevanjem pove vse napake:

```yaml
version: 1
groups:
  accounting:
    files: edit
    documents: edit
    passwords: view
people:
  - name: Ana Example
    email: ana@example.com
    roles: [user]
    groups: [accounting]
```

- Identiteta osebe je stalen `id`, ki ga doda program. Sprememba imena ali e-pošte ne ustvari nove osebe.
- Neznan ključ, neznana skupina, podvojen naslov ali datoteka brez osebe `owner` je napaka pred vsako spremembo.
- Preslikava stopenj je v podatkih posamezne storitve (`src/services/*.py`, nov neobvezen del `Accounts`; Vaultwarden je v `src/vault_people.py`, ker ga lahko odpre samo oseba z glavnim geslom), ne v skupni kodi. Nova storitev z računi je še vedno ena datoteka (D8).

### Ukazi

| Ukaz | Kaj naredi |
|---|---|
| `mlsk people` | meni: osebe, skupine, pravice |
| `mlsk people edit` | ves seznam v urejevalniku besedila, za veliko oseb naenkrat |
| `mlsk people import FILE` | doda veliko oseb naenkrat iz CSV, na primer iz Excela |
| `mlsk people apply` | pokaže razlike, po potrditvi jih izvede; ponovljivo |
| `mlsk people confirm` | potrdi člane, ki so sprejeli vabilo |
| `mlsk people remove NAME` | zapre dostope in izpiše gesla, ki jih je treba zamenjati |
| `mlsk people delete NAME` | po odhodu: vpraša, ali podatke dobi druga oseba ali se izbrišejo |

### Pot nove osebe

1. `apply` ustvari račune v izbranih aplikacijah z naključnimi gesli.
2. Gesla shrani v osebno zbirko te osebe v organizaciji Vaultwarden. Zato `apply` enkrat vpraša za glavno geslo lastnika organizacije.
3. Oseba dobi vabilo in si sama izbere glavno geslo.
4. Program zazna sprejeto vabilo in obvesti `it`.
5. `owner` zažene ali potrdi `confirm`. Šele takrat oseba vidi zbirke.

- Organizacijo v Vaultwardenu `owner` ustvari enkrat ročno v brskalniku. Program preveri, da obstaja.
- `owner` organizacije lahko vidi začetna gesla aplikacij. Osebnega trezorja osebe ne vidi.
- Brez prave pošte vabilo ostane v Mailpitu. Program izpiše, kje ga `it` najde in kako ga preda.
- Napaka pri eni osebi ali aplikaciji ne ustavi ostalih. Ponovni `apply` nadaljuje.

### Odhod

Vrstni red: Nextcloud (račun onemogočen, seje zaprte), Paperless (račun neaktiven, žeton izbrisan), Vaultwarden (odvzet dostop do organizacije), UrBackup (računalnik ostane, kopije ostanejo). `remove` zaklene tudi račun v Vaultwarden z osebnim trezorjem in odjavi naprave, `delete` ga trajno izbriše (B39). Izpis našteje skupna gesla, do katerih je imela dostop, ker jih morda pozna.

## 3. Omrežje in dostop

### 3.1 Trije načini

| Način | Za koga | Kaj potrebuje | Privzeto |
|---|---|---|---|
| Lokalno omrežje | vsi v hiši ali pisarni | nič na napravah | da |
| Zasebno od zunaj | `it`, zaposleni na poti | aplikacija na napravi (Tailscale, po B20 tudi Cloudflare One) | ne |
| Objavljeno | zaposleni in stranke, brez aplikacije | domena v Cloudflare in Tunnel | ne |

Vrata na usmerjevalniku se ne odpirajo v nobenem načinu.

### 3.2 Lokalno: zapis DNS

- Ponudnik Cloudflare ustvari `*.DOMAIN` in `DOMAIN` (tip A, samo DNS, brez posrednika) na lokalni naslov strežnika.
- Program spreminja samo zapise, ki jih je ustvaril (oznaka v opombi zapisa in vpis v dnevnik sprememb). Če zapis že obstaja in ni njegov, se ustavi in pove. `uninstall` odstrani samo svoje.
- Nekateri usmerjevalniki zavrnejo javna imena, ki kažejo na zasebni naslov (DNS rebind). Program primerja odgovor javnega strežnika DNS in odgovor usmerjevalnika ter pove, katero domeno dodati med izjeme. Druga pot je Pi-hole kot DNS.
- Ob spremembi naslova strežnika se zapis popravi z `mlsk repair dns`.
- DuckDNS: preveriti, ali sprejme zasebni naslov (P4). Če ne, ostane pot prek Pi-hole.
- Slabost: lokalni naslov je javno viden. Brez interneta imena delujejo samo prek Pi-hole.

### 3.3 Objavljeno: Cloudflare Tunnel (B18, B19)

Kako deluje: vsebnik `cloudflared` sam odpre odhodno povezavo do Cloudflare. Vhodnih vrat in javnega naslova ne potrebuje, zato deluje tudi za CGNAT.

| Storitev | Objava | Razlog |
|---|---|---|
| Nextcloud | da, na izbiro | delo od zunaj, deljenje s strankami |
| Paperless | da, na izbiro, z opozorilom | občutljivi dokumenti |
| Vaultwarden | da, na izbiro, z opozorilom | telefoni brez VPN |
| ntfy | da, na izbiro | obvestila zunaj hiše ali pisarne; prijava je obvezna, teme niso javne |
| NPM, Pi-hole, Kuma, WUD, Beszel, Mailpit, Homepage, UrBackup, SSH | nikoli | upravljanje ali brez prijave |

Narejeno 26. 12. 2026: korak 8 in `mlsk access` (`src/access_ways/cloudflare.py`, `src/services/cloudflared.py`). Storitev, ki se sme objaviti, ima v svoji datoteki `FROM_OUTSIDE`. Izbira v `mlsk access` se lahko ponovi, kar ni več izbrano, se zapre. Popoln izklop je v `mlsk access`. Preizkus P7 (hitri tunel brez računa) je potrdil pot do NPM, pravi naslov obiskovalca in stanje zdravja; pravi račun, žeton in zapise potrdi naprava.

Zasnova:
- `cloudflared` kaže na NPM prek HTTPS z imenom storitve kot `originServerName`. Preverjanje certifikata ostane vklopljeno, NPM ostane edini vhod.
- Vsaka objavljena storitev dobi svoj točen zapis CNAME. Točen zapis ima prednost pred `*.DOMAIN`. Vse ostalo v tunelu konča s 404.
- Pravi naslov obiskovalca: NPM in storitve morajo upoštevati glavo Cloudflare samo od vsebnika `cloudflared`. Sicer imajo vsi obiskovalci isti naslov in zaščita pred ugibanjem gesel zaklene vse hkrati.
- Pred objavo Nextclouda in Paperlessa morata imeti `owner` in `it` vklopljeno 2FA. Registracija v Vaultwardenu mora biti zaprta.
- Žeton za tunel je ločen od žetona za certifikat (Account: Cloudflare Tunnel Edit; Zone: DNS Edit). NPM hrani samo žeton za DNS.
- Nadzor: `mlsk watch` in `selftest` preverita povezavo tunela, Kuma objavljeni naslov.

Omejitve, ki jih program pove pred vklopom:
- TLS se konča pri Cloudflare. Cloudflare tehnično lahko vidi promet objavljenih storitev, tudi datoteke iz Nextclouda. Vsebina trezorja je šifrirana že v odjemalcu.
- Ena zahteva je pri brezplačnem paketu največ 100 MB. Nextcloudovi odjemalci datoteke razdelijo, velikost dela se nastavi pod to mejo. Drugi odjemalci WebDAV in javne povezave za nalaganje večjih datotek so lahko omejeni.
- Zahteva sme trajati omejen čas (po poročilih uporabnikov okoli 100 s), kar lahko prekine sestavljanje zelo velikih datotek.
- Pogoji za CDN omejujejo video in nesorazmeren delež velikih datotek. Tunnel ni za medijski strežnik ali varnostne kopije.
- V lokalnem omrežju brez Pi-hole gre promet objavljene storitve prek interneta. S Pi-hole gre neposredno.

### 3.4 Izbira domene (B21)

- Brezplačni certifikat Cloudflare pokrije `example.com` in `vault.example.com`, ne pa `vault.lab.example.com`. Globlja imena zahtevajo plačljiv dodatek.
- Zato: strežnik, ki bo kaj objavljal, dobi celo domeno. Poddomena je dovoljena, `mlsk tunnel publish` pa jo zavrne z razlago.
- Podjetje z obstoječo stranjo in pošto naj za strežnik kupi ločeno domeno. Obstoječa ostane, kjer je. Pi-hole namreč odgovarja za celotno domeno strežnika in bi prekril njihovo stran.
- Testne naprave: ena uporablja celo domeno (z objavo), druge poddomene (brez objave).

### 3.4a Povsem lokalno, brez ponudnika domene (potrjeno 26. 12. 2026, narejeno)

Preizkus P6 je uspel na AMD64 in ARM64.

- Domena je oblike `NAME.home.arpa` (rezervirana za domača omrežja), storitve `vault.NAME.home.arpa`. Ni registracije, žetona in stroška.
- Program naredi lastnega izdajatelja certifikatov, ki velja samo za to domeno (name constraints). Tudi če bi mu kdo ukradel ključ, z njim ne more ponarediti drugih strani. Ključ je samo na strežniku in v šifrirani kopiji.
- NPM dobi certifikat kot naložen (`provider: other`). Podaljša ga program sam; po menjavi je potreben ponoven zagon nginxa.
- Izdajatelja je treba namestiti na vsako napravo. Prenese ga z `http://NASLOV/certificate`. Kateri programi na telefonu mu zaupajo, potrdi naprava. Navodila po napravah in v `phones` še manjkajo (besedila).
- Imena pozna samo Pi-hole, zato morajo naprave uporabljati strežnik kot DNS (v usmerjevalniku ali na vsaki napravi). To je pogoj in nima obvoza. Korak 5 preveri, ali ga usmerjevalnik daje napravam.
- Uptime Kuma, WUD, `bw` in preverjanja dobijo izdajatelja z nastavitvijo (`NODE_EXTRA_CA_CERTS`, `cafile`).
- Dostopa od zunaj prek Cloudflare ni. Domene pozneje ni mogoče zamenjati brez nove namestitve.

### 3.5 Zasebno od zunaj

- Tailscale: korak 8 ali pozneje `mlsk access`. Brezplačni paket je samo za nekomercialno rabo, program to pove. Koraki, telefoni, `watch`, `selftest`, obnova in odstranitev morajo delovati brez njega.
- Cilj kopij na naslovu Tailscale je mogoče dodati šele po vklopu.
- Cloudflare One (B20): isti tunel dobi še pot do naslova strežnika (/32). Naprave imajo aplikacijo in se prijavijo z e-pošto. Do 50 uporabnikov brezplačno, ob prijavi pa zahteva plačilne podatke. Promet ni omejen na 100 MB na zahtevo in TLS ostane do strežnika, če pregled TLS ni vklopljen. Zasebna omrežja so v odjemalcu privzeto izključena, zato je treba spremeniti nastavitev poti. Pravilo na začetku zavrne vse razen strežnika.

## 4. Pošta

- Storitve še naprej pošiljajo v Mailpit. Ta kopijo obdrži in posreduje samo sporočila za naslove iz `people.yaml` (`MP_SMTP_RELAY_MATCHING`). Izraz se ustvari iz datoteke, znaki so ubežani.
- `sudo mlsk mail on` vpraša za strežnik, vrata, uporabnika, geslo in naslov pošiljatelja. Pošlje preizkus neposredno ponudniku in šele po potrditvi osebe shrani. Povezava je vedno šifrirana.
- Ob spremembi seznama oseb se prejemniki v Mailpitu popravijo sami.
- Napake ponudnika storitev ne izve (P8): Mailpit bi ob vračanju napake kopijo zavrgel. Zato jo v dnevniku poišče `mlsk watch` in pošlje obvestilo.
- Storitev, ki pošilja pošto, ima v svoji datoteki `MAIL_SENDER`. Nove storitve (Paperless, Nextcloud) ga morajo ob dodajanju prevzeti od Mailpita.
- Ponudnik je poljuben: strežnik podjetja, Microsoft, Google ali Brevo.
- Mailpit pri samodejnem posredovanju ne spremeni pošiljatelja (`override-from` velja samo za ročno pošiljanje). Naslov pošiljatelja morajo zato uporabljati že storitve, ponudnik pa ga mora dovoliti. Preizkušeno s Postfixom (P8).
- Dohodna pošta ni del programa. Lastnega poštnega strežnika ni.
- Mailpit nima ločenih predalov, zato je dostop samo za `it`.

## 5. Storitve

### 5.1 Nextcloud

Izvedeno (G7), kar je drugače ali natančneje kot v osnutku spodaj:

- Vse nastavitve so v `html/config/melsankel.config.php`, zato privzetih datotek uradne slike ni.
- Skupine `everybody` in `owners` imata mapi `Company` in `Management`. Skupina s seznama z imenom `admin` dobi v Nextcloudu drugo ime, sicer bi njeni člani upravljali Nextcloud.
- Mape in skupine se samo dodajajo, tudi ob `mlsk people`. Osebe vanje vključi točka G8.
- Nadgradnja (`src/nextcloud_upgrade.py`): program, nastavitve, dodatki in baza se odložijo kot prava kopija, datoteke ljudi kot trde povezave, ki ne porabijo prostora. Če nova različica ali dodatek za skupne mape ne deluje, se vse vrne.
- Največji kos pri nalaganju je 50 MB, zaradi omejitve pri Cloudflare.
- Kopija je hladna, kot pri Paperlessu, zato izpis baze ni potreben.


- Vsebniki: uradna slika `nextcloud` (apache), PostgreSQL, Redis, cron. Ne AIO, ker zahteva Docker socket in sam upravlja vsebnike.
- Podatki: baza, `config`, `custom_apps`, datoteke. Datoteke gredo na izbrani disk podatkov.
- Nastavitev po zagonu prek `occ`: zaupana domena, posrednik, jezik, cron, pošta, manjkajoči indeksi, Team folders.
- Skupni mapi `Company` (vsi) in `Management` (`owner`), po ena mapa na skupino.
- Posodobitve: WUD ponudi samo različice znotraj iste glavne. `mlsk nextcloud upgrade` gre za eno glavno različico naprej, prej naredi kopijo, potem preveri `occ status`.
- Obvestila: ne deluje, spet deluje, nova različica, malo prostora, neuspela posodobitev, cron ne teče.
- Možne napake: obtičal način vzdrževanja, poln disk, baza ne vstane, napačen naslov posrednika.

### 5.2 Paperless-ngx

Izvedeno (G6), kar je drugače ali natančneje kot v osnutku spodaj:

- Izbira je v `config.toml` pod `[extras]`, ukaza sta `mlsk extra` in `mlsk scanner`. Storitev je navadna datoteka v `src/services/` z imenom `EXTRA`.
- Jezikovne datoteke, ki jih slika nima (slovenščina, hrvaščina), se prenesejo enkrat in ostanejo na strežniku. Paperless bi jih sicer prenašal ob vsaki izdelavi vsebnika in se brez interneta ne bi zagnal (P10).
- Tika ostane na različici 3 in PostgreSQL na 18. S Tiko 4 pisarniške datoteke ne delujejo (P10).
- Poraba: okoli 1 GB pomnilnika in 6 GB prostora za programe.
- Skener ima eno geslo in lahko mapo tudi bere, ker mnogi skenerji sicer ne delujejo. Paperless datoteko po nekaj sekundah odstrani iz mape.
- Kopija (`src/backup_changes.py`): cela mapa storitve gre v shrambo `restic` na vsak cilj posebej, najprej med delovanjem, nato po ustavitvi samo še zadnje spremembe. Arhiv vsebuje samo nastavitve in geslo shrambe. Oznaka kopije je čas arhiva.
- Tedensko preverjanje prebere shrambo in 2 % vsebine. To nadomešča mesečni preizkus iz B13.
- Obnova ene take storitve ne potrebuje obnovitvenega ključa in izbira med vsemi shranjenimi kopijami.


- Vsebniki: `paperless-ngx`, PostgreSQL, Redis, Gotenberg in Tika za pisarniške datoteke in pošto.
- Dokument brez lastnika vidijo vsi uporabniki. Zato program ustvari delovni tok, ki vsakemu uvozu določi lastnika ali skupino. Brez ujemanja dobi lastnika `owner`.
- Vhodne mape po skupinah: `consume/<group>`.
- Tehnični skrbniški račun je last programa, geslo je v zbirki `Server`, ki jo vidi samo `owner`.
- Skener (B12): `mlsk scanner on` zažene Sambo z eno mapo na skupino, samo pisanje, lastno geslo, samo lokalno omrežje.
- Obvestila: ne deluje, nova različica, uvoz ni uspel, datoteka stoji v vhodni mapi več kot eno uro.
- Program ne trdi, da je to potrjen elektronski arhiv. Izvirnike hrani stranka po svojih predpisih.

### 5.3 UrBackup

Izvedeno (G8), kar je drugače ali natančneje kot v osnutku spodaj:

- `src/services/urbackup.py`, `src/urbackup_api.py` in `src/cli/computer.py` (`mlsk computer [add|remove]`).
- Kopije so v mapi `melsankel-computers` na svojem disku ali v `/opt/stacks/computer-backups`. Nikoli niso v mapi storitve, ker obnova strežnika to mapo zamenja.
- Brez svojega diska se storitev ne zažene, da ne bi polnila diska strežnika.
- Privzeto se kopira `C:\Users`. Na svojem disku tudi slika diska C, na disku strežnika ne.
- Naslov s programom za računalnik vsebuje njegov ključ. `mlsk computer add` z istim imenom izda nov ključ.
- Pri odstranitvi z ohranjenimi kopijami računalnik dobi ključ, ki ga ne pozna. Izbrisane kopije UrBackup odstrani ponoči.
- Prva kopija se začne nekaj minut po prijavi računalnika. Po prekinitvi se računalnik javi v približno desetih minutah.
- Odprto za veliki preizkus: Windows, obnova datotek in slike, prenos programa prek NPM.


- Uradna slika `uroni/urbackup-server`, internetni način na vratih 55415, brez `network_mode: host`. Lokalni način ni šifriran in se ne uporablja.
- Spletna stran prek NPM. Geslo skrbnika se nastavi takoj ob prvem zagonu, ker je stran brez njega odprta vsem.
- `mlsk computer add NAME` pripravi račun računalnika in pove, kje je namestitveni program zanj.
- Kopije računalnikov gredo na svoj disk (B14), datotečni sistem mora podpirati trde povezave. V nočno kopijo gre samo baza in nastavitve, program to jasno pove.
- Obvestila: ne deluje, nova različica, računalnik 3 dni brez kopije, malo prostora.

## 6. Varnostna kopija

- Jedro in manjše aplikacije ostanejo v sedanjem arhivu `.tar.gz.age`.
- Nextcloud in Paperless gresta v shrambo `restic`: na lokalni cilj in prek `rclone` na Sambo (ne prek priklopljene mape CIFS).
- Če diska za lokalne kopije ni, je poln, je dosežena omejitev prostora ali vanj ni mogoče pisati, se arhiv naredi v `_lab/staging`, prenese na druge cilje in izbriše. Brez drugega cilja ali brez prostora se kopija ustavi, preden se ustavi katera storitev.
- Aplikacija, Nextcloud, Paperless ali UrBackup, ki je ni mogoče kopirati, ostane zunaj kopije z navedenim razlogom, drugo se shrani (`src/backup_plan.py`, `backup_sequence.py`). Zadnja kopija, v kateri je še bila, se ne izbriše (`_lab/backup-holds.json`). Del arhiva, ki med kopiranjem odpove, dobi oznako in ob obnovi ne šteje. Aplikacija, ki se po kopiranju ne zažene, kopije ne razveljavi; po drugi taki se preostale ne ustavljajo več. Osnovna storitev, ki je ni mogoče kopirati, kopijo ustavi. Potrjeno 27. 12. 2026.
- Ena okvara ne sme ustaviti tega, kar z njo nima zveze (pregled 27. 12. 2026, `dev/tests/test_one_failure.py`): cilji kopij, vrnitev po neuspeli obnovi, zagon po izpadu elektrike, deli rednega pregleda, storitve ob spremembi pošte. Koda, ki dela z več stvarmi, lovi `backup_manager.FAILS` pri vsaki posebej.
- Cilj SFTP (B22) je nova datoteka v `src/backup_targets/`. Velja za arhiv jedra in za `restic`. Ključ SSH ustvari program, javni del izpiše za skrbnika druge naprave. Ključ strežnika se ob prvi povezavi pokaže in potrdi, ob spremembi se kopija ustavi. Gesla ni.
- Geslo shrambe je v arhivu jedra. Obnovitveni ključ ostane eden.
- Potek za eno aplikacijo: način vzdrževanja ali ustavitev, izvoz baze, posnetek baze in datotek skupaj, vrnitev. Napaka aplikacijo vedno vrne v delovanje.
- Prva kopija lahko traja dolgo. Pred začetkom se izpiše velikost, izpad je samo med posnetkom.
- `restic check` tedensko, obnova nekaj datotek in primerjava mesečno.
- Obnova na čistem sistemu: najprej arhiv jedra, nato `restic`. Obnova ene aplikacije: `mlsk backup restore APP`.
- `mlsk backup rotate-key` mora zamenjati tudi geslo shrambe.

### Obnova in kopija ene storitve (B23)

Zahteva lastnika: obnoviti samo eno storitev, da se novejše spremembe drugih ne prepišejo, in ločiti podatke od nastavitev.

- Vsaka kopija ostane popolna. Izbira je pri obnovi: vse, ena storitev, in pri njej `Everything`, `Data only` ali `Settings only`. Arhiv je že razdeljen po mapah storitev, zato to deluje tudi iz navadne nočne kopije.
- `sudo mlsk backup now NAME` naredi kopijo ene storitve, na primer pred posodobitvijo. Ustavi se samo ta storitev. Te kopije se štejejo posebej in ne izrinejo nočnih.
- `sudo mlsk backup restore` brez poti vpraša: iz katere kopije, kaj in kateri del. Pred potrditvijo pokaže čas kopije in kaj se bo izgubilo.
- Kopija ene storitve ostane na strežniku (zadnje tri), na druge cilje se ne pošilja. Ime datoteke pove storitev.
- Ustavi se samo ta storitev. Sedanje stanje se prej umakne na stran in se vrne samo, če obnovljena storitev ne deluje. Po uspehu ostane na voljo za `mlsk backup undo` do naslednje nočne kopije.
- `Settings only` so `compose.yaml`, `.env` in nastavitvene datoteke. Samih vsebnikov ni treba shranjevati, ker nastanejo iz njih.
- Podatki in nastavitve se morajo ujemati. Program zavrne delno obnovo, če se je med tem spremenila različica slike ali geslo baze, in ponudi `Everything`.
- Posebnosti: Vaultwarden (izgubijo se vsa gesla po času kopije), NPM (po obnovi se dodajo naslovi storitev, ki jih kopija ne pozna), Pi-hole (vmes DNS ne odgovarja), Kuma (izgubi se zgodovina).
- Za `restic` velja isto, dodatno še obnova posamezne mape ali datoteke.

## 7. Čarovnik in predaja

- Novo vprašanje: `Which extras do you want?` (Nextcloud, Paperless, UrBackup, nič). Več izbir hkrati. Pozneje `mlsk extra add NAME` in `remove NAME`.
- Koraki: 1 pregled, 2 sistem, 3 DNS in proxy, 4 naslov strežnika, 5 domena (zapis, usmerjevalnik, certifikat), 6 storitve, 7 računi, 8 dostop od zunaj, 9 kopije, 10 konec. Žeton domene se vpiše enkrat, v koraku 5.
- Izbira ponudnika domene: DuckDNS ali Cloudflare.
- Opozorila o pomnilniku temeljijo na meritvi izbranih storitev, ne na imenu naprave.
- Vsa nova vprašanja imajo ključ v `--answers`, skrivnosti v `--secrets`.
- `mlsk handover`: naslovi, vloge, kaj se kopira in kam, kaj se ne kopira, kdo hrani obnovitveni ključ, postopek ob okvari, kdaj poteče domena. Brez gesel.

## 7a. Zgradba kode (B24)

Pravilo lastnika: ena stvar je v eni datoteki. Sprememba storitve, sistema ali cilja ne sme zahtevati popravkov po drugih datotekah. Skupna koda ne vpraša po imenu (`if slug == ...`), ampak pokliče datoteko, ki to zna.

Narejeno 26. 12. 2026:

| Kaj | Kje je zdaj |
|---|---|
| Nastavitev omrežja | `src/network_systems/`, ena datoteka na način (netplan, NetworkManager, systemd-networkd, ifupdown) |
| Paketi | `src/packages.py` in `scripts/packages.sh` |
| Raspberry Pi (pomnilnik vsebnikov, napajanje, toplota) | `src/raspberry_pi.py` |
| Posebnosti storitev | `src/services/IME.py` |
| Posebnosti kanalov obvestil | `src/notifiers/IME.py`; kateri so izbrani, pove `src/channels.py` |

Kar je po naravi ena sama stvar, ostane po imenu: preverbe `mlsk watch` in `selftest` za posamezno storitev, prva nastavitev Kume, ntfy in Beszla ter viri paketov Dockerja, Tailscale in Node.js v skriptah.

- Debian, Ubuntu in Raspberry Pi OS ostanejo skupaj, ker se razlikujejo samo v podatkih (`supported_systems.json`). Ločena datoteka na distribucijo bi isto kodo trikrat ponovila.
- Nova storitev v svoji datoteki pove vse: vsebnike, podatke za kopijo in obnovo, račune in vloge, obvestila, preverbe, ali se sme objaviti.
- `dev/tests/test_contract_one_file.py` zavrne ime storitve, sistema ali kanala v pogoju zunaj njegove datoteke. Dovoljene izjeme so naštete z razlogom.
- Delovanje in besedila so ostala enaka: ustvarjene nastavitve vseh storitev in načrti omrežja so bili primerjani z `main`.

## 8. Preizkusi pred gradnjo

Tečejo na GitHubu s pravimi vsebniki, na AMD64 in ARM64. Če preizkus ne uspe, se najprej popravi ta načrt.

- [x] P1 Vaultwarden: povabilo v organizacijo prek API, zbirka na osebo, vnos gesla pred sprejemom, sprejem, potrditev z `bw`, odvzem dostopa.
- [x] P2 `restic` prek `rclone` na Sambo in SFTP: prva in druga kopija, prekinjena povezava, obnova, čiščenje starih.
- [x] P3 Nextcloud: osebe in skupine z `occ`, kopija med delom, obnova v prazen vsebnik, primerjava datotek, nadgradnja za eno glavno različico.
- [ ] P4 DNS: zapis na zasebni naslov pri Cloudflare in DuckDNS, zaznava usmerjevalnika, ki ga zavrne. Potrebuje lastnikov račun, zato teče na napravi.
- [x] P8 Mailpit posreduje pošto Postfixu z geslom in TLS: samo osebam s seznama, napake, datoteke, ki jih zapiše melSanKel.
- [x] P9 SFTP z različicama `rclone` v Debianu 13 in Ubuntu 26.04: navaden strežnik in NAS (samo SFTP, zaprt v mapo), prstni odtis, odvzet ključ, druga naprava na istem naslovu, prenos na nov strežnik.
- [x] P10 in P11 Paperless in skener na AMD64 in ARM64: slovenska prepoznava, sken skupine dobi njeno oznako, Wordov dokument, kopija med delovanjem in po kratki ustavitvi, obnova.
- [x] P12 Nextcloud 34 in 35: skupne mape in pravice skupin, neuspela nadgradnja z vrnitvijo, uspela nadgradnja, kopija in obnova. Poraba v mirovanju okoli 300 MB.
- [x] P13 in P14 UrBackup: geslo pred prvim zagonom, program za računalnik brez prijave v stran, pravi odjemalec (Linux), svoj disk, odklopljen disk, odstranitev z ohranjenimi kopijami. Odjemalec za Windows še ni preizkušen.
- [x] P15 računi: `mlsk people apply`, `confirm`, `remove`, `delete` s pravimi Vaultwarden (lastnik z dvostopenjsko prijavo, zaprta registracija), Nextcloud in Paperless, spremenjene pravice, odstranjena skupina, prenos in izbris podatkov.
- [x] P16 prava namestitev z vsem vklopljenim v navideznem Debianu 13 (KVM, samo AMD64): namestitev, osebe, kopija, obnova po odhodu osebe, odstranitev in nov strežnik iz kopije. Lokalna domena, ntfy, lokalna mapa za kopije. Cloudflare, Tailscale, Telegram, Samba, telefoni in Windows niso zajeti.
- [ ] P5 Tunnel: objava ene storitve, naslov obiskovalca, datoteka nad 100 MB z odjemalcem, zasebna pot prek Cloudflare One. Teče na napravi.

Ugotovitve (26. 12. 2026, AMD64 in ARM64, Vaultwarden 1.38.0, Nextcloud 32 in 33, PostgreSQL 17, restic 0.16.4):

- P1 deluje v celoti: geslo čaka v zbirki, preden oseba ima račun, pred potrditvijo ne vidi ničesar, po odvzemu ji ostanejo samo zasebni vnosi. Stanje "sprejeto, čaka potrditev" se prebere iz baze brez gesla.
- Tveganje pri P1: povabilo gre prek vmesnika, ki ga uporablja spletna stran, ne prek zagotovljenega javnega API. V različici 1.38.0 stare poti za registracijo ni več. Zato P1 ostane stalen test za novo različico Vaultwardena, `people apply` pa ob napaki pokaže ročno pot.
- P15: lastnik z 2FA (B10) deluje, `mlsk` vpraša za kodo samo ob prvi prijavi na strežniku. Podprta je aplikacija s kodami, ne ključ ali e-pošta.
- P15: dokument brez lastnika v Paperless vidijo vsi. Zato sken od začetka pripada skrbniku, skupina pa ga dobi po svoji oznaki. Po izbrisu osebe nič ne ostane brez lastnika.
- P2: druga kopija 300 MB podatkov je prenesla okoli 1 MB ali manj, na Sambo in na SFTP. Spremenjen ključ strežnika SSH se zavrne. Kratek izpad povezave (nekaj sekund) kopije ne prekine. Daljši izpad še ni preizkušen, preveriti pri G5.
- P2: `forget` poleg 7/4/12 obdrži še najstarejšo kopijo, dokler jih ni dovolj.
- P3: kopija med nalaganjem datotek, obnova v prazne vsebnike in ena glavna različica naprej delujejo. Dve glavni različici naenkrat Nextcloud zavrne. Na testnih podatkih je bil nedosegljiv 8 do 10 s.
- P3: Nextcloud v bazi ustvari svojo vlogo (`oc_admin`) in jo uporablja. Kopija mora poleg baze vsebovati vloge (`pg_dumpall --roles-only`), sicer obnova ne uspe.
- 2FA po skupini je v Nextcloudu mogoča. Za Paperless in Vaultwarden še ni preverjeno.
- P16: našel je napake, ki jih posamezni preizkusi niso: UrBackup se ob namestitvi in na novem strežniku ni zagnal (njegova mapa), prvo vprašanje za Uptime Kuma se je včasih izgubilo, Nextcloud je vsako kopijo podaljšal za minuto, obnova je velike storitve napačno napovedala kot nepopolne.

Še odprto: P4 in P5, ali Tunnel brez Cloudflare One zahteva plačilne podatke.

## 9. Vrstni red gradnje

Vsaka točka ima svoje teste in je končana šele, ko gredo vsi. Lastnik testira na koncu, naenkrat, brez vmesne namestitve (potrjeno 26. 12. 2026). Zato se vsaka točka pred zaključkom preizkusi s pravimi vsebniki na GitHubu, Cloudflare pa s posnemano domeno `example.com`.

- [x] G1 Preizkusi P1 do P3
- [x] G2 Ponudnik Cloudflare in izbira ponudnika (`src/providers/cloudflare.py`; pravi žeton in certifikat potrdi naprava)
- [x] G2a Preureditev po 7a, pred novimi storitvami
- [x] G3 Zapisi DNS, Tailscale kot možnost, novi koraki (pravi zapisi in usmerjevalnik se potrdijo na napravi)
- [x] G3a Povsem lokalni način z lastnim certifikatom (`src/providers/lan.py`, `src/certificate_ways/own.py`; naprave in usmerjevalnik se potrdijo na napravi)
- [x] G3b Seznam oseb (ime, e-naslov, vloga, skupina), neobvezen
- [x] G4 Posredovanje pošte (`mlsk mail`)
- [x] G5a Cilj SFTP (P9), kopija, obnova in vrnitev ene storitve (B23)
- [x] G5b Kopija samo sprememb (`restic`), skupaj s Paperlessom, ker je on prvi uporabnik (prej: G5 Kopija samo sprememb, cilj SFTP, obnova ene storitve (B23))
- [x] G6 Neobvezne storitve v čarovniku, Paperless, skener
- [x] G7 Nextcloud
- [x] G8 UrBackup
- [x] G9 Osebe, skupine, pravice, odhod
- [x] G10 Tunnel za Vaultwarden in ntfy (B18, B19); Nextcloud in Paperless se dodata z njima (G6, G7)
- [x] G10a Izklop tunela (`mlsk access`)
- [x] G10b Lastna aplikacija prek Cloudflare (B25)
- [ ] G10c Zasebni dostop (B20): se ne gradi, dokler P5 ne pokaže, da deluje; do takrat je zasebni dostop Tailscale
- [x] G11a Zgodovina ljudi in dnevnik sprememb (9b)
- [x] G11 `mlsk handover`, obnova in odstranitev z vsem vklopljenim
- [ ] G12 Čista namestitev na Debian VM (`dev/device-tests/business-debian-13-vm.md`): DuckDNS s Tailscale, nato Cloudflare, vsaka z obnovo na praznem strežniku; za njim druge naprave (`dev/plan/handoff-business.md`)

Odloženo: spletna stran za pregled in urejanje pravic, SSO, urejanje dokumentov v brskalniku, Cloudflare Access pred objavljenimi storitvami.

Odloženo, ideja lastnika 29. 12. 2026: **drugi (rezervni) Pi-hole**, za tiste, ki želijo, da DNS dela tudi, ko strežnik stoji. Nastavitve bi z glavnega na rezervnega prenašal nebula-sync (https://github.com/lovelaze/nebula-sync, MIT, ni del projekta Pi-hole, potrebuje Pi-hole 6). Pred gradnjo je treba določiti:

- To je neobvezen dodatek, izbere se kot druge storitve. Rezervni Pi-hole je na drugi napravi, ki jo postavi lastnik; melSanKel ga ne namešča.
- Prenos samo v eno smer in izbran po delih (seznami, skupine, zapisi DNS). Celoten prenos bi prepisal tudi nastavitve, ki veljajo samo za eno napravo.
- Zapis za domeno strežnika mora biti tudi na rezervnem, sicer v popolnoma lokalnem načinu storitev ni mogoče najti.
- Geslo rezervnega Pi-hole je skrivnost kot druge in gre v kopijo. Z geslom za aplikacije potrebuje rezervni `webserver.api.app_sudo`.
- Preveriti: slika za arm64, kaj naredi, ko rezervni ne odgovarja, in preverjanje v `mlsk watch`.
- Usmerjevalnik mora napravam dati oba naslova DNS. Med nočno kopijo potem DNS ne izpade.

Odloženo, ideja lastnika 29. 12. 2026: **vnos `Scanner` za več oseb**. Geslo mape za skener je zdaj samo v Vaultwarden skrbnika; drugemu IT ga ta ročno deli prek organizacije. Možnost: melSanKel ga sam deli z vlogo `it`. Mapa ostaja namenjena skenerju ali tiskalniku, ne računalnikom zaposlenih; ti dokumente oddajajo s svojim računom v Paperless.

Odloženo 30. 12. 2026, lastnik še ni odločen: **diski za kopije na Homepage**. Homepage je stran za IT. V zgornji vrstici bi moral imeti vsak disk priklopljen v vsebniku: po odklopu kaže stare podatke, cela `/mnt` pa bi strani brez prijave pokazala kopije (E5 v datoteki Raspberry Pi). Možnost: ploščica `Backup disks` s prostim prostorom diskov `Server` in `Computers`, številke pripravi `mlsk watch`, manjkajoč disk je `not connected`. Zasedenost je že v `mlsk status` in `mlsk watch`, opozorilo pride samo.

Odloženo, vprašanje lastnika 30. 12. 2026: **NAS za kopije računalnikov (UrBackup)**. Zdaj so ponujeni samo diski, priklopljeni na strežnik (`ext4`, `xfs`, `btrfs`), ker UrBackup nespremenjene datoteke hrani kot trde povezave. Možnosti za preizkus: NAS prek iSCSI (za strežnik je to navaden disk), NAS prek NFS, ali druga kopija mape `melsankel-computers` na Sambo ali SFTP. Nič od tega še ni preizkušeno.

Odloženo, vprašanje lastnika 30. 12. 2026: **pošta brez gesla za aplikacije**. Google OAuth za javni program zahteva preverjanje pri Googlu, neobjavljen projekt pa novo prijavo vsakih 7 dni, zato ni primeren. Boljša pot je ključ, ki sme samo pošiljati: Cloudflare Email Sending (`smtp.mx.cloudflare.net`, vrata 465, uporabnik `api_token`, žeton z `Email Sending: Edit`) ali druga storitev za pošiljanje. Dela že z izbiro drugega ponudnika, brez nove kode; preizkusi ob F3, če ima lastnik ustrezen paket.

Odločeno 30. 12. 2026: **koledar, roki in naloge** pokrije Nextcloud z dodatki Calendar, Contacts in Deck (najdba 54). Baserow, NocoDB, Plane in TryPost ne pridejo v izbor; kdor jih želi, jih doda s čarovnikom za aplikacije. **Odloženo:** morda še ena izbrana storitev, ki dobro pokrije dovolj panog, ne samo napol. Izbere se, ko bo vse drugo urejeno in preizkušeno.

Za narediti, ideja lastnika 30. 12. 2026: **`mlsk` na enem listu** (cheat sheet) z najpomembnejšimi ukazi, za tisk.

Za narediti, ideja lastnika 30. 12. 2026: **obrazec PDF za obnovitvene podatke**, kot list za obnovitveno frazo pri denarnicah. Obrazec ima polja, v katera se podatki prilepijo in natisnejo, da ni napak pri prepisovanju (odločitev lastnika); prazen se lahko izpolni tudi na roko. Vsebuje obnovitveni ključ v oštevilčenih skupinah znakov, glavno geslo za Vaultwarden in kar je še potrebno za obnovo. Na vrhu melSanKel vpiše podatke, ki niso skrivni, da se ve, kateremu strežniku list pripada: ime strežnika, domeno, naslov IP, datum in različico. Skrivnih podatkov nikoli ne vpiše sam, obrazec pa opozori: natisni in zapri brez shranjevanja. Tudi na zaslonu se ključ pokaže v enakih skupinah, vnos pa sprejme presledke in nove vrstice. Obrazec priporoči podjetjem dva natisnjena izvoda na dveh različnih mestih (odločitev lastnika 31. 12. 2026). Odločeno je tudi, da melSanKel obnovitvenega ključa **ne shrani sam v Vaultwarden**: ob okvari strežnika bi bil ključ zaprt v kopiji, ki jo odpira, vdor v sef pa bi odprl še vse kopije. Uporabnik ga tja lahko shrani sam kot dodatno kopijo; besedilo ob ključu to že pove in ostane.

Po 1.0 (odločitev lastnika 31. 12. 2026): **obnova v drugem omrežju**, torej z drugim naslovom strežnika. V 1.0 mora biti nova naprava v istem omrežju kot stara; naslov iz kopije ji nastavi obnova sama. To je kompromis za README.

Po 1.0 (odločitev lastnika 31. 12. 2026): **skupna prijava (SSO)** za storitve in lastne aplikacije, da ima oseba en račun in se ob odhodu zapre povsod. Do takrat račune v lastnih aplikacijah ureja vsaka aplikacija sama (B48, opomnik). SSO bo neobvezen dodatek kot Nextcloud (potrjeno 31. 12. 2026). Pravic v aplikacijah ne nadomesti, zato skupine in vloge ostanejo. Takrat primerjaj authentik, Authelia in Pocket ID: pomnilnik, licenca, podpora v storitvah. Ideja lastnika, še ni odločena: osnovni SSO je brezplačen, razširitve so del plačljivega mPanel.

Zamisel lastnika 31. 12. 2026, za zdaj se ne dela: **osebe v botu za Telegram**, da za vsakdanje stvari ni treba prek SSH do strežnika. Možno brez gesla: kdo čaka na potrditev, kdo povabila še ni sprejel, seznam oseb. Potrditev v Vaultwarden zahteva glavno geslo, ki v Telegram nikoli ne sme, zato zanjo ostane `mlsk people confirm` ali potrditev v spletnem trezorju. Druge ukaze bota lastnik in Claude še zbereta.

Zamisel lastnika 31. 12. 2026, za narediti: **varna prijava prek SSH**, tudi od zunaj prek domene in brez odprtih vrat (Cloudflare Tunnel, pred njim Cloudflare Access). Program vodi skozi izdelavo zasebnega in javnega ključa, zasebni ključ se lahko shrani v Vaultwarden. Nato izklopi prijavo `root` in prijavo z geslom; prijavi se lahko samo določen račun. Dostop se lahko da tudi osebi `it`. Pogoji: vsaka oseba ima svoj ključ (skupnega ključa ni mogoče odvzeti eni osebi); prijava z geslom se izklopi šele, ko prijava s ključem dokazano dela, sicer se sprememba sama vrne; `uninstall` vse vrne; do računa v skupini `docker` ali s `sudo` pride celoten strežnik, kar program pove (povezano z B42).

Potrjeno in v kodi 1. 1. 2027 (`src/ssh_access.py`, `src/cli/ssh.py`, `src/acting.py`), P18 uspel na AMD64 in ARM64, na napravi še ni preizkušeno:

- Uporabniki SSH imajo svoj seznam, ločen od `mlsk people`. Iz njega ne nastane račun v nobeni storitvi, vloga `it` ne da dostopa SSH.
- Ukazi: `mlsk ssh` (stanje in seznam), `mlsk ssh setup`, `mlsk ssh add NAME`, `mlsk ssh remove NAME`.
- Prijava `root` je vedno onemogočena, brez vprašanja. Prijava z geslom se izklopi na preizkušnjo: ko se oseba v novem oknu prijavi s ključem, program to zazna in potrdi sam; brez prijave se v 5 minutah vse vrne.
- V 1.0 je vsak uporabnik SSH polni skrbnik (`sudo` in `docker`). Program to pove pred dodajanjem.
- `remove` odstrani ključ, zaklene račun in prekine odprte prijave, datoteke ostanejo. Zadnjega skrbnika in sebe ni mogoče odstraniti.
- Zasebni ključ ostane na računalniku osebe, program ga nikoli ne shrani. Začetno geslo za `sudo` se pokaže enkrat, ob prvi prijavi ga oseba zamenja.
- `add` za osebo s seznama doda še en ključ. `remove` pri več ključih vpraša, ali gre ves dostop ali samo en ključ (ukraden računalnik).
- Vrnitev po 5 minutah dela tudi po ponovnem zagonu strežnika.
- Drug skrbnik uporablja `mlsk` s svojim računom: ukaz teče kot račun namestitve, v zgodovini je ime osebe. Ukaz vpraša za njegovo geslo `sudo`.
- Račun namestitve se lahko odstrani samo kot prijava; melSanKel z njim dela naprej.
- Odstranitev melSanKel vrne nastavitve SSH. Novi računi ostanejo in so izpisani pod `Stays`.
- `mlsk ssh` ob vsaki osebi pokaže zadnjo prijavo. Najnovejši čas se hrani posebej (`ssh-seen.json`), ker sistemski dnevnik ni trajen.
- Vsak nov uporabnik SSH sproži obvestilo na Telegram in ntfy (`New SSH user on SERVER`), potrjeno 1. 1. 2027. Dodaten ključ je samo v zgodovini.
- Omejitev: ukazi, ki sami od znotraj pokličejo `sudo` (`mlsk access`, nastavitev kopij), vprašajo za geslo računa namestitve, zato jih drug skrbnik brez njega ne konča. Enako velja za `install.sh` in posodobitev.
- Seznam SSH ni v varnostni kopiji, ker velja za ta strežnik. Po obnovi na nov strežnik se `mlsk ssh setup` požene znova. Kopija si zapomni samo, ali je bil SSH zaščiten, in obnova na koncu nato spomni na ta ukaz.
- mPanel: stanje z `--json`, stalen `id`, zgodovina in vrsta uporabnika (`admin`, pozneje `panel` s ključem samo za dovoljene ukaze). Stanje strežnik pošilja sam, brez SSH.

Narejeno, oblika potrjena 1. 1. 2027: **uvoz oseb iz CSV** (`mlsk people import FILE`, `src/people_import.py`), za podjetja s seznamom v Excelu. Na napravi še ni preizkušeno.

- Stolpci `name,email,roles,groups,manages`, obvezna sta samo `name` in `email`, brez vloge je oseba `user`. Ločilo je vejica, podpičje ali tabulator. Prebere UTF-8, UTF-16 in Windows-1250.
- Več skupin ali storitev v eni celici loči vejica, podpičje ali `|`, ne presledek, ker ima ime skupine lahko presledek (`Project North`).
- Predogled kaže številke, da je kratek tudi pri 50 osebah. Po imenu so vedno izpisani samo novi `owner` in `it`. `Show everybody` pokaže vse.
- Ena napačna vrstica pomeni, da se ne uvozi nič. Izpiše prvih 10 napak s številko vrstice.
- Oseba z istim e-naslovom ostane, kot je. Nova skupina dobi običajne pravice, obstoječa obdrži svoje.
- `mlsk people apply` pri več kot 10 osebah prav tako pokaže številke. Kdor izgubi dostop, je vedno izpisan po imenu.

Potrjeno 31. 12. 2026 (najdba 31, B41): **domena, ki je že v rabi.** Med vprašanji nov korak: domena je samo za strežnik (kot zdaj, `DOMENA` in `*.DOMENA`) ali pa že ima spletno stran ali pošto. V drugem primeru melSanKel nikoli ne spremeni zapisa za samo domeno in ne naredi `*.DOMENA`, ampak zapis za vsako storitev posebej (`nextcloud.DOMENA`). Pred prvo spremembo pogleda, ali katero od imen že obstaja, in takrat nič ne spremeni. Pi-hole odgovarja samo za ta imena (zdaj `address=/DOMENA/` prevzame vsa, tudi spletno stran in poštni strežnik). Nova aplikacija potrebuje svoj zapis; žeton za to je že v Nginx Proxy Manager zaradi podaljševanja certifikata. Mailpit dobi `mailpit.DOMENA` namesto `mail.DOMENA` v obeh primerih. Poddomena, kot je `server.example.com`, ne ustreza, ker brezplačni certifikat Cloudflare za dostop od zunaj ne pokrije imen dve ravni pod domeno.

## 9a. Več strežnikov (ločen projekt, odloženo)

Upravljalnik strežnikov ne bo del te kode (B28). Spodnji predlog je samo izhodišče zanj. V melSanKel ostane pravilo: nova koda ne sme predpostavljati, da je na svetu en sam strežnik ali da ima podjetje samo enega.

Predlog:
- Vsak strežnik je samostojen. Skupni pregled je na strežniku upravljavca; če odpove, strežniki pri strankah delajo naprej.
- Strežniki stanje pošiljajo sami navzven (`mlsk watch`), brez odprtih vrat. Prikaz in alarm ob tišini: Uptime Kuma (push), brez nove aplikacije.
- Pošiljajo se samo stanja (storitve, kopije, disk, posodobitve, različica), nikoli gesla, imena ali datoteke. Stranka to ve.
- Upravljanje po strežnikih prek SSH in zasebnega dostopa. Brez ukazov iz pregleda, ker bi vdor v en strežnik odprl vse.
- Vsako podjetje ima svojo domeno, račun Cloudflare, gesla in obnovitveni ključ.

Odprto:
- Dva strežnika v istem podjetju: dve lokaciji, razdelitev dela ali rezerva?
- Njuna imena: dve domeni ali poddomena. Zapis `*.DOMAIN` in Pi-hole zdaj vodita vsa imena domene na en strežnik, brezplačni certifikat Cloudflare pa globljih imen ne pokrije.
- Kako je dosegljiv naslov, na katerega se pošilja stanje (objava samo ene poti prek tunela).

## 9b. Zgodovina ljudi in dnevnik sprememb (B27)

- Dva ločena zapisa: `mlsk people history` (ljudje) in `mlsk history` (vse drugo). `src/history.py` piše, `src/history_events.py` ima vse dogodke in njihove stavke.
- Oblika je za splet (`--json`, opis v `docs/history.md`): stalna oznaka dogodka, čas v UTC, kdo, o čem, podatki, izid in že sestavljen stavek. Upravljalnik strežnikov bo bral to.
- Seznam ljudi in shranjene nastavitve se primerjajo tam, kjer se shranijo, zato noben način spremembe ni izpuščen. Posodobitve se zaznajo po slikah vsebnikov ob rednem pregledu, tudi če jih kdo sproži na strani What's Up Docker.
- Vnosi ostanejo za vedno in gredo v kopijo. Obnova starejše kopije jih združi z novejšimi, nobenega ne izbriše.
- V njiju ni gesel, ključev, žetonov in e-naslovov. Po izbrisu osebe ostane njeno ime.
- Dnevnik sprememb se začne s koncem namestitve. Uspešne nočne kopije se ne zapisujejo. Česar kdo spremeni neposredno v Nextcloudu ali Paperlessu, ni zapisano.
- `change_journal.py` ostane, kar je: natančen zapis sistemskih datotek za odstranitev, ne zgodovina za ljudi.

## 9c. Stanje strežnika in poročilo o spremembah (B30)

- `mlsk status`: storitve, disk, kopija in posodobitve na eni strani. Pri kopiji so ločene tri stvari: kdaj je bila narejena, kdaj prebrana nazaj in kdaj odprta s ključem. `--json` (`docs/status.md`) nima domene, naslovov in imen.
- Napoved polnega diska: prvi pregled dneva zapiše prosti prostor, šteje povprečje zadnjih sedmih dni brez dneva z največjo rastjo. Opozorilo pride, ko bi bil disk poln v manj kot 14 dneh, konča se pri 21.
- `~/melSanKel-changes.txt` ob koncu namestitve in obnove: kaj je namestitev spremenila in zakaj, najprej varnostno pomembno. Vsak razlog je na enem mestu (`src/changes_report.py`), storitev sama pove, zakaj ima odprta vrata ali dostop do Dockerja. Vsebina omrežnih datotek se nikoli ne pokaže, ker je v njih lahko geslo WiFi. Dokler datoteka obstaja, jo redni pregled enkrat na dan osveži, odstranitev jo izbriše.
- Še odprto pred 1.0: podpisane izdaje in poskusna obnova z zagonom storitve. Oboje po testih na napravah.

## 10. Kaj lastnik pripravi

1. Domeno in brezplačen račun Cloudflare z vklopljeno 2FA. Domena v Cloudflare je `Active`.
2. Žeton za DNS, omejen na to domeno: Zone Read in DNS Edit. Vpiše se samo na napravi, nikoli v pogovor ali repozitorij.
3. Za preizkus: Debian VM z drugim navideznim diskom, en računalnik z Windows za UrBackup, dva dodatna e-poštna naslova za poskusni osebi.

## Viri

Preverjeno 26. 12. 2026:

- Cloudflare Tunnel: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/
- Tunnel prek API in dovoljenja: https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel-api/
- Zasebna omrežja: https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/private-net/cloudflared/connect-cidr/
- Omejitve certifikata: https://developers.cloudflare.com/ssl/edge-certificates/universal-ssl/limitations/
- Velikost zahteve: https://developers.cloudflare.com/workers/platform/limits/
- Pogoji CDN: https://www.cloudflare.com/service-specific-terms-application-services/
- Paketi Zero Trust: https://www.cloudflare.com/plans/sase-zero-trust.md
- Zapisi z zvezdico: https://developers.cloudflare.com/dns/manage-dns-records/reference/wildcard-dns-records/
- Tailscale: https://tailscale.com/pricing
- Paperless, pravice: https://docs.paperless-ngx.com/usage/
- UrBackup: https://www.urbackup.org/administration_manual.html
- restic: https://restic.readthedocs.io/en/stable/030_preparing_a_new_repo.html
- Mailpit: https://mailpit.axllent.org/docs/configuration/smtp-relay/
