# iclouddr

Immagine per i container iCloud su Unraid, uno per persona: **[mandarons/icloud-drive](https://github.com/mandarons/icloud-docker)**
(iCloud Drive e Foto, invariato) più un **modulo PIM** che copia sul NAS le **note** e i **promemoria** di iCloud. Posta,
calendario e contatti arriveranno nello stesso modulo, con una password per app.

Tutto in sola lettura: niente viene mai scritto verso Apple. Il progetto completo sta in RepoCasa,
`docs/progetti/icloud-completo.html`; i container li gestisce [iCloud Control](https://github.com/sidimam/icloud-control).

Documentazione completa nella **[wiki](https://github.com/sidimam/iclouddr/wiki)**: architettura, installazione su Unraid,
configurazione, dati prodotti, account collegati, aggiornamenti, risoluzione dei problemi e changelog.

## Installazione da zero (0.2.14)

Per chi parte da zero, con il proprio Apple ID e le proprie cartelle:

1. **Il modo più semplice:** installa [iCloud Control](https://github.com/sidimam/icloud-control) dal suo template e segui
   la procedura guidata: sceglie le cartelle, crea un container iclouddr per persona con quei percorsi, scrive
   `config.yaml` e il template Unraid e fa il primo accesso Apple dal browser.
2. **iclouddr da solo:** importa il template `unraid/my-iclouddr.xml` (Docker → Add Container → Template), rinomina il
   container (`iclouddr-<nome>`), compila `APPLE_ID` e le cartelle, avvia. Al primo avvio, se manca `/config/config.yaml`,
   il container lo genera con `make_config.py` (stessa configurazione di iCloud Control; `PERSONA` e `ICLOUD_IGNORE`
   facoltative; senza il mount delle foto la sezione `photos` non c'è). Senza config e senza `APPLE_ID` scrive nel log cosa
   manca e aspetta, invece di riavviarsi a ripetizione.
3. **Primo accesso Apple dal terminale di Unraid:** `docker exec -it iclouddr-<nome> accesso-apple` → password dell'Apple
   ID, `y` alla domanda sul portachiavi, codice a 6 cifre. Poi riavvia il container (o aspetta 10 minuti).

`make_config.py` non ha cartelle di casa predefinite: `--ignore CARTELLA` (ripetibile) per saltare cartelle di iCloud Drive,
`--shared-library SharedSync-… [--shared-dest NOME]` per la libreria foto condivisa, che basta scarichi una persona
(`--famiglia ID` resta come sinonimo di `--shared-library ID --shared-dest famiglia`).

## Come funziona

- L'immagine parte da una versione **fissata per digest** di `mandarons/icloud-drive` (oggi 2.4.0; dalla 0.3.2 anche `apk upgrade` a ogni build) e ne lascia intatti codice
  e avvio: `pim-entrypoint.sh` lancia il modulo PIM in background e poi passa il controllo, invariato, all'avvio originale.
- Il PIM ha un **ambiente Python suo** (`/opt/pim/venv`, `pyicloud==2026.11.2`, `vdirsyncer==0.21.0`), separato da quello di iclouddr.
- Il PIM è un **processo separato**: se termina viene riavviato dopo 60 s, e Drive e Foto continuano comunque.
- **Sessione Apple**: la stessa di iclouddr. A ogni giro il PIM ne fa una copia in `/tmp` (aggiungendo il file `….cookiejar`
  che si aspetta pyicloud) e lavora su quella, così non riscrive mai `/config/session_data`. Nessun secondo 2FA: quando la
  sessione scade, si rinnova come sempre da iCloud Control (`#nome auth`).

## Cosa produce

Nella cartella montata su `/icloud/pim` (per esempio `/mnt/user/documents/Luca/iCloud`):

| Percorso | Contenuto |
|---|---|
| `Note/<cartella>/<titolo>.html` | Ogni nota come pagina HTML, con immagini e allegati in `_allegati/` accanto |
| `Note/indice.json` | Elenco delle note, di quelle protette da password (non leggibili) e degli errori |
| `Promemoria/<lista>.json` | Tutti i campi di ogni promemoria, con avvisi, tag e ripetizioni; in alto `lista`, `id`, `condivisa`, `colore`, `colore_sistema` |
| `Promemoria/<lista>.md` | La stessa lista da leggere, con caselle e scadenze |

**Elementi condivisi** (dalla 0.2.6): a ogni giro il PIM chiede ad Apple cosa è condiviso con altri e lo scrive in
`/config/pim-status.json` (`condivisi`): note (la nota o la sua cartella ha un record `Share`), liste di promemoria (idem) e
voci di iCloud Drive (`shareID`/`share: FROM_ME`; si scende solo nelle cartelle con `shareCount` > 0, quindi costa pochi
secondi). Nell'indice delle note la voce ha `"shared": true`, nel JSON della lista `"condivisa": true`. iCloud Control
li scrive in blu. Sul Drive compaiono anche le cartelle condivise *con* la persona (`share: TO_ME`); le note e le liste
condivise da altri stanno nel database condiviso di CloudKit e qui non compaiono.

La cartella `Note` viene sostituita intera solo a giro riuscito (dalla 0.2.7 le copie `pim-note-…` lasciate a metà da un riavvio
del container si cancellano al giro dopo); le liste di promemoria cancellate su iCloud spariscono anche qui.
Le versioni vecchie restano nella copia sul disco USB Elements, che non cancella mai niente. Lo stato dell'ultimo giro è in
`/config/pim-status.json`.

## Attese massime sulle richieste (0.2.5 e 0.2.8)

`sitecustomize.py` (in `/usr/local/lib/python3.14/site-packages`) mette due limiti alle richieste HTTP di iclouddr, senza
toccarne il codice: un timeout predefinito per connessione e singola lettura (`ICLOUDDR_HTTP_TIMEOUT`, `30,120`) e, dalla 0.2.8,
una **scadenza complessiva per l'intestazione della risposta** (`ICLOUDDR_HTTP_DEADLINE`, 300 s): se Apple manda dati a goccia
(~1 KB/s) il timeout di lettura non scatta mai e il giro di iCloud Drive restava appeso per ore (6/11/2026, visto con
uno stack dump: `get_node_data` → `ssl.read`). Allo scadere la connessione viene chiusa, la richiesta fallisce e iclouddr riprova.
Lo scaricamento del contenuto dei file non ha scadenza.

## Elenco di cosa c'è su iCloud (0.2.9)

Con `remove_obsolete: false` i file cancellati da iCloud restano sul NAS, e guardando la cartella non si capisce più cosa è
ancora su iCloud. A fine giro mandarons sa già quali file locali corrispondono a elementi presenti su iCloud: `sync_drive`
li restituisce, `sync_photos` li raccoglie nel set che passa a `_sync_albums_by_configuration`. `sitecustomize.py` avvolge
queste funzioni quando i moduli vengono importati (il codice di mandarons non cambia) e scrive l'elenco, con i percorsi del
container, in `/config/elenco-icloud-drive.json.gz` e `/config/elenco-icloud-foto.json.gz` (`{"kind", "when", "files"}`).
iCloud Control ≥ 3.21 lo usa per l'icona «su iCloud / solo sul NAS». Se una libreria di foto non si è potuta leggere,
l'elenco delle foto non viene aggiornato perché sarebbe incompleto. Le cartelle in `ignore` non compaiono nell'elenco.

Dalla 0.3.0 l'elenco ha `"version": 2` e dice se è affidabile: `complete` è `false` quando un file, un album o una cartella
ha dato un errore durante il giro (mandarons li salta con `except Exception: pass` e mancherebbero dall'elenco senza che
nessuno lo sappia); `errors` (i primi 50) e `n_errors` dicono quali. L'elenco del Drive porta anche `ignore` (le cartelle
escluse) e `meta` (`{percorso: [dimensione, data di modifica su iCloud]}`), che iCloud Control usa per i file diversi.
Dalla 0.3.1 ogni errore porta il suo percorso: `incomplete_paths` elenca le cartelle e i file che il giro non ha potuto
leggere, e solo ciò che sta sotto resta «da verificare»; il resto dell'elenco vale (`complete: true`). Caso vero: nella
cartella `Passwords` condivisa da Simone, Apple risponde 400 agli altri quando elencano `Passwords/<persona>`, a ogni giro.
Un errore senza percorso (la radice, un album di foto) o più di 500 percorsi rendono ancora incompleto tutto l'elenco.

## Cancellati da iCloud: messi da parte, mai cancellati (0.3.0)

Fino alla 0.2.17 note, promemoria, calendari e contatti erano una copia esatta del cloud: ciò che si cancellava su iCloud
(o su Gmail, Outlook) spariva anche dal NAS al giro dopo, senza cestino. Dalla 0.3.0 prima di togliere qualcosa dalla copia
`pim/cancellati.py` lo sposta in

    <base>/.cancellati-da-icloud/<ambito>/<AAAA-MM-GG_HHMMSS>/<percorso originale>

con un `manifest.json` (posto d'origine, id, titolo, lista o raccolta, quando). Niente viene cancellato: iCloud Control lo
mostra nel Confronto e, solo quando lo si chiede, lo porta nel suo cestino con la retention scelta.

| Ambito | Base | Come si accorge della cancellazione |
|---|---|---|
| note | cartella PIM della persona | nota dell'esportazione precedente (`Note/indice.json`) non più su iCloud; allegati copiati |
| promemoria | cartella PIM della persona | promemoria non più in nessuna lista (un promemoria spostato non conta); lista vuota sparita, salvo rinomina (stesso id) |
| calendario, contatti | cartella dell'account | istantanea a hardlink prima di vdirsyncer; dopo un giro riuscito, i file spariti sono stati cancellati dal server |

Sicurezze: se iCloud risponde senza nessuna nota o nessuna lista mentre il NAS ne ha, l'esportazione si ferma
(`ElencoSospetto`) e la copia resta com'è; se vdirsyncer fallisce non si conclude nulla; l'istantanea si toglie sempre.
`pim-status.json` ha `da_parte` con il conteggio per ambito.

**Posta.** Dalla 0.4.10, prima di mbsync, una sola sessione IMAP legge cartelle e conteggi con `LIST-STATUS`: un comando,
invece di uno `STATUS` per cartella. Legge anche `HIGHESTMODSEQ` (CONDSTORE).
- Se niente è cambiato dall'ultimo giro riuscito (`/config/pim-state/<account>/posta-stato.json`), mbsync non parte.
- Altrimenti gira solo sulle cartelle cambiate.
- Gira su tutte al primo giro, senza `HIGHESTMODSEQ` e comunque ogni `PIM_POSTA_COMPLETA_S` (6 ore).

`pim-status.json` dice `"mbsync": "nessuna" | "<n>" | "tutte"`. Con i conteggi del server (senza scaricare niente) `sync_mail`
scrive `/config/inventario/posta-<account>.json` (`completo`, `cartelle` con `messaggi` e `uidvalidity`). iCloud
Control lo confronta con la copia Maildir: un messaggio cancellato dal server ha già il flag `T` (mbsync con `Expunge None`),
una cartella che il server non ha più va confermata da due conteggi completi di fila.

## Nomi di file che restano nella cartella (0.4.4)

iCloud dà i nomi dei file codificati come in un URL e mandarons li decodifica con `unquote` prima di comporre il percorso
locale: un nome come `..%2F..%2Fx` diventava `../../x` e il file poteva finire fuori dalla cartella della persona (punto 7
della verifica di sicurezza del 7/12/2026). Dalla 0.4.4 `sitecustomize.py` sostituisce `unquote` nei moduli che compongono i
percorsi (`src.drive_folder_processing`, `src.drive_parallel_download`, `src.sync_drive`, `src.migration_check`,
`src.photo_path_utils`) con `nome_sicuro`: la `/` decodificata diventa `∕` (U+2215, che si legge uguale), il byte nullo sparisce
e un nome che è solo `.` o `..` diventa `_.`/`_..`. Lo stesso vale per i nomi scritti nell'elenco di cosa c'è su iCloud. I nomi
normali non cambiano, quindi nessun file viene riscaricato. iCloud Control ≥ 3.52 lo conta nel livello di sicurezza.

## Nome dei contatti completato (0.4.5)

iCloud manda molti contatti con `FN:` vuoto e il nome solo in `N:`; l'app Contatti dell'iPhone lo compone da sé, ma chi legge
i `.vcf` sul NAS vedeva un contatto senza nome (il Raccoglitore di famiglia fino alla 0.2.77 ripiegava su `ORG` e univa tutti
i compagni di una scuola in un'unica scheda). Dalla 0.4.5 vdirsyncer passa da `pim/vdir.py`, che prima di scrivere un `.vcf`
completa il FN vuoto con `pim/vcard.py`: «Prefisso Nome Secondo Cognome Suffisso» da `N`, altrimenti il primo campo pieno di
`ORG`. Un FN già pieno non si tocca e il resto del vCard resta identico (righe, ordine, parametri; vCard 2.1 quoted-printable
lasciati come sono). Dopo ogni giro dei contatti riuscito `vcard.ripara_cartella` completa sul posto anche i file scritti
prima, con lo stesso inode e la stessa data di modifica: per vdirsyncer il file non cambia, quindi niente aggiornamenti né
conflitti al giro dopo. Vale per iCloud e per i contatti CardDAV con password; quelli via OAuth avevano già un FN composto.

## Spazio occupato nel cloud (0.4.6)

iclouddr legge in sola lettura quanto spazio occupa ogni servizio e lo scrive in `pim-status.json`, per la scheda della persona
in iCloud Control (3.56.0): `spazio` per iCloud (totale del piano, usato con la famiglia, uso della persona per tipo — Foto,
Backup, Drive, Posta, Messaggi — e degli altri familiari, solo nome e byte), letto con la sessione di note e promemoria una
volta al giorno; `accounts.<id>.spazio` per Google (Drive API `about`, spazio unico di Gmail, Drive e Foto), OneDrive (Graph
`/me/drive`) e gli account IMAP con quota, ogni `PIM_SPACE_INTERVAL` secondi. Usa solo gli accessi già concessi; un errore di
lettura va in `spazio_errore` e non ferma nient'altro. L'IMAP di iCloud Mail non basta: conta come usata solo la posta.

## Riavvii e sessione Apple scaduta (0.4.6)

Ogni giro di note e promemoria riparte dalla sessione di iclouddr: se è valida pyicloud la riusa e Apple non scrive niente;
se è scaduta pyicloud rifà l'accesso, Apple chiede il 2FA e manda alla persona l'email «accesso a iCloud da un browser web».
Fino alla 0.4.5 il giro ripartiva a ogni avvio del container, e Appdata Backup li riavvia ogni notte alle 3: con la sessione
scaduta, un'email ogni notte. Dalla 0.4.6 dopo un riavvio il giro aspetta l'orario previsto (fine dell'ultimo + `PIM_INTERVAL`);
con la sessione scaduta non si riprova finché la sessione non cambia (di essa `pim-status.json` tiene solo un'impronta,
`sessione`): il rinnovo da iCloud Control la cambia e il giro riparte da solo. «Sincronizza» (`/config/pim-run-now`) fa sempre
ripartire tutto.

## Apple che rifiuta il servizio: la password resta (0.4.7)

Se Apple risponde con un errore di servizio quando il container prova ad accedere (503 «Service Temporarily Unavailable»
all'avvio dell'accesso SRP, ma anche 409, 421, 429, 450 o un altro 5xx), non è un problema di password:
- la CLI `icloud --username` (usata da iCloud Control per il rinnovo) **non cancella la password** dal portachiavi, scrive
  «ICLOUDDR: Apple al momento rifiuta l'accesso … riprova più tardi» ed esce con **75** invece di dire «Bad username or
  password» e fermarsi sul prompt della password. La password si cancella solo se Apple rifiuta davvero le credenziali
  («Invalid email/password combination.» con 401/403);
- nel giro di sincronizzazione l'attesa prima del nuovo tentativo raddoppia: 30 minuti, 1, 2, 4 ore, poi una volta ogni
  6 ore (`ICLOUDDR_ACCESSO_MAX_S`), anche dopo un riavvio del container;
- lo stato sta in `/config/accesso-apple.json` (`dal`, `ultimo`, `tentativi`, `prossimo`, `codice`, `errore`) e sparisce
  appena Apple risponde di nuovo; iCloud Control ≥ 3.57.0 lo mostra nella scheda della persona.

Tutto sta in `sitecustomize.py`, che avvolge `icloudpy.cmdline` e `src.sync` quando vengono importati: il codice di
mandarons/icloud-drive e di icloudpy non cambia.

## Avvio senza chown dei mount (0.2.11)

L'avvio originale fa `chown -R abc:abc /icloud` quando la cartella `/icloud` del container non è di abc, cioè ogni volta
che il container viene ricreato. Il chown scendeva in tutti i mount (foto, documenti, posta) e cambiava il ctime di ogni
file: il watcher di Immich li rimetteva in coda tutti come nuovi (il 12/11/2026 130.000 lavori falliti con «duplicate key»).
Dalla 0.2.11 `pim-entrypoint.sh` assegna prima solo la cartella `/icloud` a `PUID:PGID`, non ricorsivo.

## Orologio (dal 30/11/2026)

Il container non ha un orologio suo: usa quello di Unraid, che dal 30/11/2026 si sincronizza con i server NTP di Apple
(`time.apple.com`, `time.euro.apple.com`). Conta per la sessione Apple (cookie e 2FA hanno scadenze precise). iCloud Control
controlla lo scarto di ogni container iclouddr da `time.apple.com` nella scheda «iPhone» → Orologio. Nessuna variabile da
impostare qui.

## Variabili

| Variabile | Default | Effetto |
|---|---|---|
| `APPLE_ID` | | Dalla 0.2.14: se manca `/config/config.yaml`, lo genera per questo Apple ID |
| `PERSONA` | l'Apple ID | Nome nell'intestazione del `config.yaml` generato |
| `ICLOUD_IGNORE` | | Cartelle di iCloud Drive da saltare nel `config.yaml` generato, separate da virgola |
| `PIM_ENABLED` | `1` | `0` spegne il modulo: resta l'iclouddr originale |
| `ICLOUDDR_ELENCO` | `1` | `0` non scrive l'elenco di cosa c'è su iCloud (0.2.9) |
| `ICLOUDDR_ELENCO_DIR` | `/config` | Dove scrivere l'elenco |
| `PIM_DEST` | `/icloud/pim` | Dove scrivere |
| `PIM_INTERVAL` | `86400` | Secondi fra un giro e l'altro di note e promemoria (24 ore dalla 0.2.10; prima 6 ore) |
| `PIM_MAIL_INTERVAL` | `900` | Posta degli account collegati (15 minuti) |
| `PIM_POSTA_COMPLETA_S` | `21600` | mbsync su tutte le cartelle almeno ogni 6 ore; in mezzo solo su quelle cambiate (0.4.10) |
| `PIM_DAV_INTERVAL` | `3600` | Calendari (1 ora) |
| `PIM_CONTACTS_INTERVAL` | `86400` | Contatti (24 ore, separati dai calendari dalla 0.2.10) |
| `PIM_SPACE_INTERVAL` | `21600` | Spazio occupato di Google, OneDrive e IMAP (6 ore, dalla 0.4.6) |
| `ICLOUDDR_ACCESSO_MAX_S` | `21600` | Attesa massima fra due accessi quando Apple rifiuta il servizio (6 ore, dalla 0.4.7) |
| `PIM_START_DELAY` | `120` | Attesa dopo l'avvio, per lasciare partire prima iclouddr |

## Aggiornamenti di mandarons/icloud-drive

Il workflow «Nuove versioni di iclouddr» controlla ogni lunedì Docker Hub. Se c'è una versione nuova, prova a costruire
l'immagine sopra di essa e apre una issue con l'esito; niente si aggiorna da solo. Per aggiornare: cambiare `BASE` nel
`Dockerfile`, pubblicare un tag `vX.Y.Z`, installarlo su un container di prova o su uno solo, controllare un giro di Drive, Foto e PIM nei
log, poi sugli altri container. Per tornare indietro basta rimettere il tag precedente: i dati non si toccano.

## Licenza

Il modulo PIM e gli script di questo repository sono BSD-3-Clause come l'immagine di partenza
(© 2021 Mandar Patil per mandarons/icloud-docker).

## Colore dei calendari (0.2.16)

Dalla 0.2.16 ogni cartella di `Calendario/<calendario>/` ha, accanto a `displayname`, il file `color` con il colore che il
calendario ha in Apple (es. `#FF2968FF`, l'ultima coppia è la trasparenza). vdirsyncer lo copia con `metasync` a ogni giro.
Lo usa il Raccoglitore di famiglia per colorare gli eventi come nell'app Calendario. Le rubriche dei contatti non hanno colore.

## Colore delle liste di promemoria (0.2.17)

Dalla 0.2.17 il JSON di ogni lista ha anche il colore che la lista ha nell'app Promemoria, letto dal campo `Color` del record
CloudKit della lista: `colore` è l'esadecimale `#rrggbb` (da `daHexString`, o dai canali rosso/verde/blu se manca) e
`colore_sistema` il nome del colore di sistema di Apple (`yellow`, `green`, `blue`…) oppure `null` per un colore
personalizzato. Le liste a cui non è mai stato scelto un colore hanno `null` in tutti e due (nell'app sono blu). Lo usa il
Raccoglitore di famiglia per mostrare ogni lista nel suo colore.

## Promemoria lista per lista (0.4.1)

Dalla 0.4.1 i promemoria si leggono lista per lista, ognuna nella sua zona di CloudKit (anche le liste condivise con la
persona). Un timeout di iCloud su una lista si ritenta una volta dopo 30 secondi; se la lista non risponde ancora, i suoi
file sul NAS restano come sono e `pim-status.json` lo dice in `promemoria.non_lette` e `promemoria.avviso`. Prima un solo timeout fermava l'intero giro dei promemoria (0.3.2–0.4.0, per chi partecipa a liste
condivise).

## Arresto del container (0.2.15)

Dalla 0.2.15 il container si ferma in meno di un secondo: il processo 1 (`pim-entrypoint.sh`) gira il segnale di arresto a
iCloud Drive/Foto e al PIM e aspetta che escano (codice di uscita 143). Prima l'avvio originale lasciava come processo 1 una
shell che ignorava SIGTERM: ogni `docker stop` aspettava 10 secondi e poi uccideva tutto (137), e il 2/12/2026 Appdata Backup
non è riuscito a fermare il container di una persona, che è rimasto spento fino al mattino senza backup.

## Outlook e Gmail con OAuth (0.4.0)

Outlook.com non accetta più password per la posta (solo OAuth/XOAUTH2) e per Gmail la password per le app apre tutta la
casella senza scadenza. Dalla 0.4.0 un account Outlook o Gmail si collega con **OAuth in sola lettura**: il consenso lo dà la
persona nel suo browser da iCloud Control (≥ 3.46.0, «Collega con Microsoft/Google»), che scrive nell'account di
`pim-accounts.json` (600) `"auth": "oauth"` e `"oauth": {provider, client_id, client_secret, refresh_token, connected_at}`.
Registrazione delle app (una volta sola): `docs/oauth-registrazione.md` nel repository icloud-control.

| Servizio | Outlook (Microsoft Graph) | Gmail (API di Google) |
|---|---|---|
| Posta | `Posta/<cartella>/` (INBOX = Posta in arrivo), Maildir, delta di Graph | `Posta/[Gmail]/Tutti i messaggi/`: la stessa cartella della copia IMAP, senza riscaricare ciò che c'è (Message-ID) |
| File | `One Drive/<percorso>` | `Google Drive/<percorso>`, Documenti/Fogli/Presentazioni in .docx/.xlsx/.pptx, Disegni in .pdf |
| Note | `One Drive/OneNote/<blocco>/<gruppo>/<sezione>/<pagina>.html` con immagini e allegati in `<pagina>_file/` | — |
| Calendari | `Calendario/<calendario>/*.ics` convertiti da Graph (ricorrenze in RRULE; le singole occorrenze modificate no) | Google Calendar API in sola lettura, convertita in `.ics` (dalla 0.4.2; serie con eccezioni nello stesso file, occorrenze cancellate in EXDATE) |
| Contatti | `Contatti/<rubrica>/*.vcf` (vCard 3.0) | People API in sola lettura, `Contatti/default/` (dalla 0.4.2; stessi nomi dei file di CardDAV) |

- Permessi: Graph `Mail.Read Files.Read Notes.Read Calendars.Read Contacts.Read offline_access User.Read`; Google
  `gmail.readonly drive.readonly calendar.readonly contacts.readonly openid email`. Nessun permesso di scrittura.
- Il token di accesso si rinnova da solo ogni ora; Microsoft cambia il refresh token a ogni rinnovo e quello nuovo va in
  `/config/pim-state/<account>/oauth.json` (600). Revoca o scadenza → errore «ricollega» in `pim-status.json`
  (`accounts.<id>.oauth.ricollega`), che iCloud Control mostra e notifica.
- Il token va solo agli host di Microsoft o Google, in https; i download che Graph rimanda altrove (One Drive) partono senza
  token. Nomi di file e cartelle dal cloud ripuliti (niente `..`, `/`, caratteri di controllo) e controllati dentro la cartella.
- Posta e file non si cancellano mai dal NAS (un file spostato su One Drive o Drive si sposta anche qui); calendari e
  contatti seguono il server e ciò che sparisce va in `.cancellati-da-icloud/` come per iCloud. Un calendario che non si legge
  (festività, compleanni) non ferma gli altri e non perde nulla.
- Documenti Google troppo grandi (0.4.3): Google esporta Documenti, Fogli e Presentazioni solo fino a 10 MB di file
  convertito e oltre risponde 403 «too large to be exported». Quei file restano solo su Google Drive e il giro resta riuscito:
  `pim-status.json` li elenca in `accounts.<id>.drive.avvisi` (nome, percorso, file esportato, creato, modificato, dimensione
  quando Google la indica, formato, link) con il totale in `troppo_grandi`. iCloud Control ≥ 3.50 li mostra come avviso giallo.
- Frequenza: posta `PIM_MAIL_INTERVAL`, calendari `PIM_DAV_INTERVAL`, contatti `PIM_CONTACTS_INTERVAL`, One Drive, OneNote e
  Google Drive `PIM_DRIVE_INTERVAL` (3600 s). Solo libreria standard di Python: nessun pacchetto nuovo nell'immagine.

## Contatti Gmail (0.2.12)

I contatti di un account Gmail arrivano dal CardDAV di Google (`https://www.googleapis.com/carddav/v1/principals/<email>/lists/`) con la stessa **password per app** usata per IMAP. Con OAuth, dalla 0.4.2, arrivano invece dalla People API in sola lettura (stessa cartella e stessi nomi dei file): CalDAV e CardDAV di Google accettano solo i permessi di scrittura e con `calendar.readonly`/`contacts.readonly` rispondevano 403. Fino alla 0.2.11 un account Gmail con solo «Contatti» non copiava nulla e restava «in attesa». Un account senza indirizzo CardDAV (Outlook, IMAP generico) ora dà errore se ha «Contatti» attivo.

## Cartelle di posta spostate o cancellate (0.2.13)

Dalla 0.2.13 la posta copia solo le cartelle che il server ha **adesso** (elenco IMAP letto a ogni giro, una riga `Patterns`
per cartella). Una cartella spostata o cancellata su iCloud resta sul NAS così com'era, come archivio, e non blocca più il giro:
prima mbsync si fermava a ogni giro con «far side box … cannot be opened anymore» (visto dal 24/11/2026, dopo aver spostato
una sottocartella sotto un'altra). Ogni servizio di un account ha anche il suo errore (`errors` in
`pim-status.json`): un errore della posta non ferma più calendario e contatti.

