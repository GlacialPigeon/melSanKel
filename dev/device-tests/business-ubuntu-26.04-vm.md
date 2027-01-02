# Test na napravi: poslovna različica, Ubuntu Server 26.04 VM

Navodila za chat: `dev/plan/handoff-business.md`. Rezultate vpisuje Claude iz izpisov, ki jih pošlje lastnik.

| Polje | Vrednost |
|---|---|
| Datum | |
| Sistem | Ubuntu Server 26.04 LTS brez namizja |
| Naprava | VM v Hyper-V (gostitelj ima 8 GB pomnilnika), External switch, 2 jedri, 5000 MB pomnilnika, dinamični navidezni diski: sistem 80 GB, 250 GB za kopije računalnikov, 50 GB za kopije strežnika. Diska za kopije sta prazna in nepriklopljena, `git` še ni nameščen (1. 1. 2027) |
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
| A1 | Časovni pas `Europe/Ljubljana` pred namestitvijo | ure v sporočilih so prave (Ubuntu Server ima privzeto UTC) | |
| A2 | `bash install.sh snapshot`, nato Checkpoint `pred namestitvijo` | posnetek je shranjen | |
| B1 | Naslov strežnika prek netplan | seja SSH se vrne na izbranem naslovu | |
| B2 | Korak 5: DNS na računalniku z Windows | `nslookup vault.office.home.arpa` pokaže naslov VM | |
| B3 | Korak 5: potrdilo na računalniku z Windows | `https://vault.office.home.arpa` se odpre brez opozorila | |
| B4 | Potrdilo na telefonu v domačem WiFi | Vaultwarden in Nextcloud se odpreta v brskalniku in v aplikaciji | |
| B5 | `sudo mlsk selftest`, `mlsk status`, `cat ~/melSanKel-changes.txt` | 0 failed, poročilo je razumljivo | |
| C1 | Datoteka v Nextcloud, PDF v Paperless, `sudo mlsk backup now` | obe kopiji sta preverjeni | |
| C2 | Checkpoint, nato `bash install.sh restore` s Sambe | `RESTORE COMPLETE`, 0 failed | |
| C3 | Datoteka, PDF, gesla in potrdilo | vse je kot prej, računalnik in telefon ne potrebujeta novega potrdila | |
| D1 | Ponovni zagon in izklop VM (`Stop-VM -TurnOff`) | storitve delajo, sporočilo pove vzrok | |
| D2 | `bash install.sh uninstall`, `bash install.sh reset`, `bash install.sh snapshot diff` | razlik ni, netplan je tak kot prej | |

### Dodatno v tem krogu (dogovorjeno 1. 1. 2027)

- Debian VM in ta VM zaradi pomnilnika gostitelja ne tečeta hkrati. Naslov naj bo drug kot pri Debian VM, bot za Telegram nov.
- Pomnilnik naj bo stalen (Dynamic Memory izklopljen): preveri `dynamic_memory()` iz najdbe 96 in opozorilo o pomnilniku pri dodatkih (84).
- UrBackup z diskom 250 GB: cela slika diska C računalnika `OfficePC` (zasedenih 61 GB od 200 GB). Pred tem na računalniku odstrani program prejšnjega strežnika (133). Navidezni diski so na D, zato slika diska C ne vsebuje VM in se ne piše nanj (lastnik, 1. 1. 2027). Pred sliko preveri prosti prostor na D, ker so diski dinamični.
- Na VM preveri še 117, 118, 132, 134 in 137 (okno za čiščenje `1-7/3-7` mora biti nastavljeno že po namestitvi), `mlsk ssh` in uvoz oseb. Obvestilo iz 130 je potrjeno na Debian VM.
- `mlsk ssh setup` z izbranim imenom datoteke (139): tudi ukaz za prijavo mora biti pripravljen z `-i`.
- D1 razširi z 138: zagon VM z odklopljeno mrežno kartico v Hyper-V, po 5 minutah priklop. Naslov ureja netplan (networkd), ki ga brez povezave verjetno ne nastavi, zato je to drug primer kot Raspberry Pi z NetworkManager.
- Odprto iz P7: ali Nginx Proxy Manager zasebni ključ potrdila izpiše v svoj dnevnik (samo način brez domene).

## Najdeno in popravljeno

| # | Kaj | Popravek |
|---|---|---|
