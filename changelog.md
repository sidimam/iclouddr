# Registro delle modifiche — iclouddr

Una voce per ogni modifica, la più recente in alto, raggruppate per giorno. Serve a ricostruire lo stato del progetto
senza rileggere le conversazioni: ogni commit aggiunge qui la sua voce (cosa, perché, dove, come è stato provato).
Le voci fino al 16/11/2026 sono ricostruite dalla storia git (messaggio del commit e hash).

## 2026-12-18
- **Pubblicata la 0.4.10** (Simone: «Sì, pubblica»). Codice nel commit `b05e03d`, tag v0.4.10; immagine
  `ghcr.io/sidimam/iclouddr:0.4.10` di GitHub Actions. Controllo 2FA a 0 sui 4 container, poi i 4 template sono passati da
  `:0.4.9` a `:0.4.10` (backup `.bak-20261218-0.4.10`, tolti i `.bak` 0.4.8) e i container sono stati aggiornati con
  `update_container` alle 08:58. Tutti `running` sulla revisione `b05e03d`.

  Giri della posta in produzione (tempo del passo «posta»):

  | Persona | Ultimo giro 0.4.9 | 1° giro 0.4.10 (09:00, mbsync su tutte) | 2° giro 0.4.10 (09:16) |
  |---|---|---|---|
  | Simone | 96 s | 71 s | 10 s (`"mbsync": "2"`, solo le 2 cartelle cambiate) |
  | Daniela | 11 s | 8 s | 2 s (`"nessuna"`) |
  | Sofia | 11 s | 10 s | 1 s (`"nessuna"`) |
  | Maria | 8 s | 6 s | 1 s (`"nessuna"`) |

  Nessun errore. Punteggio di sicurezza degli iclouddr in iCloud Control: 100. Documenti: README (paragrafo «Posta» e
  `PIM_POSTA_COMPLETA_S`); wiki: Mail-calendars-and-contacts, Configuration, Changelog.
- **0.4.10: posta più veloce, con una sola lettura dello stato del server e mbsync solo dove serve.** Richiesta di Simone:
  «ottimizza le query all'interno di icloud control e iclouddr». Misure di partenza: il passo «posta» di Simone durava 75-99 s
  ogni ~16 minuti (112 cartelle, 68.169 messaggi). 31 s se ne andavano negli STATUS fatti uno per cartella dopo mbsync, e
  mbsync girava su tutte le cartelle anche senza novità. Ogni giro faceva tre accessi IMAP: LIST, mbsync e STATUS.
  Ora `imap_stato()` apre UNA sessione e legge cartelle e conteggi:
  - con LIST-STATUS (RFC 5819) basta un comando;
  - con HIGHESTMODSEQ (CONDSTORE, RFC 7162) si vede anche un messaggio letto o spostato.

  Lo stato letto prima di mbsync si confronta con quello dell'ultimo giro riuscito (`/config/pim-state/<id>/posta-stato.json`):
  - nessuna cartella cambiata: mbsync non parte e i conteggi per iCloud Control sono quelli appena letti;
  - alcune cartelle cambiate: mbsync gira solo su quelle (righe `Patterns`; le esclusioni restano);
  - giro completo su tutte le cartelle in questi casi:
    - al primo giro;
    - se un conteggio manca;
    - se il server non dà HIGHESTMODSEQ;
    - comunque ogni 6 ore (`PIM_POSTA_COMPLETA_S`).

  Un errore di mbsync non sposta la base, quindi al giro dopo le cartelle si riprovano. Senza LIST-STATUS si fa uno STATUS
  per cartella; senza CONDSTORE mbsync gira su tutto, come prima. Gmail continua a usare solo «Tutti i messaggi» (nome
  grezzo dal flag \All). Formato di `inventario/posta-<id>.json` invariato; il risultato del passo ha in più
  `"mbsync": "nessuna" | "<n>" | "tutte"`. Codice: tolti `_imap_folders` e `_gmail_all_mail` (due accessi IMAP in più),
  `server_counts()` resta come involucro.

  File: `pim/accounts_sync.py`, `tests/test_posta_stato.py` (10 prove nuove con server IMAP e mbsync finti).

  Prove:
  - 102 nell'immagine 0.4.9 (3 saltate);
  - **prova vera in sola lettura** sui 4 container: copia del modulo nuovo in /tmp, solo LIST/STATUS, nessun mbsync, nessuno
    stato scritto:

    | Persona | Cartelle | Messaggi | Lettura |
    |---|---|---|---|
    | Simone | 112 | 68.169 | 1,4-1,7 s (prima ~31 s) |
    | Daniela | 7 | 3.204 | 0,9 s |
    | Sofia | 13 | 2.845 | 1,1-2,1 s |
    | Maria | 8 | 298 | 1,1 s |

    In tutti e quattro LIST-STATUS e HIGHESTMODSEQ ci sono, i conteggi sono identici all'inventario attuale e due letture di
    fila danno «nessuna cartella cambiata». Quindi un giro senza posta nuova passa da 75-99 s a ~1,5 s per Simone.

## 2026-12-17
- **0.4.9: accesso Apple di nuovo possibile (X-Apple-Frame-Id).** Il 503 di Sofia dal 16/12 non era Apple «occupata»:
  dall'11/12/2026 Apple risponde 503 a `POST idmsa.apple.com/appleauth/auth/signin/init` se manca l'intestazione
  `X-Apple-Frame-Id` (stesso valore di `X-Apple-OAuth-State`). Colpisce solo chi deve rifare l'accesso con password e
  codice; le sessioni già aperte (gli altri tre) continuano. Stessa correzione di icloud_photos_downloader 1.36.2 e iCloud3
  3.8.3. `sitecustomize.py` avvolge `icloudpy.base.ICloudPyService._get_auth_headers` (finder della 0.4.7) e aggiunge
  l'intestazione a tutte le richieste di accesso, anche della CLI `icloud` usata da iCloud Control per il rinnovo. Il PIM
  non fa accessi con password (solo la sessione). File: `sitecustomize.py`, `tests/test_frame_id.py`. Prove: 92
  nell'immagine 0.4.8 (3 nuove, una su icloudpy vero); **prova vera dal container di Sofia**: `signin/init` (solo il primo
  passo, nessuna password inviata) senza intestazione → HTTP 503, con l'intestazione → HTTP 200 con salt e b.
- **0.4.8: pausa dei drive decisa da iCloud Control.** Simone: «metti un selettore per mettere in pausa la sync dei drive
  (icloud file, gdrive, onedrive, ecc...)». iCloud Control (3.63.0) scrive `/config/pausa.json`
  `{"icloud": <da quando>, "accounts": {"<id>": <da quando>}}`. iCloud Drive: `sitecustomize.py` avvolge
  `src.sync._perform_drive_sync` (stesso finder di `src.sync` della 0.4.7) e, in pausa, salta il giro come fa mandarons
  quando manca il file-segnale del mount (attesa rimessa all'intervallo pieno, nessun accesso Apple in più; scrive «Drive in
  pausa da iCloud Control (dal …): giro saltato»); le foto continuano. Google Drive e OneDrive: il PIM salta il passo
  «drive» dell'account (OneNote, posta, calendari e contatti continuano) e scrive `drive_pausa` nel suo stato. File assente,
  rovinato o illeggibile = nessuna pausa. Variabile `ICLOUDDR_PAUSA` per un altro percorso. File: `sitecustomize.py`,
  `pim/pim.py`, `tests/test_pausa.py`. Prove: 89 nell'immagine 0.4.7 (3 saltate), 4 nuove; prova sul vero `src.sync` di
  mandarons nell'immagine con il `sitecustomize.py` nuovo: giro saltato, attesa 1800 s, riga nel log.
- **Pubblicata la 0.4.7**: tag v0.4.7 sul commit `f319662`, immagine `ghcr.io/sidimam/iclouddr:0.4.7` di GitHub Actions
  (revisione `f319662`); 85 prove OK (3 saltate) anche nell'immagine 0.4.7, compresa la CLI vera con il 503 finto. I 4
  template passati da `:0.4.6` a `:0.4.7` (backup `.bak-20261217-0.4.7`, tenuti gli ultimi due) e i 4 container aggiornati
  con `update_container` alle 09:27, controllo 2FA a 0 prima: tutti `running` sulla revisione `f319662`. Sofia: il
  portachiavi resta quello lasciato dal rinnovo del mattino con la CLI vecchia (solo intestazione, 38 byte) anche dopo il
  rinnovo di prova con iCloud Control 3.57.1, che ora risponde «manca la password». La password va reinserita con «Aggiorna
  password» quando Apple torna a rispondere. Wiki: Changelog, Configuration, Output-files, Troubleshooting (`2b0252b`).
- **0.4.7: un 503 di Apple non cancella più la password e i tentativi si diradano.** Simone: «sto rinnovando il codice icloud
  di Sofia ma non arriva il codice», «sistema iclouddr e icloud control». Dal 16/12 07:45 Apple risponde 503 («Service
  Temporarily Unavailable») all'avvio dell'accesso SRP di Sofia: 52 «Sign-in failed and will be retried», uno ogni 30 minuti
  (gli altri tre entrano dallo stesso IP). Il rinnovo da iCloud Control delle 09:12 ha preso di nuovo il 503; icloudpy lo
  trasforma in `ICloudPyFailedLoginException` e la sua CLI (`icloudpy/cmdline.py`) ha cancellato la password dal portachiavi,
  scritto «Bad username or password» ed è rimasta sul prompt «Enter iCloud password»: Apple non poteva mandare nessun codice.
  `sitecustomize.py` (nuovo blocco 0.4.7, resiste agli aggiornamenti di icloudpy perché non ne tocca i file):
  - `icloudpy.cmdline`: `ICloudPyService` avvolto; con un errore di servizio (`errore_servizio`: 5xx, 409/421/429/450 o
    nessun codice, mai «Invalid email/password» con 401/403) scrive «ICLOUDDR: Apple al momento rifiuta l'accesso … la
    password salvata resta com'è» ed esce con 75, senza riprovare né toccare il portachiavi; `utils.delete_password_in_keyring`
    cancella solo con un rifiuto vero delle credenziali (`credenziali_rifiutate`);
  - `src.sync`: `_handle_auth_transport_error` con un errore di servizio alza l'attesa minima a 30 min, 1, 2, 4 h, poi 6 h
    (`ICLOUDDR_ACCESSO_MAX_S`); `_authenticate_and_get_api` riuscito toglie lo stato;
  - stato in `/config/accesso-apple.json` (dal, ultimo, tentativi, prossimo, codice, errore), conservato fra i riavvii.
  Prove: `tests/test_accesso.py` (nuovo): classificazione degli errori con eccezioni sintetiche, attesa che raddoppia, stato che
  si accumula e si pulisce, attesa nel giro e ripristino, e nell'immagine la CLI vera di icloudpy con un 503 finto su ogni
  richiesta e un portachiavi temporaneo: esce con 75, la password resta, nessun prompt. Controprova: la stessa prova senza il
  blocco cancella la password e chiede «Enter iCloud password». 85 prove OK (3 saltate) nell'immagine 0.4.6. README: sezione
  «Apple che rifiuta il servizio: la password resta (0.4.7)» e variabile `ICLOUDDR_ACCESSO_MAX_S`.

## 2026-12-16
- **Produzione: `Documents/Codex` ignorata nel Drive di Simone** (Simone: «Sì, escludila»). Il giro di iclouddr-sdimambro
  iniziato alle 10:34 durava ancora alle 15:28 perché scaricava, un file alla volta, gli ambienti Python creati da Codex dentro
  iCloud Drive (`Documents/Codex/<data>/*/work/*-env/lib/python3.9/site-packages`, sympy e torch: ~3.400 file in 4 ore).
  Aggiunta `- "Documents/Codex"` a `drive.ignore` in `/mnt/user/appdata/iclouddr-sdimambro/config.yaml`, accanto a
  `Documents/Claude` (stesso proprietario 99:100, backup `config.yaml.bak-20261216-codex`, tolti i due backup più vecchi per
  tenerne due); letta con `read_config` di mandarons: `['Documents/Claude', 'Documents/Codex']`. Riavvio del container alle
  15:28 (il giro in corso non rilegge la configurazione), con il controllo 2FA a 0 prima e prima che tornasse attivo il limite
  delle 4 ore dell'autoheal. Gli altri tre utenti non toccati. La copia già scaricata sul NAS
  (`/mnt/user/documents/Simone/iCloud/iCloud Drive/Documents/Codex`, 9.905 file, 835 MB) resta dov'è come **copia ferma**: non
  viene più aggiornata né cancellata (`remove_obsolete: false`).
  Verifica: il giro ripartito alle 15:28:44 è arrivato a «Drive synced» alle 18:23:10 (2 h 55 min), senza riavvii
  dell'autoheal e senza scaricare niente da `Documents/Codex`; 1.016 file scaricati, 1.014 da `Documents/Home/Salute
  Assicurazione e Referti` e 2 da `Documents/Meetings`. La lentezza era nell'elenco delle cartelle (Apple ha risposto
  lenta tutto il pomeriggio: il giro delle 08:06 era durato 21 min).
- **Pubblicata la 0.4.6** (Simone: «Sì, pubblica»): tag v0.4.6 sul commit `c13dcda`, immagine `ghcr.io/sidimam/iclouddr:0.4.6`
  di GitHub Actions; i 4 template passati da `:0.4.5` a `:0.4.6` (backup `.bak-20261216-0.4.6`, tolti i `.bak-20261207-*` per
  tenerne due) e i 4 container aggiornati con `update_container` alle 07:45, con il controllo 2FA a 0 prima. Verifica: tutti
  `running` sulla revisione `c13dcda`; dopo l'avvio Simone, Maria e Daniela «prossimo giro alle 17/12 03:10» invece di ripartire
  subito; Sofia ha fatto l'ultimo tentativo previsto (stato della 0.4.5 senza impronta) e ora «note e promemoria fermi: la
  sessione Apple è scaduta». Spazio letto: Gmail di Sofia 16.106.355.372 su 16.106.127.360 byte (pieno), Outlook di Sofia 4,6 GB
  su 1,1 TB, Gmail di Simone 0,4 GB su 432 GB; con un giro chiesto a mano (`pim-run-now`, solo per le sessioni valide, nessuna
  email) iCloud di Maria, Daniela e Simone 1,64 TB su 2 TB, piano di famiglia. README: sezioni «Spazio occupato nel cloud» e
  «Riavvii e sessione Apple scaduta», variabile `PIM_SPACE_INTERVAL`; wiki: Changelog (anche la 0.4.5 che mancava),
  Configuration, Output files, Troubleshooting.
- **0.4.6: spazio occupato nel cloud per iCloud Control.** Simone: «integra in icloud control lo stato di
  occupazione dei vari servizi icloud drive, gdrive, onedrive». Nuovo `pim/spazio.py`, tutto in sola lettura con gli accessi
  che ci sono già: iCloud da `storageUsageInfo` con la sessione di note e promemoria (pyicloud la riusa, nessun accesso in più;
  totale del piano, usato con la famiglia, uso della persona per tipo e degli altri familiari, solo nome e byte); Google da
  Drive API `about.storageQuota` (permesso `drive.readonly` già concesso); OneDrive da Graph `/me/drive` quota (`Files.Read`);
  gli altri account con password da IMAP QUOTA, se il server la offre (Gmail con password = spazio di Google). L'IMAP di
  iCloud Mail non basta: dà il totale del piano ma conta come usata solo la posta (provato: 18 GB su 2 TB contro 74% reale).
  `pim/pim.py`: `run_once` scrive `spazio` nello stato (un errore non ferma note e promemoria); `run_account` scrive
  `accounts[id].spazio` ogni `PIM_SPACE_INTERVAL` (21600 s), con l'errore a parte in `spazio_errore` (non diventa un errore di
  sincronizzazione né un avviso «non si sincronizza»). `pim/accounts_sync.py`: `can_space`, `spazio`. Prove:
  `tests/test_spazio.py` (nuovo, 11 casi su risposte sintetiche con la forma di quelle vere: iCloud con e senza famiglia,
  senza indirizzi dei familiari, Google con cestino e senza limite, OneDrive quasi pieno e pieno, risposta IMAP vera di
  iCloud, account ammessi, Gmail con password); nell'immagine 0.4.5 con `python3` senza rete: 78, OK (3 saltate). Lettura
  vera, in sola lettura, con il modulo copiato in `/tmp` dei container (poi tolto) e l'utente del PIM: Gmail di Sofia
  `limit` 16.106.127.360 e `usage` 16.106.355.372 byte (pieno), Outlook di Sofia 4,6 GB su 1,1 TB, Gmail di Simone 0,4 GB
  su 431 GB; iCloud di Simone con pyicloud: 1,64 TB usati su 2 TB, di cui 783 GB suoi (Foto 688, Docs 39, Backup 38, Posta
  18, Messaggi 0,5) e 853 GB degli altri familiari.
- **0.4.6: note e promemoria non rifanno l'accesso ad Apple a ogni riavvio, e si fermano con
  la sessione scaduta.** Simone: «tutte le notti alle 3 c'è un'autenticazione sull'account di Sofia, è iclouddr?». Sì: Appdata
  Backup ferma e riavvia i container iclouddr ogni notte (03:03); due minuti dopo l'avvio `pim.py` ripartiva sempre con note e
  promemoria. La sessione di Sofia è scaduta almeno dall'11/12 (Drive e Foto fermi, `Authentication required (421)` ogni 30
  minuti): pyicloud non riesce a riusarla (`/validate`), rifà l'accesso col token, Apple chiede il 2FA e manda l'email
  «accesso a iCloud da un browser web» (15/12 18:05 PST = 03:05, l'ora del giro nel log). Con una sessione valida pyicloud la
  riusa e Apple non scrive. Ora in `pim/pim.py`: `notes_next` decide il prossimo giro dallo stato dell'ultimo
  (`pim-status.json`): dopo un riavvio si aspetta l'orario previsto (fine dell'ultimo giro + `PIM_INTERVAL`); con la sessione
  scaduta (`PyiCloudFailedLoginException`, `PyiCloud2FARequiredException`, `PyiCloudAuthRequiredException` o `requires_2fa`,
  segnato in `sessione_scaduta`) niente nuovi tentativi finché la sessione non cambia; `session_mark` ne tiene solo
  l'impronta (8 cifre dello SHA-256 del trust token, mai il valore, chiave `sessione` nello stato): il rinnovo da iCloud
  Control, che poi riavvia il container, la cambia e il giro riparte subito (controllato anche ogni 30 s); `pim-run-now`
  («Sincronizza») fa sempre ripartire tutto. Con lo stato scritto dalla 0.4.5 (senza impronta) il primo avvio fa ancora un
  tentativo. Chiuso anche il file di stato in `load_status` (ResourceWarning). Non cambia il programma di mandarons (Drive e
  Foto), che ritenta da solo ogni 30 minuti senza email. Prove: `tests/test_riavvio.py` (nuovo, 13 casi a dati sintetici:
  `notes_next`, `session_mark` che cambia col trust token e non coi cookie, `run_once` con un PyiCloudService finto); tutte le
  prove nell'immagine 0.4.5 con `python3` senza rete: 67, OK (3 saltate). Con il Python del venv fallisce solo
  `test_nomi.test_moduli_di_mandarons`, che importa i moduli di mandarons del Python di sistema (non legato a questa modifica).
  Da fare comunque: rinnovare la sessione di Sofia da iCloud Control (codice sul suo dispositivo).

## 2026-12-11
- **Pubblicata la 0.4.5** (Simone: «pubblica iclouddr 0.45»): tag v0.4.5 sul commit `61e39ba`, immagine `ghcr.io/sidimam/iclouddr:0.4.5`
  costruita da GitHub Actions; i 4 template Unraid passati da `:0.4.4` a `:0.4.5` (backup `.bak-20261211-0.4.5`) e i 4 container
  aggiornati con `update_container` alle 16:04, con il controllo 2FA a 0 prima. Verifica: tutti `running`, etichetta di
  revisione `61e39ba`, `vcard.py` e `vdir.py` presenti in `/opt/pim` con `completa_fn` e `ripara_cartella`, iCloud Control
  `/healthz` ok. FN vuoti prima del primo giro: Daniela 520 su 552, Sofia 309 su 492, Maria 164 su 184: si completano al
  prossimo giro dei contatti (ogni 24 ore, l'ultimo era alle 03:11). Errori nei log già presenti prima e non legati alla 0.4.5:
  Daniela `Passwords.kdbx` non trovato su iCloud Drive (141 al giorno dall'8/12), Maria accesso Apple fallito dall'8/12
  (`Authentication required (421)`, sessione da rinnovare da iCloud Control). README: nuova sezione «Nome dei contatti completato
  (0.4.5)».
- **0.4.5 (commit `61e39ba`): FN dei contatti iCloud completato come lo mostra l'iPhone.** iCloud manda molti
  contatti con `FN:` vuoto e il nome solo in `N:`; vdirsyncer li copiava così, e il Raccoglitore di famiglia (fino alla
  0.2.77, che legge FN e poi ORG) aveva fatto di tutti i compagni di una scuola un'unica scheda con il nome della scuola.
  La 0.2.78 del Raccoglitore legge già N: questa correzione serve per coerenza e per gli altri programmi che leggono i `.vcf`.
  Nuovo `pim/vcard.py`: FN vuoto o mancante diventa «Prefisso Nome Secondo Cognome Suffisso» da N, altrimenti il primo
  campo pieno di ORG; un FN pieno non si tocca, il resto del vCard resta identico (righe, ordine, a capo, gruppo e parametri
  di FN), riga piegata a 75 byte, vCard 2.1 quoted-printable lasciati stare. Nuovo `pim/vdir.py`: avvia vdirsyncer con
  `upload`/`update` dello storage locale `.vcf` che passano da `completa_fn` (calendari e server invariati; lo stato di
  vdirsyncer tiene l'hash di iCloud e l'etag del file scritto, quindi il giro dopo non vede cambi). `pim/accounts_sync.py`:
  `VDIR` passa da `vdir.py`; dopo un giro dei contatti riuscito `vcard.ripara_cartella` completa i file già sul NAS sul
  posto, con lo stesso inode e la stessa data di modifica (l'etag di vdirsyncer è `mtime;inode`, il server è in sola
  lettura: così non ci sono aggiornamenti né conflitti al giro dopo; un file con più hardlink si salta). Vale anche per i
  contatti Gmail via CardDAV con password; quelli via OAuth (Google, Microsoft) avevano già un FN composto.
  Prove: `tests/test_vcard.py` (nuovo, dati sintetici: 18 casi, fra cui vdirsyncer vero con server finto in sola lettura,
  aggiornamento dal server, giro successivo senza copie né conflitti, file vecchi riparati senza che vdirsyncer li veda
  cambiati); nell'immagine 0.4.4 con i file nuovi montati: `python3` 54 OK (3 saltate, senza vdirsyncer), venv 18/18 OK per
  le nuove (resta il fallimento di `test_nomi.test_moduli_di_mandarons`, che col Python del venv fallisce anche sul commit
  precedente: vuole `ruamel` dell'altro ambiente); le 18 anche con le cartelle temporanee sulla share `documents` (FUSE di
  Unraid: inode e data restano). Conteggio in sola lettura sui contatti veri (solo numeri): 520, 164 e 306 file da
  completare, in tutti cambia solo la riga FN; 3 contatti senza né N né ORG restano come sono. Deploy solo su richiesta.

## 2026-12-07
- **0.4.4 (in produzione su tutti e 4 dalle 09:33, tag v0.4.4, revisione `bb21601`; prova nel container: `unquote("..%2F..%2Fetc")` → `..∕..∕etc`): i nomi di file dal cloud non escono più dalla cartella** (punto 7 dell'audit del 5/12, ancora aperto nella verifica
  del 7/12; Simone dalla sessione Smart Home: «implementare security posture in icloud control + iclouddr»).
  mandarons/icloud-drive costruisce i percorsi con `os.path.join(cartella, unquote(nome))` in `drive_folder_processing`,
  `drive_parallel_download`, `sync_drive`, `migration_check` e `photo_path_utils`: un nome con `%2F` o `..%2F` (per esempio un
  file messo da un altro in una cartella condivisa) diventava `../../x` e si scriveva fuori dalla cartella della persona.
  `sitecustomize.py` sostituisce `unquote` di quei moduli con `nome_sicuro()`: stessa decodifica, `/` → `∕` (U+2215), carattere
  nullo tolto, `.` e `..` → `_.` e `_..`. Anche l'elenco di iCloud e i metadati usano la stessa funzione, così i nomi coincidono
  con i file scritti. Blocco sempre attivo, anche con `ICLOUDDR_ELENCO=0`. I due finder di `sitecustomize` ora si ignorano a
  vicenda (`_iclouddr`): caricato due volte (immagine + prova) andava in ricorsione infinita, ed era la causa dei 3 errori di
  `test_cancellati.ElencoDrive` che davo per «già presenti». Prove: `tests/test_nomi.py` (nuovo: casi di nomi pericolosi e i
  moduli veri di mandarons nell'immagine), tutte le 36 prove OK nell'immagine 0.4.3 con il `sitecustomize.py` nuovo montato al
  posto di quello installato.
- **0.4.3 in produzione** alle 09:06 sui quattro container (template Unraid da 0.4.2 a 0.4.3, copie in
  `/boot/config/plugins/dockerMan/templates-backup-20261207`; tag `v0.4.3`, revisione `d3dcdeb`). Giro del Drive di Sofia
  chiesto alle 09:17: 71 file, nessun errore, 1 avviso (una Presentazione Google del 2021, senza dimensione: Google non la dà
  per i suoi documenti nativi); iCloud Control 3.51.1 lo mostra giallo. README (sezione OAuth) e wiki (Changelog, Mail,
  calendars and contacts) aggiornati.
- **0.4.3: i documenti Google troppo grandi da esportare sono un avviso, non un errore** (Simone: «l'avviso in allegato va
  trattato come alert giallo e che spiega quali sono esattamente i file che non riesce a scaricare perchè troppo grandi (metti
  nome file, percorso, data creazione, dimensione file)»). Google esporta Documenti, Fogli e Presentazioni solo fino a 10 MB di
  file convertito e oltre risponde 403 «This file is too large to be exported»: il Drive di Sofia andava in errore per 2 file.
  Ora `pim/google_api.py` (`drive`) chiede anche `createdTime`, `quotaBytesUsed` e `webViewLink`, mette quei file in
  `drive.avvisi` (nome, percorso nel Drive, file esportato, creato, modificato, dimensione, formato, link; al massimo 200) con
  `drive.troppo_grandi` e il giro resta riuscito; iCloud Control 3.50.0 li mostra come avviso giallo. Un errore diverso fa
  ancora fallire il giro e dice quanti erano solo troppo grandi. Prove: `tests/test_oauth.py`
  (`test_troppo_grande_e_avviso_non_errore`) OK nell'immagine 0.4.2; i 3 errori di `test_cancellati.ElencoDrive` sono gli
  stessi sul commit precedente (serve il pacchetto `src` di icloud-drive, che le prove non trovano). Commit locale, non ancora
  pubblicato.

## 2026-12-05
- **0.4.2: calendari e contatti di Gmail con OAuth di nuovo copiati (ok di Simone: «ok procedi.»).** Con la 0.4.0/0.4.1 ogni
  calendario Google dava `HTTP 403` e i contatti «insufficient authentication scopes», per Simone e per Sofia, anche con tutti
  i permessi concessi: CalDAV (`apidata.googleusercontent.com`) e CardDAV di Google accettano solo `auth/calendar` e
  `auth/carddav`, cioè la scrittura, mentre iclouddr chiede apposta la sola lettura. Correzione in `pim/google_api.py`:
  calendari dalla Google Calendar API v3 (`events`, `singleEvents=false`) convertiti in `.ics` (una serie con le sue eccezioni
  nello stesso file, `RECURRENCE-ID`, occorrenze cancellate come `EXDATE`, `TZID` del fuso dell'evento o del calendario,
  partecipanti e organizzatore), contatti dalla People API (`people/me/connections`) convertiti in vCard 3.0. Stessi UID di
  CalDAV/CardDAV (iCalUID; id della fonte CONTACT), quindi stessi nomi dei file e niente «cancellati» al passaggio.
  `pim/oauth.py`: `people.googleapis.com` fra gli indirizzi ammessi per il token Google, tolto `apidata.googleusercontent.com`
  (CalDAV non serve più). Prove: `tests/test_oauth.py` (`TestContattiGoogle`, `TestCalendari` con serie, eccezione,
  occorrenza cancellata, giornata intera, partecipante), 33 OK; prova sui due account veri in cartelle temporanee dentro i
  container (cartelle vere non toccate): Simone 859 eventi in 3 calendari e 3.676 contatti (i 3.674 di prima con gli stessi
  file, 0 messi da parte), Sofia 287 eventi in 9 calendari e 0 contatti; tutti i `.ics` e `.vcf` controllati (struttura,
  righe ≤ 75 byte, UID e DTSTART).
- **0.4.1: promemoria di nuovo completi per Daniela, Maria e Sofia (ok di Simone).** Dalla 0.3.2 i loro giri si fermavano in
  `export_reminders` con `PyiCloudConnectionException` (timeout di lettura da `p120-ckdatabasews.icloud.com`). Causa: pyicloud
  2026.11.2 legge anche le liste condivise con la persona (zone condivise di CloudKit) e `reminders(id)` per ogni lista rifà la
  scoperta di tutte le liste (`_list_route(discover=True)`): una richiesta lenta su una zona condivisa faceva fallire tutto.
  Correzione in `pim/pim.py`: `_reminder_lists` tiene le liste già lette se il timeout arriva dopo la prima, `_list_items`
  passa l'oggetto lista (va dritto alla sua zona) e ritenta una volta dopo 30 s (`RETRY_TIMEOUT_WAIT`); una lista che non
  risponde finisce in `non_lette` e `avviso` di `pim-status.json` e i suoi file restano come sono (niente messi da parte),
  come le liste già sul NAS non elencate in un elenco incompleto (`skip` in `pim/cancellati.py: reminders_removed`). Se ci
  sono liste ma nessuna si legge, il giro si ferma con errore come prima.
  File: `pim/pim.py`, `pim/cancellati.py`, `tests/test_promemoria.py` (nuovo), README, wiki (Changelog).
  - **Prove**: `tests/test_promemoria.py`, 6 prove con pyicloud finto (lista passata come oggetto, timeout ritentato, lista
    persa lasciata sul NAS con avviso, elenco interrotto dopo la prima lista, nessuna lista leggibile → errore, giro normale
    invariato): tutte a posto sul Mac e nell'immagine (3/3 file). Immagine di prova su `iclouddr-dmanieri` dalle 14:15: note 99
    alle 14:18, **promemoria 2 liste e 362 promemoria alle 14:22** (prima fallivano), posta 3.216, calendari 5.167, contatti
    552, niente messo da parte.
  - **In produzione** (`6df44e2`, tag v0.4.1, template dei 4 con backup `.bak-20261205-0.4.0`), primo giro 14:29–14:38 riuscito
    per tutti: Simone 9 liste/1.321, Daniela 2/362, Maria 3/9, Sofia 4/26 promemoria. Per Maria e Sofia la lista condivisa
    «Famiglia» (di Simone) non risponde nemmeno al secondo tentativo: finisce in `non_lette` e il resto si scrive. Nelle loro
    cartelle non c'era mai stata; la copia completa è in quella di Simone (proprietario), aggiornata alle 14:33.
- **0.4.0: Outlook e Gmail con OAuth in sola lettura (passo 4 del piano, ok di Simone).** Richiesta di Simone: Outlook di
  Sofia rifiutato da Microsoft (solo XOAUTH2), Gmail senza password per le app, One Drive e OneNote in `<persona>/Outlook/One
  Drive/`, Google Drive per Gmail. Nuovi `pim/oauth.py` (token, rinnovo, refresh token ruotato in `pim-state/<id>/oauth.json`
  600, chiamate con ripetizioni per 429/5xx, token solo agli host del fornitore e solo in https, rinvii senza token, errori
  senza segreti), `pim/microsoft.py` (Graph: posta con delta in Maildir, One Drive con delta e albero per id, pacchetti OneNote
  saltati, OneNote in HTML con risorse scaricate, calendari in ICS con RRULE, contatti in vCard), `pim/google_api.py` (Gmail API
  nella cartella «Tutti i messaggi» della copia IMAP con confronto per Message-ID, Google Drive con esportazione Office e nomi
  doppi «(2)», CalDAV e CardDAV con il token), `pim/scrivi.py` (nomi sicuri, Maildir, raccolte di calendari e contatti con
  `.cancellati-da-icloud`, stesso nome di file per lo stesso UID, «Link ICS» mai toccata, elenco vuoto sospetto).
  `accounts_sync.py`: ramo OAuth per posta, calendari e contatti, `sync_drive`, `sync_onenote`; `pim.py`: servizio «drive»
  (`PIM_DRIVE_INTERVAL`, 3600 s), stato del collegamento in `pim-status.json` (`oauth`: ok, ricollega, ultimo rinnovo,
  permessi). Account senza OAuth: nessuna modifica al loro percorso. Nessun pacchetto nuovo. File: `pim/*.py`,
  `tests/test_oauth.py` (nuovo), README, wiki (Mail-calendars-and-contacts, Changelog).
  - **Prove**: `tests/test_oauth.py`, 17 prove con Microsoft e Google finti e dati sintetici (rinnovo e rotazione 600,
    revoca → ricollega senza segreti nei messaggi, token mai a host estranei né a un nextLink estraneo, nomi `..`/link
    simbolici, posta Graph con delta/esclusioni/doppioni/inventario e secondo giro senza riscaricare, One Drive con pacchetti
    e spostamenti, OneNote con immagini, RRULE/ICS/vCard, Gmail dopo la copia IMAP, Google Drive, CardDAV con nomi tenuti e
    cancellati da parte, elenco vuoto, calendario illeggibile e Link ICS): 27/27 (con le prove già esistenti) sul Mac e nell'immagine (Python 3.14.10).
    Immagine costruita su Unraid e messa su `iclouddr-dmanieri` (solo iCloud, senza OAuth) per controllare che nulla cambi:
    due giri completi (13:32 e 13:37) con gli stessi numeri della 0.3.2: note 99, posta 3.216 (server 3.165, completo),
    calendari 5.167 (+2 nuovi), contatti 552, niente messo da parte, nessuna chiave `oauth`. Entrambi i giri chiusi con
    `PyiCloudConnectionException` (timeout di lettura di 60 s da `p120-ckdatabasews.icloud.com`) in `export_reminders`:
    stesso errore e stesso punto per Maria sulla 0.3.2 (12:56 e giro forzato delle 13:44), Simone a posto. Non viene dalla 0.4.0
    (codice dei promemoria invariato) ma dalla **0.3.2**: pyicloud 2026.11.2 legge anche le liste condivise CON la persona (zone
    condivise di CloudKit, `_reads._shared_lists`) e salta solo gli errori dell'API, non i timeout; Daniela, Maria e Sofia
    partecipano alle liste condivise di Simone (proprietario, mai fallito). Dopo il passaggio di tutti e 4 alla 0.4.0 (13:51)
    falliscono Daniela, Maria e Sofia. Sul NAS non si perde nulla (l'errore arriva prima di scrivere): i promemoria restano
    all'ultimo giro riuscito. Correzione (0.4.1) proposta a Simone: lista per lista, liste condivise lette nella loro zona,
    timeout ritentato, lista non letta lasciata com'è.
    Il collegamento vero con Microsoft e Google si prova dopo la registrazione delle app di Simone.
  - Il modulo di Google si chiama `google_api.py`: nel venv del PIM c'è il pacchetto `google` (protobuf, per pyicloud) e un
    `google.py` lo oscurava: note e promemoria fermi con «'google' is not a package» (la prima immagine di prova su Daniela si
    è fermata così). Prova `TestNomiDeiModuli`; 27/27 nell'immagine ricostruita, import di pyicloud controllati lì.
  - Calendario di un account Gmail o Outlook senza OAuth e senza link ICS: prima risultava «ok» senza copiare nulla (Sofia),
    ora l'errore dice «collega l'account con OAuth da iCloud Control o aggiungi i link ICS» (`accounts_sync.sync_calendar`).
- **0.3.2: immagini aggiornate (passo 1 del piano di sicurezza del 5/12/2026, ok di Simone).** Base
  `mandarons/icloud-drive:2.4.0` fissata per digest (`sha256:023124ef…`): limite di tempo sugli elenchi CloudKit, pulizia
  che salta un file bloccato invece di fermarsi, copie modificate delle foto duplicate con il loro nome (gli originali non
  cambiano nome). `apk upgrade` a ogni build (Alpine 3.24.4: busybox 1.37.0-r32, OpenSSL 3.5.10), PIM con
  `pyicloud==2026.11.2` e `vdirsyncer==0.21.0` (la 0.21.1 del changelog upstream non è su PyPI). File: `Dockerfile`,
  README, wiki (Architecture, Changelog).
  - **Prove**: i 6 ganci di `sitecustomize.py` si attaccano ai moduli 2.4.0 (verificato nell'immagine); Trivy HIGH/CRITICAL
    da 12 a 0 (resta setuptools 70.3.0, falso positivo: è solo nella SBOM che pip porta per le sue librerie interne);
    immagine costruita su Unraid e messa su `iclouddr-dmanieri` (12:40): Drive 123 file `complete: true` come prima,
    foto senza nessun file riscaricato, PIM completo senza errori né false cancellazioni (99 note, 362 promemoria,
    3.216 messaggi, 5.165 eventi, 552 contatti).
- **0.3.1 in produzione, verificata (12:20).** Primi giri del Drive con la 0.3.1: Daniela 123 file e Maria 1.041 file con
  `complete: true`, `n_errors` 4 e `incomplete_paths` = le 4 cartelle `Passwords/<persona>` condivise da Simone (solo quelle
  restano «da verificare»). Il Drive di Sofia impiega 1,5–3 ore a giro (era così anche prima): il suo elenco 0.3.1 arriva al
  giro in corso. Account di Sofia aggiunti alle 11:01: Gmail posta completa (1.321 file, 1.320 sul server), contatti Google
  0; Outlook posta rifiutata da Microsoft (accetta solo XOAUTH2: OAuth non ancora supportato, come dice la (i) del modulo),
  contatti senza CardDAV. Nessuna modifica al codice.
- **0.3.1: un errore rende «da verificare» solo il suo percorso.** Primo giro della 0.3.0 in produzione (10:18): gli elenchi
  del Drive di Daniela e Maria (e Sofia) uscivano con `complete: false` a ogni giro per 4 errori 400 di Apple sulle cartelle
  `Passwords/{Daniela,Maria,Simone,Sofia}` della cartella `Passwords` condivisa da Simone (chi non è il proprietario non può
  elencarle): il loro Drive non si sarebbe mai potuto allineare. `sitecustomize.py`: una pila delle cartelle che mandarons sta
  leggendo (avvolge `drive_sync_directory._process_folder_item`) dà il percorso agli errori di `get_children`; gli errori dei
  file hanno il loro; nell'elenco `incomplete_paths` e `complete` falso solo con errori senza percorso o oltre 500 percorsi.
  - **Prove**: `tests/test_cancellati.py` (10: errori con percorso, radice illeggibile = incompleto).
- **0.3.0: ciò che il cloud cancella va da parte, mai perso; elenchi affidabili; conteggi della posta.** Per il Confronto e
  «Allinea a iCloud» di iCloud Control 3.42 (richiesta di Simone del 5/12/2026).
  - `pim/cancellati.py` (nuovo): note, promemoria, eventi e contatti cancellati nel cloud vanno in
    `<base>/.cancellati-da-icloud/<ambito>/<data>/` con `manifest.json` invece di sparire al giro dopo. Note: dall'indice
    dell'esportazione precedente (allegati copiati). Promemoria: spariti da tutte le liste (spostati non contano); lista vuota
    sparita salvo rinomina (stesso id). Calendari e contatti: istantanea a hardlink prima di vdirsyncer, confronto dopo un
    giro riuscito. `ElencoSospetto` se iCloud non dà nessuna nota o lista mentre il NAS ne ha. `pending()` → `da_parte` in
    `pim-status.json`.
  - `pim/pim.py`, `pim/accounts_sync.py`: chiamate a `cancellati`; `server_counts()` (IMAP STATUS, non solleva mai) e
    `/config/inventario/posta-<id>.json` a ogni giro della posta.
  - `sitecustomize.py`: elenco 2 (`complete`, `errors`, `n_errors`, `ignore`, `meta` con dimensione e data) con gli errori
    raccolti da `collect_file_for_download`, `DriveNode.get_children` e `collect_download_task` degli album.
  - **Prove**: `tests/test_cancellati.py` (9 prove, anche l'elenco del Drive con moduli finti). Su dati veri in
    `iclouddr-sdimambro` con il codice in `/tmp/pimnew` e una copia a parte (`/tmp/pimtest`): primo giro senza nessuna falsa
    cancellazione (75 note, 9 liste, 1.321 promemoria, 5.620 eventi, 91 contatti); secondo giro con una nota, un promemoria,
    una lista vuota e un contatto finti tolti: tutti e 4 nei lotti con titolo, id e posto d'origine giusti. Conteggi IMAP di
    Simone: 103 cartelle, 67.625 messaggi in 20,6 s. Immagine costruita su Unraid (`iclouddr:0.3.0-prova`): elenco del
    Drive di Simone in un container usa e getta (Drive `:ro`, un giro solo, 57 min) con `complete: true`, 22.360 voci
    identiche alla 0.2.17, `meta` per 19.937 file (le altre 2.423 sono cartelle).
  - **In produzione** alle 10:18 sui 4 container (commit `4cc81dc`, tag v0.3.0, template da 0.2.17 con backup in
    `/boot/config/plugins/dockerMan/templates-backup-20261205`). Wiki: Output files e Changelog (`cdec5df`).

## 2026-12-04
- **0.2.17 in produzione** alle 21:27 sui quattro container di casa (template Unraid da 0.2.16 a 0.2.17, backup in
  `/boot/config/plugins/dockerMan/templates-backup-20261204`; immagine da GHCR, tag `v0.2.17`, `738c9a1`). Il giro di note e
  promemoria parte 2 minuti dopo l'avvio: liste esportate Simone 9 (4 con il colore), Daniela 1 (senza colore), Sofia 2
  (2), Maria 1 (1); tutti i JSON hanno le chiavi `colore` e `colore_sistema`. Il Raccoglitore 0.2.64 le usa. Wiki: Output
  files e Changelog (`d86b54a`).
- **0.2.17: il colore delle liste di promemoria.** Richiesta dal Raccoglitore di famiglia (pagina Promemoria nello stile
  dell'app di Apple): le liste arrivavano tutte blu perché il JSON per lista aveva solo `lista`, `id`, `condivisa`,
  `promemoria`. pyicloud legge già il campo `Color` del record CloudKit della lista (`RemindersList.color`): è un JSON con
  `daHexString` («#FF2968»), `ckSymbolicColorName` («yellow», «green»… o «custom») e i canali rosso/verde/blu. La nuova
  `list_color()` ne ricava `colore` (`#rrggbb` minuscolo; dai canali se manca l'esadecimale) e `colore_sistema` (nome del
  colore di sistema, `null` se personalizzato); le liste senza colore hanno `null` in tutti e due.
  - **Prova** in `iclouddr-sdimambro` con il modulo nuovo in `/tmp/pimnew` e una cartella a parte (`/tmp/pimtest`, poi tolte):
    9 liste, 1.321 promemoria, 4 liste con il colore (`#ffcc00` yellow, `#83d754` green, `#ff2968` e `#a2845e`
    personalizzati), 5 senza; `list_color()` provata anche sul Mac con valori rotti e senza esadecimale.
  - File: `pim/pim.py`, `README.md`.

## 2026-12-02
- **0.2.16: il colore dei calendari.** Richiesta di Simone dal Raccoglitore di famiglia: «i colori dei calendari devono
  seguire i colori che arrivano da apple». Le cartelle `Calendario/<calendario>/` avevano solo `displayname`: ora vdirsyncer
  sincronizza anche il metadato `color` (CalDAV `calendar-color`) e scrive il file `color` (es. `#FF2968FF`). Solo per i
  calendari: le rubriche CardDAV restano con `displayname`.
  - **Prova** in `iclouddr-sdimambro` con il codice 0.2.15 modificato allo stesso modo, in una cartella e con uno stato di
    vdirsyncer a parte (`/tmp/pimtest`, poi tolta): 5.615 eventi, sette calendari tutti con il colore (Famiglia `#FF2968FF`,
    Lavoro `#63DA38FF`, Socrate `#1BADF8FF`, Ingegneria `#707070FF`…).
  - File: `pim/accounts_sync.py`, `README.md` (commit `ff80791`, tag `v0.2.16`); questa voce e la wiki (Mail, calendars and
    contacts; Changelog) nel commit successivo.
- **0.2.15: il container si ferma subito.** Avviso di Appdata Backup alle 03:02: «'iclouddr-sofdimambro' did not stop, so
  it is not backed up!», poi il container è rimasto spento (Exited 137) fino alle 07:19, quando l'ho riavviato a mano. Causa,
  comune a tutti e quattro: l'avvio originale (`/app/init.sh`) restava processo 1 e lanciava python come figlio; un
  processo 1 senza gestore ignora SIGTERM, quindi ogni `docker stop` aspettava 10 s e poi SIGKILL (nel log del backup gli
  altri tre «took 10 seconds»). Per Sofia lo stop è partito nello stesso secondo in cui ripartiva il giro delle foto e
  nemmeno SIGKILL è bastato entro il tempo del plugin (68 s, «Server error»). Ora `pim-entrypoint.sh` resta processo 1:
  lancia l'avvio originale come figlio, a SIGTERM/SIGINT gira il segnale a tutto il gruppo di processi e aspetta, e se
  il programma termina da solo esce con il suo codice (la politica di riavvio resta valida). Nell'attesa di `config.yaml`
  il `sleep 30` è in background, così anche lì l'arresto è immediato.
  - **Prove** su Unraid con l'immagine costruita da questo clone e container di prova con Apple ID finto (poi tolti):
    0.2.13 stop in 10.264 ms, exit 137; 0.2.15 stop in 272 ms, exit 143; in attesa di `config.yaml` 231 ms; `pkill` di
    `src/main.py` → il container esce (exit 143) invece di restare acceso col solo PIM.
  - File: `pim-entrypoint.sh`, `README.md`; wiki Changelog e Troubleshooting.
  - **In produzione** alle 07:26: i quattro container di casa passano da 0.2.13 a 0.2.15 (template Unraid, backup in
    `/boot/config/plugins/dockerMan/templates-backup-20261202`; comprende la 0.2.14, che senza `config.yaml` mancante non
    cambia nulla). Processo 1 = `pim-entrypoint.sh` in tutti e quattro; stop reale di `iclouddr-sofdimambro` in 244 ms
    (exit 143), poi ripartito; Drive e Foto ripartiti per tutti, solo gli errori già noti (`Passwords.kdbx` di mdimambro e
    dmanieri). iCloud Control usa 0.2.15 per le persone nuove (`12a1632`). Immagine 0.2.15 da GHCR (tag `v0.2.15`, `01915af`).

## 2026-11-30
- **0.2.14: installabile da zero da chiunque** (richiesta di Simone: «se qualcuno vuole implementare la mia soluzione
  icloud-control + iclouddr deve avere la possibilità di farlo con le sue credenziali, certificati, tunnel… i containers
  devono essere anche pronti per fare un primo avvio»).
  - `unraid/make_config.py` senza cartelle di casa: niente più `Documents/Claude` e `Home` fissi. Opzioni nuove
    `--ignore` (ripetibile), `--shared-library`, `--shared-dest`; `--famiglia ID` resta come sinonimo. Con `--ignore
    Documents/Claude` il file è identico a quello generato prima con `--home` (provato con un diff). La stessa copia è in
    iCloud Control (`gui/iclouddr_config.py`).
  - `pim-entrypoint.sh`: primo avvio senza `config.yaml`. Con `APPLE_ID` (più `PERSONA`, `ICLOUD_IGNORE`) genera il file
    con `make_config.py` (copiato in `/opt/iclouddr`), senza la sezione `photos` se le foto non sono montate. Senza,
    scrive nel log cosa manca e aspetta. Senza sessione Apple dice come fare il primo accesso.
  - Nuovo comando `accesso-apple` (`/usr/local/bin`) per il primo accesso dal terminale (`docker exec -it … accesso-apple`).
  - Nuovo template Unraid vuoto `unraid/my-iclouddr.xml`. Nomi della famiglia tolti dai commenti di `sitecustomize.py`,
    `pim/pim.py`, `pim/accounts_sync.py`. README e wiki (Installation on Unraid, Configuration, Changelog) aggiornati.
  - **Prove** su Unraid, in container di prova poi tolti (immagine costruita lì da questo clone, Apple ID finti, cartelle
    dentro un appdata di prova): senza `APPLE_ID` il container aspetta senza riavvii (RestartCount 0) e riparte appena
    compare `config.yaml`; con `APPLE_ID` e `ICLOUD_IGNORE="Cartella uno, Due"` il file ha le due cartelle in `ignore` e
    niente `photos`; `accesso-apple` senza terminale risponde con l'istruzione giusta; creato da iCloud Control (procedura
    guidata) il container parte con i mount scelti e scrive «nessuna sessione Apple». Produzione non toccata (i
    container di casa restano sulla 0.2.13).
  - File: `Dockerfile`, `pim-entrypoint.sh`, `accesso-apple.sh`, `unraid/make_config.py`, `unraid/my-iclouddr.xml`,
    `README.md`, `sitecustomize.py`, `pim/pim.py`, `pim/accounts_sync.py`.
- **Orologio da Apple** (richiesta: «icloud-control e iclouddr devono essere sincronizzati ntp di apple»). Solo documentazione: i container usano l'orologio di Unraid, che ora si sincronizza con `time.apple.com` e `time.euro.apple.com` (RepoCasa `6779032`). Verificato da iCloud Control (prova della 3.34.0): scarto da time.apple.com 0,4–3 ms, i quattro container iclouddr allineati all'orologio del NAS. Immagine invariata. File: `README.md`.

## 2026-11-27
- **0.2.13: cartelle di posta spostate e un errore per servizio.** Il 24/11 Simone ha spostato su iCloud la cartella «Viaggi/2027/Non confermato» sotto «Malesia»: con `Patterns *` mbsync prendeva anche la vecchia cartella rimasta solo nella copia locale e, con `Remove None`, si fermava a ogni giro con «far side box Viaggi/2027/Non confermato cannot be opened anymore». La posta di Simone era ferma dal 24/11 e, siccome l'errore interrompeva il giro dell'account, anche i contatti (iCloud Control mostrava «errore» su Apple · iCloud). Ora `sync_mail` chiede al server l'elenco delle cartelle (IMAP LIST, nomi in UTF-7 modificato decodificati, separatore portato a «/») e scrive una riga `Patterns` per cartella (102 cartelle su una riga superavano la lunghezza massima di riga di mbsync); le esclusioni vanno su righe proprie, dopo. Le cartelle che esistono solo sul NAS restano come archivio e non bloccano più nulla; se l'elenco non riesce si torna a `*`. In `pim.py` ogni servizio (posta, calendario, contatti) ha il suo errore in `errors` di pim-status.json e non ferma gli altri; `error` resta, con gli errori uniti, per le versioni vecchie di iCloud Control. Provato dentro `iclouddr-sdimambro` con il modulo nuovo in /tmp: 102 cartelle lette, giro di posta riuscito in 57 s (68.900 messaggi, +1.460 dal 24/11), Junk e Spam ancora esclusi; decodifica UTF-7 provata sul Mac («&AOg-» → «è»). File: `pim/accounts_sync.py`, `pim/pim.py`, `README.md`.

## 2026-11-23
- **0.2.12: contatti Gmail.** Un account Gmail con solo «Contatti» restava «in attesa» per sempre: `PRESETS` non aveva un indirizzo CardDAV per Gmail e `sync_contacts` tornava `{}`, che il giro registrava come «ok» senza copiare nulla (cartella `<persona>/Gmail` mai creata). Ora Gmail usa il CardDAV di Google `https://www.googleapis.com/carddav/v1/principals/{email}/lists/` con la stessa password per app di IMAP, e un account senza indirizzo CardDAV (Outlook, IMAP generico) dà un errore chiaro invece di un falso «ok». Provato dentro `iclouddr-sdimambro` con il modulo corretto e cartelle temporanee: PROPFIND 207, vdirsyncer 3.672 contatti; Outlook → errore «manca l'indirizzo CardDAV». File: `pim/accounts_sync.py`, `README.md`.

## 2026-11-16
- Nuovo `changelog.md`: storia ricostruita dai commit (strumento `tools/changelog_da_git.sh` della cartella Claude); da qui in poi ogni commit aggiunge la sua voce in cima.

## 2026-11-12
- 0.2.11: all'avvio /icloud passa a PUID:PGID senza ricorsione, così l'avvio originale non fa chown -R su foto e documenti (Immich rimetteva tutto in coda) (`8539d37`)
- 0.2.10: note, promemoria e contatti una volta al giorno (PIM_INTERVAL e il nuovo PIM_CONTACTS_INTERVAL a 86400), calendari sempre ogni ora (`4d357e5`)
- iCloud Dashboard ora si chiama iCloud Control: README e commenti (`b84b160`)

## 2026-11-11
- README: link alla wiki (`2e401a2`)

## 2026-11-09
- 0.2.9: a fine giro scrive l'elenco dei file e delle foto presenti su iCloud (/config/elenco-icloud-*.json.gz) per l'icona di iCloud Dashboard (`27cc2ee`)

## 2026-11-08
- make_config: ignora Documents/Claude (cartella di lavoro del Mac sincronizzata con iCloud); stackdump.py per campionare il giro con sys.remote_exec (`e22deb8`)

## 2026-11-06
- 0.2.8: scadenza complessiva (ICLOUDDR_HTTP_DEADLINE, 300 s) per l'intestazione delle risposte: le risposte a goccia di Apple non bloccano più il giro di iCloud Drive (`7b8df12`)
- 0.2.7: le esportazioni delle note lasciate a metà da un riavvio (pim-note-…) si cancellano al giro dopo (`30f9052`)

## 2026-11-05
- Documentazione: il Drive segnala anche le cartelle condivise con la persona (TO_ME) (`3a375bf`)
- PIM 0.2.6: elenco degli elementi condivisi (note, liste di promemoria, iCloud Drive) in pim-status.json (`f8f7a99`)
- 0.2.5: attesa massima predefinita su tutte le richieste HTTP di iclouddr (connessioni appese durante l'elenco del Drive); configurazione unica in unraid/make_config.py (`fca9ac3`)
- 0.2.4: stato «in corso» degli account durante il giro (via l'errore vecchio) (`7401cd9`)
- 0.2.3: cartella dell'account = nome del servizio (iCloud, Gmail, Outlook) o quella scelta dalla dashboard (`99e6420`)
- 0.2.2: percorsi tra virgolette nella configurazione di mbsync (etichette con spazi) (`eb8f413`)
- 0.2.1: note con lo stesso titolo nella stessa cartella non si sovrascrivono più (`621d6c7`)
- 0.2.0: account di posta, calendario e contatti (iCloud, Gmail, Outlook, IMAP) con mbsync e vdirsyncer, link ICS, pulsante Sincronizza ora (`ab8cafb`)
- 0.1.1: permessi di Unraid (777/666) sulle cartelle esportate (`084b2e7`)
- PIM: date dei promemoria in formato italiano; dettagli solo per i promemoria da fare (`340f6a4`)
- iclouddr: mandarons/icloud-drive 2.3.0 + modulo PIM (note e promemoria via pyicloud, sola lettura) (`20db130`)
