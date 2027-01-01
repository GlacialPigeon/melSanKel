# Preizkusi pred gradnjo (načrt `dev/plan/business.md`, razdelek 8)

Pravi vsebniki na GitHubu, AMD64 in ARM64. Vsa gesla so naključna in veljajo samo med tekom. Program teh datotek ne uporablja.

- `p1_vaultwarden.py`: povabilo, zbirka na osebo, geslo pred sprejemom, potrditev z `bw`, odvzem dostopa
- `p2_restic.sh`: `restic` prek `rclone` na Sambo in SFTP, prekinitev, obnova, čiščenje
- `p3_nextcloud.sh`: osebe, skupine, kopija med delom, obnova, nadgradnja
- `p4_cloudflare.sh`: NPM pozna ponudnika, pravi Cloudflare zavrne napačen žeton
- `p6_local.sh`: lokalna domena z lastnim izdajateljem, certifikat v NPM, podaljšanje, kdo mu zaupa
- `p7_tunnel.sh`: `cloudflared` pred NPM, naslov obiskovalca, stanje zdravja
- `p8_mail.sh`: Mailpit posreduje pošto Postfixu, kdo jo dobi, pošiljatelj, napake
- `p9_sftp.sh`: kopije prek SFTP na navaden strežnik in na napravo NAS, v Debianu 13 in Ubuntuju
- `p10_paperless.sh`: Paperless, slovenska prepoznava, mapa za skener, pomnilnik, kopija samo sprememb in obnova
- `p11_extras.sh`: datoteke melSanKel za Paperless in skener, prijava, sken skupine, kopija sprememb in obnova
- `p12_nextcloud.sh`: datoteke melSanKel za Nextcloud, skupne mape, neuspela in uspela nadgradnja, kopija in obnova
- `p13_urbackup.sh`: UrBackup: geslo pred prvim zagonom, nastavitve, program za računalnik, pravi odjemalec
- `p14_urbackup_files.sh`: datoteke melSanKel za UrBackup na svojem disku, `mlsk computer`, odklopljen disk
- `p15_accounts.sh`: `mlsk people apply`, `confirm`, `remove` in `delete` s pravimi Vaultwarden, Nextcloud in Paperless, lastnik z dvostopenjsko prijavo
- `p16_everything.sh`: prava namestitev z vsem vklopljenim v navideznem Debianu 13, nato osebe, kopija, obnova, odstranitev in nov strežnik iz kopije (okoli 35 minut, samo AMD64)
- `p17_passwords.sh`: novo geslo za šest storitev, ki jih lahko upravlja oseba z vlogo `it` (`mlsk password change`), s pravimi zabojniki
- `p18_ssh.sh`: varna prijava SSH (`mlsk ssh`) s pravim strežnikom SSH, na AMD64 tudi v navideznem Debian 13: preizkus brez odgovora, zaklep, drug skrbnik, odvzem, odstranitev
- `p19_unknown_computer.sh`: računalnik s programom prejšnjega strežnika pride na novega z istim naslovom; kaj UrBackup o tem zapiše in kako pogosto poskuša (131), samo na AMD64
