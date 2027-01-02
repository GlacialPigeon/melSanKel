# Test na napravi: poslovna različica, Ubuntu Server 26.04 VM

Navodila za chat: `dev/plan/handoff-business.md`. Rezultate vpisuje Claude iz izpisov, ki jih pošlje lastnik.

| Polje | Vrednost |
|---|---|
| Datum | 2. 1. 2027 |
| Sistem | Ubuntu Server 26.04.1 LTS brez namizja, jedro 7.0.0-56, AMD64 |
| Naprava | VM v Hyper-V (gostitelj ima 8 GB pomnilnika), External switch, 2 jedri, 5000 MB pomnilnika, dinamični navidezni diski: sistem 80 GB, 250 GB za kopije računalnikov, 50 GB za kopije strežnika. Dynamic Memory je izklopljen (`Get-VMMemory`), VM vidi 4280 MB, ker jedro 512 MB zadrži za zapis ob sesutju (`kexec_crash_size`). Diska za kopije sta ext4, priklopljena z `LABEL=` tudi po ponovnem zagonu, v `/etc/fstab` enkrat (izpis 2. 1. 2027) |
| Veja | `feat/business` |
| Izbire (predlog) | brez domene, samo to omrežje; nič od zunaj; vse poslovne storitve; ntfy in Telegram; kopije na `/mnt/server-backup` in na Sambo |
| **Rezultat** | |

Zakaj ta kombinacija: na Ubuntuju `systemd-resolved` že uporablja vrata 53 na 127.0.0.x, omrežje ureja netplan. Lokalni način pa edini potrebuje lastno potrdilo na napravah. Ta test nadomesti 3. krog na Debian VM.

DNS strežnika dobi samo preizkusni računalnik z Windows, na koncu gre nazaj na samodejno.

### Priprava pred prvim posnetkom

1. Debian VM je ugasnjen. V Hyper-V: Dynamic Memory izklopljen, 5000 MB, External switch, vsi trije diski dodani.
2. `lsblk -o NAME,SIZE,TYPE,FSTYPE,LABEL,MOUNTPOINT`: lastnik pošlje izpis, šele nato ukazi za formatiranje. Imena diskov se ob zagonih menjajo, zato se disk izbere po velikosti in priklopi z `LABEL=`.
3. Disk 250 GB gre na `/mnt/backup` (kopije računalnikov), disk 50 GB na `/mnt/server-backup` (kopije strežnika): ext4, vsak enkrat v `/etc/fstab`, preveri `findmnt` tudi po ponovnem zagonu.
4. Časovni pas (A1), `git`, kloniranje veje `feat/business`, posnetek in Checkpoint (A2).

| # | Kaj | Pričakovano | Rezultat |
|---|---|---|---|
| A1 | Časovni pas `Europe/Ljubljana` pred namestitvijo | ure v sporočilih so prave (Ubuntu Server ima privzeto UTC) | PASS, izpis 2. 1. 2027: `Timezone Europe/Ljubljana`, ura v `melSanKel-changes.txt` je prava |
| A2 | `bash install.sh snapshot`, nato Checkpoint `pred namestitvijo` | posnetek je shranjen | PASS, izpis 2. 1. 2027, `d2bc191`: 713 paketov, 5578 datotek, 4 odprta vrata; Checkpoint naredil lastnik pri ugasnjenem VM |
| B1 | Naslov strežnika prek netplan | seja SSH se vrne na izbranem naslovu | PASS, izpis 2. 1. 2027, `55b8229`: novi naslov v isti minuti, prijava v novem oknu; staro okno zamrzne (144) |
| B2 | Korak 5: DNS na računalniku z Windows | `nslookup vault.office.home.arpa` pokaže naslov VM | PASS, izpis 2. 1. 2027, šele ko je računalnik dobil novi DNS (146) |
| B3 | Korak 5: potrdilo na računalniku z Windows | `https://vault.office.home.arpa` se odpre brez opozorila | navodila na `http://NASLOV/certificate` za Windows so pravilna, stran je pregledna (lastnik, 2. 1. 2027); PASS 2. 1. 2027: brez opozorila v Edge, Chrome in Brave, v Firefoxu šele po ponovnem zagonu brskalnika (147) |
| B4 | Potrdilo na telefonu v domačem WiFi | Vaultwarden in Nextcloud se odpreta v brskalniku in v aplikaciji | PASS, lastnik 2. 1. 2027, iPhone 16 z iOS 27.2.1 in Firefoxom; potrebni so bili dodatni koraki (151). Android: potrdilo in Vaultwarden v brskalniku PASS (slike, 2. 1. 2027); aplikacije Bitwarden, Nextcloud in ntfy na Androidu niso preizkušene, ker telefon ni bil lastnikov |
| B5 | `sudo mlsk selftest`, `mlsk status`, `cat ~/melSanKel-changes.txt` | 0 failed, poročilo je razumljivo | PASS, izpis 2. 1. 2027: `36 passed, 0 failed`, `mlsk status` brez opozoril; v poročilu manjka ena mapa (149). Okno za čiščenje UrBackup je `1-7/3-7` že po namestitvi (137) |
| C1 | Datoteka v Nextcloud, PDF v Paperless, `sudo mlsk backup now` | obe kopiji sta preverjeni | |
| C2 | Checkpoint, nato `bash install.sh restore` s Sambe | `RESTORE COMPLETE`, 0 failed | |
| C3 | Datoteka, PDF, gesla in potrdilo | vse je kot prej, računalnik in telefon ne potrebujeta novega potrdila | |
| D1 | Ponovni zagon in izklop VM (`Stop-VM -TurnOff`) | storitve delajo, sporočilo pove vzrok | |
| D2 | `bash install.sh uninstall`, `bash install.sh reset`, `bash install.sh snapshot diff` | razlik ni, netplan je tak kot prej | |
| E1 | Druga, kratka namestitev: podatki na ločenem disku 30 GB (`/mnt/data`), Checkpoint `pred namestitvijo, 3 diski` | Docker in podatki so na `/mnt/data`, po ponovnem zagonu vse dela; odstranitev pusti disk priklopljen in prazen | |

### Dodatno v tem krogu (dogovorjeno 1. 1. 2027)

- Debian VM in ta VM zaradi pomnilnika gostitelja ne tečeta hkrati. Naslov naj bo drug kot pri Debian VM, bot za Telegram nov.
- Pomnilnik naj bo stalen (Dynamic Memory izklopljen): preveri `dynamic_memory()` iz najdbe 96 in opozorilo o pomnilniku pri dodatkih (84).
- UrBackup z diskom 250 GB: cela slika diska C računalnika `OfficePC` (zasedenih 61 GB od 200 GB). Pred tem na računalniku odstrani program prejšnjega strežnika (133). Navidezni diski so na D, zato slika diska C ne vsebuje VM in se ne piše nanj (lastnik, 1. 1. 2027). Pred sliko preveri prosti prostor na D, ker so diski dinamični.
- Na VM preveri še 117, 118, 132, 134 in 137 (okno za čiščenje `1-7/3-7` mora biti nastavljeno že po namestitvi), `mlsk ssh` in uvoz oseb. Obvestilo iz 130 je potrjeno na Debian VM.
- `mlsk ssh setup` z izbranim imenom datoteke (139): tudi ukaz za prijavo mora biti pripravljen z `-i`.
- D1 razširi z 138: zagon VM z odklopljeno mrežno kartico v Hyper-V, po 5 minutah priklop. Naslov ureja netplan (networkd), ki ga brez povezave verjetno ne nastavi, zato je to drug primer kot Raspberry Pi z NetworkManager.
- Odprto iz P7: ali Nginx Proxy Manager zasebni ključ potrdila izpiše v svoj dnevnik (samo način brez domene). Odgovor 2. 1. 2027: ja, glej 150.

Prva namestitev 2. 1. 2027 (`55b8229`, `Latest versions`): končana brez napake, 12:24 do 13:27 z vprašanji in vmesnimi preverjanji. Korak 2 je trajal 12 min 3 s, vseh 13 storitev teče, kopiji na `/mnt/server-backup` in Samba sta preverjeni, Telegram in ntfy sta povezana.

## Najdeno in popravljeno

| # | Kaj | Popravek |
|---|---|---|
| 141 | Program trdi `because its memory is dynamic` tudi pri stalnem pomnilniku. `dynamic_memory()` gleda samo gonilnik `hv_balloon`, ta pa je v Hyper-V naložen tudi brez Dynamic Memory. Pri stalnem pomnilniku pod 1 GiB bi se zato namesto blokade pokazalo samo opozorilo | najdeno 2. 1. 2027 pred namestitvijo (`Get-VMMemory`: `False`, gonilnik je naložen), nadaljevanje najdbe 96. Besedilo odslej pravi samo `If ...`; kompromis: v Hyper-V ostane pod 1 GiB opozorilo, ker gost stalnega pomnilnika ne loči od dinamičnega. Potrdil lastnik 2. 1. 2027, v kodi, na VM potrjeno 2. 1. 2027 (izpis začetnih vprašanj) |
| 142 | Izbira diska v začetnih vprašanjih: vprašanje govori samo o podatkih Dockerja, ne pokaže prostora in ne pove, da je disk že priklopljen; za kopije strežnika je treba pot vpisati na pamet; prazen disk bi program sam formatiral | najdeno 2. 1. 2027 (lastnik, pred namestitvijo). Priprava diskov je odstranjena, en seznam je za podatke, UrBackup in kopije strežnika (B50); potrdil lastnik, v kodi, na VM potrjeno 2. 1. 2027 na vseh treh mestih, z opombo o UrBackup pri `/mnt/backup` |
| 143 | Ponujena mesta za kopije računalnikov, ko so podatki na ločenem disku: `On the disk of this server` je pomenilo disk podatkov, prostor pa je bil izpisan za sistemski disk | najdeno 2. 1. 2027 pri 142 v kodi, popravljeno: disk podatkov je v seznamu enkrat, s svojim prostorom in opombo; na napravi še ni preizkušeno |
| 144 | Preselitev na nov naslov prek SSH: zadnja vrstica je `Setting the address ...`, nato okno zamrzne in je videti, kot da se je namestitev ustavila. Navodilo za nadaljevanje je višje, pred pritiskom na Enter | najdeno 2. 1. 2027 (lastnik je čakal 10 minut); strežnik se je pravilno preselil. Navodilo bo zadnje na zaslonu; besedilo potrdil lastnik 2. 1. 2027 (v pogovoru: `The server now moves to ... This window cannot follow it.`, po Enter `The address is changing. This window stops here, which is normal. Wait half a minute, open a new window and continue there:`, oba ukaza, nato `If NEW does not answer after 2 minutes, the change did not work. Then connect to the old address, OLD.`; `Setting the address ...` ostane brez SSH). Na Debianu se seja konča lepo, lastnik. Koda po koncu kroga, pred drugo namestitvijo |
| 145 | Korak 5 brez domene, `Done, check it`: `Checking the domain ...` in `Checking your network ...` se večkrat na sekundo izmenjujeta v isti vrstici | najdeno 2. 1. 2027 (lastnik). Samo prikaz: preverjanje domene med tekom zažene še preverjanje omrežja, oba kažeta svoj napredek. Predlog: kadar se en napredek začne znotraj drugega, zunanji počaka (`Progress` v `terminal_format.py`), velja za vse ukaze; koda po koncu kroga |
| 146 | Korak 5 brez domene: program trdi `Your router does not use ... as the DNS server`, čeprav tega ne ve. Nastavitev v usmerjevalniku je bila pravilna, preverjanje DHCP (`dhcp_probe.py eth0 --dns`) pa v tem omrežju (Hyper-V, External switch na WiFi) ne dobi odgovora. Navodilo tudi ne pove, da naprava novi DNS dobi šele ob ponovni povezavi | najdeno 2. 1. 2027 (izpis lastnika: prazen odgovor, `koda: 0`; računalnik z Windows na istem omrežju je po `ipconfig /renew` od usmerjevalnika dobil pravi DNS); `network_uses_this_server` ne loči med "ne" in "ni znano". Predlog: ločeno besedilo, kadar odgovora ni, navodilo za ponovno povezavo in poskus z DHCPINFORM z naslova strežnika, ker zdajšnje vprašanje uporablja izmišljeno napravo; besedilo potrdil lastnik 2. 1. 2027 (`It could not be checked which DNS server your router gives out, because it did not answer`, `Devices use the new DNS server only after they connect again. Turn their Wi-Fi off and on, or restart them.`, `[2] I set the DNS server, continue`), koda po koncu kroga. Možnosti preverjanja: DISCOVER s pravo kartico strežnika, DHCPINFORM, in v dnevniku Pi-hole vprašanja naprave, s katere je odprta seja SSH; prvi dve delata z `dnsmasq` v peskovniku, na VM pa odgovora ni pri nobeni (2. 1. 2027, 10 s, 0 paketov DHCP). Zato ostaneta zdajšnje vprašanje in Pi-hole: na VM potrjeno 2. 1. 2027, da so v njem pravi naslovi naprav (računalnik, telefon in še ena), ne naslov Dockerja. Predlog, kadar usmerjevalnik ne odgovori, Pi-hole pa vidi druge naprave: `✓ 2 devices use this server for DNS already. The others follow when they connect again.`; besedilo potrdil lastnik 2. 1. 2027 |
| 147 | Firefox, ki je odprt med nameščanjem potrdila, še vedno opozarja (`Be careful. Something does not look right`); stran `/certificate` tega ne pove | najdeno 2. 1. 2027 (lastnik); potrdilo je na pravem mestu, po zaprtju in ponovnem odprtju Firefoxa dela. Na koncu strani, za vse naprave in brez imena brskalnika: `If your browser was open during the installation, close it and open it again.` Besedilo določil lastnik 2. 1. 2027, koda po koncu kroga |
| 148 | Korak 9, Samba: primer `//192.168.1.10/backups` je tu prav naslov strežnika samega | najdeno 2. 1. 2027 v izpisu. Predlog: primer z imenom računalnika, `//office-pc/backups` (`samba.py`, `backup_settings.py`); potrdil lastnik 2. 1. 2027, koda po koncu kroga |
| 149 | `melSanKel-changes.txt`, `FOLDERS`: mape s kopijami računalnikov na ločenem disku (`/mnt/backup/melsankel-computers`) ni, čeprav jo je naredil melSanKel | najdeno 2. 1. 2027 v izpisu. Nova vrstica `/mnt/backup/melsankel-computers  the backups of the computers, the uninstall deletes them`; potrdil lastnik 2. 1. 2027, koda po koncu kroga |
| 150 | **Zasebni ključ potrdila je v dnevniku Nginx Proxy Manager** (`docker logs`, `mlsk logs nginx-proxy-manager`, `data/logs/backend.log` in pregled dnevnika na njegovi strani). Velja samo za način brez domene, kjer melSanKel potrdilo naloži sam | potrjeno 2. 1. 2027 na VM (2 zadetka) in v izvorni kodi NPM: `writeCustomCert` zapiše cel zapis, tudi `meta.certificate_key`. Ključ lastnega overitelja (`authority.key`) ni prizadet, ker se ne nalaga; `report` dnevnika ne vključi. Predlog: prek API naložiti nadomestni par, pravi datoteki zapisati neposredno v `custom_ssl` in nginx ponovno naložiti, tako da pravi ključ v dnevnik nikoli ne pride; preizkus v P7 in P16. Potrdil lastnik 2. 1. 2027, koda po koncu kroga |
| 151 | Stran `/certificate`, navodilo za iPhone: Firefox datoteko samo shrani v Files in je treba tam nanjo tapniti; meni se v iOS 27 imenuje `VPN, DNS & Device Management`; lastni DNS na telefonu (preprečevalnik oglasov) preglasi DNS usmerjevalnika, zato imen strežnika ne najde | najdeno 2. 1. 2027 (slike lastnika); strežnik datoteko ponudi pravilno (`application/x-x509-ca-cert`). Štirje koraki, z njimi na telefonu dela: `Download the certificate. If it is only saved, open it in the Files app`, `Settings > General > VPN, DNS & Device Management: install the profile`, `Settings > General > About > Certificate Trust Settings: turn it on`, `If you use your own DNS, for example an ad blocker, turn it off: Settings > General > VPN, DNS & Device Management > DNS > Automatic`. Koda po koncu kroga |
