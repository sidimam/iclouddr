#!/usr/bin/env python3
"""Modulo PIM di iclouddr (sidimam): note e promemoria da iCloud verso una cartella del NAS, in sola lettura.

Gira dentro il container iclouddr accanto al programma originale (mandarons/icloud-drive), che resta invariato.
- Sessione Apple: la stessa di iclouddr. Ogni giro ne fa una COPIA in /tmp e lavora su quella, così pyicloud non
  riscrive mai i file di sessione di iclouddr (/config/session_data). Nessun secondo 2FA.
- Note: CloudKit via pyicloud ≥ 2026.10 → <dest>/Note/<cartella>/<titolo>.html con le immagini e gli allegati accanto.
  Le note protette da password non si possono leggere e vengono solo elencate.
- Promemoria: CloudKit via pyicloud → <dest>/Promemoria/<lista>.json (tutti i campi, dalla 0.2.17 anche il colore della lista)
  e <lista>.md (da leggere).
- Stato dell'ultimo giro in /config/pim-status.json (lo legge iCloud Control).
- Dalla 0.3.0 ciò che il cloud ha cancellato (note, promemoria, eventi, contatti) non sparisce dal NAS: va in
  <base>/.cancellati-da-icloud/ (cancellati.py), in attesa di «Allinea a iCloud» in iCloud Control.
- Account (dalla 0.2): posta, calendario e contatti di iCloud, Gmail, Outlook o altro IMAP, da /config/pim-accounts.json
  (lo scrive iCloud Control), ognuno in <persona>/<etichetta>/ — vedi accounts_sync.py. Serve il mount /icloud/persona
  (la cartella della persona, es. /mnt/user/documents/Luca).
Variabili: PIM_DEST (default /icloud/pim), PIM_INTERVAL (note e promemoria, default 86400 s = 24 ore dalla 0.2.10), PIM_MAIL_INTERVAL (900),
PIM_DAV_INTERVAL (calendari, 3600), PIM_CONTACTS_INTERVAL (contatti, 86400, dalla 0.2.10), PIM_DRIVE_INTERVAL (One Drive, OneNote e
Google Drive degli account OAuth, 3600, dalla 0.4.0), PIM_SPACE_INTERVAL (spazio occupato degli account, 21600, dalla 0.4.6),
PIM_ONCE=1 per un solo giro. Il file /config/pim-run-now fa ripartire subito tutto.
Dalla 0.4.6 un riavvio del container non rifà subito note e promemoria (vedi notes_next), e con la sessione Apple scaduta
non si riprova finché non viene rinnovata: ogni tentativo faceva arrivare alla persona l'email «accesso da un browser web».
"""
import datetime, glob, hashlib, json, os, re, shutil, sys, tempfile, time, traceback

SRC_SESSION = os.environ.get("PIM_SESSION_DIR", "/config/session_data")
CONFIG = os.environ.get("ENV_CONFIG_FILE_PATH", "/config/config.yaml")
DEST = os.environ.get("PIM_DEST", "/icloud/pim")
STATUS = os.environ.get("PIM_STATUS", "/config/pim-status.json")
INTERVAL = int(os.environ.get("PIM_INTERVAL", "86400"))
MAIL_INTERVAL = int(os.environ.get("PIM_MAIL_INTERVAL", "900"))
DAV_INTERVAL = int(os.environ.get("PIM_DAV_INTERVAL", "3600"))   # calendari
CARD_INTERVAL = int(os.environ.get("PIM_CONTACTS_INTERVAL", "86400"))   # contatti (0.2.10: separati dai calendari)
DRIVE_INTERVAL = int(os.environ.get("PIM_DRIVE_INTERVAL", "3600"))   # 0.4.0: One Drive, OneNote, Google Drive (solo OAuth)
PAUSA = os.environ.get("ICLOUDDR_PAUSA", "/config/pausa.json")   # 0.4.8: drive in pausa decisi da iCloud Control


def drive_in_pausa(acc_id, path=None):
    """0.4.8: da quando il drive dell'account è in pausa (secondi epoch), 0 se non lo è o il file non si legge."""
    try:
        with open(path or PAUSA) as f:
            d = json.load(f)
        return float(((d.get("accounts") or {}) if isinstance(d, dict) else {}).get(acc_id) or 0)
    except Exception:
        return 0
PERSON = os.environ.get("PIM_PERSON", "/icloud/persona")
RUN_NOW = os.environ.get("PIM_RUN_NOW", "/config/pim-run-now")
SPACE_INTERVAL = int(os.environ.get("PIM_SPACE_INTERVAL", "21600"))   # 0.4.6: spazio di Google, OneDrive e IMAP (6 ore)


def log(msg):
    print(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} :: PIM :: {msg}", flush=True)


def safe(name, fallback="senza titolo"):
    n = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", (name or "").strip()).strip(" .")
    return (n or fallback)[:120]


def username():
    m = re.search(r'username:\s*"?([^"\n]+)"?', open(CONFIG).read())
    if not m:
        raise SystemExit("PIM: username non trovato in config.yaml")
    return m.group(1).strip()


def session_copy(user):
    """Copia la sessione di iclouddr in una cartella temporanea, con i nomi di file che si aspetta pyicloud."""
    work = tempfile.mkdtemp(prefix="pim-session-")
    for f in os.listdir(SRC_SESSION):
        shutil.copy2(os.path.join(SRC_SESSION, f), os.path.join(work, f))
    base = "".join(c for c in user if re.match(r"\w", c))
    if os.path.exists(os.path.join(work, base)) and not os.path.exists(os.path.join(work, base + ".cookiejar")):
        shutil.copy2(os.path.join(work, base), os.path.join(work, base + ".cookiejar"))
    return work


def write_atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def export_notes(api, dest, shared=(set(), set())):
    out = os.path.join(dest, "Note")
    for old in os.listdir(dest):   # esportazioni lasciate a metà da un riavvio del container (0.2.7)
        if old.startswith("pim-note-") and os.path.isdir(os.path.join(dest, old)):
            shutil.rmtree(os.path.join(dest, old), ignore_errors=True)
    stage = tempfile.mkdtemp(prefix="pim-note-", dir=dest)
    os.chmod(stage, 0o777)   # mkdtemp crea 0700: con i permessi di Unraid la cartella si apre anche dalle share
    n = api.notes
    index, locked, failed = [], [], []
    notes = [x for x in n.iter_all() if not getattr(x, "is_deleted", False)]
    # Titoli ripetuti nella stessa cartella: l'esportatore li scriverebbe nello stesso file, uno sopra l'altro.
    # Quelle note prendono subito un nome con l'inizio del loro identificativo.
    seen_names = {}
    for x in notes:
        k = (safe(getattr(x, "folder_name", None), "Note"), safe(getattr(x, "title", None)).lower())
        seen_names[k] = seen_names.get(k, 0) + 1
    for s in notes:
        folder = safe(getattr(s, "folder_name", None), "Note")
        title = safe(getattr(s, "title", None))
        entry = {"id": s.id, "title": getattr(s, "title", None), "folder": folder,
                 "modified": str(getattr(s, "modified_at", getattr(s, "modification_date", "")) or "")}
        if s.id in shared[0] or getattr(s, "folder_id", None) in shared[1]:
            entry["shared"] = True
        if getattr(s, "is_locked", False):
            locked.append(entry)
            continue
        try:
            fdir = os.path.join(stage, folder)
            os.makedirs(fdir, exist_ok=True)
            p = n.export_note(s.id, fdir, export_mode="archival", assets_dir=os.path.join(fdir, "_allegati"))
            dup = seen_names.get((folder, title.lower()), 0) > 1
            want = os.path.join(fdir, f"{title} ({s.id[:8]}).html" if dup else title + ".html")
            if os.path.abspath(p) != os.path.abspath(want):
                if os.path.exists(want) and not dup:
                    want = os.path.join(fdir, f"{title} ({s.id[:8]}).html")
                os.replace(p, want)
            entry["file"] = os.path.relpath(want, stage)
            index.append(entry)
        except Exception as e:
            failed.append({**entry, "error": f"{type(e).__name__}: {str(e)[:200]}"})
    write_atomic(os.path.join(stage, "indice.json"), json.dumps({"note": index, "protette": locked, "errori": failed},
                                                               ensure_ascii=False, indent=1))
    # 0.3.0: le note che non sono più su iCloud non spariscono con la cartella vecchia: vanno in .cancellati-da-icloud
    # (cancellati.py), da dove iCloud Control le porta nel cestino quando lo si chiede. Le note protette e quelle non
    # esportate ci sono ancora su iCloud, quindi contano come presenti. Un elenco vuoto contro una copia piena ferma tutto.
    import cancellati as C
    alive = {e["id"] for e in index + locked + failed}
    try:
        gone = C.notes_removed(out, alive, dest) if os.path.isdir(out) else 0
    except C.ElencoSospetto:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    # Sostituisce la cartella intera solo a giro riuscito: chi legge non vede mai un'esportazione a metà.
    old = out + ".old"
    if os.path.exists(old):
        shutil.rmtree(old)
    if os.path.exists(out):
        os.replace(out, old)
    os.replace(stage, out)
    shutil.rmtree(old, ignore_errors=True)
    return {"note": len(index), "protette": len(locked), "errori": len(failed), "cancellate": gone,
            "condivise": [e["file"] for e in index if e.get("shared")]}


def retry(fn, *a, tries=6, **kw):
    """CloudKit a volte risponde TRY_AGAIN_LATER (per esempio «Indexing scheduled» alla prima lettura di un account):
    aspetta il retryAfter indicato da Apple e riprova."""
    for i in range(tries):
        try:
            return fn(*a, **kw)
        except Exception as e:
            txt = str(e)
            if "TRY_AGAIN_LATER" not in txt or i == tries - 1:
                raise
            m = re.search(r'"retryAfter"\s*:\s*(\d+)', txt)
            wait = min(int(m.group(1)) if m else 30, 300) + 5
            log(f"CloudKit chiede di riprovare tra {wait} s ({i + 1}/{tries})")
            time.sleep(wait)


def _fmt(ts):
    if ts in (None, "", 0):
        return ""
    try:
        if isinstance(ts, (int, float)):
            d = datetime.datetime.fromtimestamp(ts / 1000 if ts > 1e11 else ts)
        else:
            d = datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone()
        return d.strftime("%d/%m/%Y") if (d.hour, d.minute) == (0, 0) or (d.hour, d.minute) == (1, 0) else d.strftime("%d/%m/%Y %H:%M")
    except Exception:
        return str(ts)


def list_color(raw):
    """Il colore della lista di promemoria come lo dà Apple (campo Color del record CloudKit, 0.2.17): un JSON con
    daHexString («#FF2968»), ckSymbolicColorName («yellow», «green»… oppure «custom») e i canali red/green/blue da 0 a 1.
    Torna (esadecimale «#rrggbb» minuscolo, nome del colore di sistema o None); (None, None) per le liste senza colore."""
    if not raw:
        return None, None
    try:
        c = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        m = re.fullmatch(r"#?([0-9a-fA-F]{6})(?:[0-9a-fA-F]{2})?", str(raw).strip())
        return (f"#{m.group(1).lower()}", None) if m else (None, None)
    hx = None
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})(?:[0-9a-fA-F]{2})?", str(c.get("daHexString") or "").strip())
    if m:
        hx = f"#{m.group(1).lower()}"
    elif all(isinstance(c.get(k), (int, float)) for k in ("red", "green", "blue")):
        hx = "#" + "".join(f"{max(0, min(255, round(c[k] * 255))):02x}" for k in ("red", "green", "blue"))
    name = c.get("ckSymbolicColorName") or c.get("daSymbolicColorName")
    name = str(name).lower() if name and str(name).lower() != "custom" else None
    return hx, name


RETRY_TIMEOUT_WAIT = 30   # secondi prima del secondo tentativo dopo un timeout (sostituibile nelle prove)


def _is_timeout(e):
    t = f"{type(e).__name__} {e} {getattr(e, '__cause__', '') or ''}"
    return any(k in t for k in ("Timeout", "timed out", "Request failed to iCloud", "ConnectionError"))


def _reminder_lists(r):
    """Liste proprie e poi quelle condivise CON la persona (pyicloud ≥ 2026.11 le legge dalle zone condivise di CloudKit).
    0.4.1: se l'elenco si interrompe per un timeout dopo aver letto qualche lista, si tengono quelle lette e si segna che
    l'elenco è incompleto (le altre restano sul NAS come sono). Prima ogni timeout nelle zone condivise fermava tutto."""
    got = []
    try:
        for l in r.lists():
            got.append(l)
        return got, True
    except Exception as e:
        if not got or not _is_timeout(e):
            raise
        log(f"promemoria: elenco delle liste interrotto ({type(e).__name__}) dopo {len(got)} liste: le altre restano come sono")
        return got, False


def _list_items(r, l):
    """Promemoria di una lista, con un secondo tentativo dopo un timeout. Si passa la lista intera (non l'id): così una lista
    condivisa si legge nella sua zona, senza rifare la ricerca di tutte le liste."""
    for i in range(2):
        try:
            return retry(lambda: list(r.reminders(l)))
        except Exception as e:
            if i or not _is_timeout(e):
                raise
            time.sleep(RETRY_TIMEOUT_WAIT)


def export_reminders(api, dest, shared=set()):
    out = os.path.join(dest, "Promemoria")
    os.makedirs(out, exist_ok=True)
    r = api.reminders
    lists, complete = retry(lambda: _reminder_lists(r))
    total, done, fetched, failed = 0, set(), [], []
    for l in lists:
        title = getattr(l, "title", None) or getattr(l, "name", None) or l.id
        try:
            items = _list_items(r, l)
        except Exception as e:
            if not _is_timeout(e):
                raise
            # 0.4.1: una lista che non risponde non ferma le altre; i suoi file restano com'erano
            log(f"promemoria: lista «{title}» non letta ({type(e).__name__}): resta com'era")
            failed.append(title)
            continue
        rows = []
        for it in items:
            d = it.model_dump(mode="json") if hasattr(it, "model_dump") else dict(it)
            # avvisi, tag e ripetizioni costano una richiesta l'uno: solo per i promemoria ancora da fare
            for k, fn in () if d.get("completed") else (("avvisi", r.alarms_for), ("tag", r.tags_for), ("ripetizioni", r.recurrence_rules_for)):
                try:
                    d[k] = [x.model_dump(mode="json") if hasattr(x, "model_dump") else str(x) for x in fn(it)]
                except Exception:
                    pass
            rows.append(d)
        fetched.append((l, title, rows))
    # 0.3.0: prima di riscrivere i JSON, i promemoria e le liste che non sono più su iCloud vanno in .cancellati-da-icloud
    import cancellati as C
    if lists and not fetched:
        raise RuntimeError(f"nessuna lista di promemoria letta ({len(failed)} non rispondono)")
    new_lists = {safe(t, "Lista"): {"id": l.id, "ids": {d.get("id") for d in rows if d.get("id")}} for l, t, rows in fetched}
    # liste da non toccare: quelle che non hanno risposto e, se l'elenco è incompleto, tutte quelle che non sono arrivate
    skip = {safe(t, "Lista") for t in failed}
    if not complete:
        skip |= {os.path.splitext(f)[0] for f in os.listdir(out) if f.endswith(".json")} - set(new_lists)
    gone = C.reminders_removed(out, new_lists, dest, skip=skip)
    for l, title, rows in fetched:
        total += len(rows)
        name = safe(title, "Lista")
        done.add(name)
        hx, sysname = list_color(getattr(l, "color", None))
        write_atomic(os.path.join(out, name + ".json"), json.dumps({"lista": title, "id": l.id, "condivisa": l.id in shared,
                                                                    "colore": hx, "colore_sistema": sysname, "promemoria": rows},
                                                                   ensure_ascii=False, indent=1))
        md = [f"# {title}", ""]
        for d in sorted(rows, key=lambda x: (bool(x.get("completed")), str(x.get("due_date") or ""))):
            box = "x" if d.get("completed") else " "
            due = _fmt(d.get("due_date"))
            line = f"- [{box}] {d.get('title') or ''}" + (f" — scadenza {due}" if due else "")
            md.append(line)
            if d.get("desc"):
                md.append("  " + str(d["desc"]).replace("\n", "\n  "))
        write_atomic(os.path.join(out, name + ".md"), "\n".join(md) + "\n")
    for f in os.listdir(out):   # resti di liste sparite che cancellati.py non ha potuto leggere (JSON rotto)
        if os.path.splitext(f)[0] not in done | skip and f.endswith((".json", ".md")):
            os.remove(os.path.join(out, f))
    res = {"liste": len(lists), "promemoria": total, "cancellati": gone,
           "condivise": [getattr(l, "title", None) or l.id for l in lists if l.id in shared]}
    if failed or not complete:
        res["non_lette"] = failed
        res["avviso"] = ("iCloud non ha risposto per " + (", ".join(f"«{t}»" for t in failed) if failed else "")
                         + (" e " if failed and not complete else "") + ("una parte delle liste condivise" if not complete else "")
                         + ": restano come all'ultimo giro riuscito")
    return res


def load_status():
    try:
        with open(STATUS) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def save_status(st):
    try:
        write_atomic(STATUS, json.dumps(st, ensure_ascii=False, indent=1))
    except Exception:
        pass


FOLDERS = {"icloud": "iCloud", "gmail": "Gmail", "outlook": "Outlook"}


def account_dir(acc):
    """Cartella dell'account: quella scelta da iCloud Control (campo folder), altrimenti il nome del servizio
    (iCloud, Gmail, Outlook), altrimenti l'etichetta. L'account iCloud scrive accanto a Note e Promemoria."""
    label = safe(acc.get("folder") or FOLDERS.get(acc.get("type")) or acc.get("label") or "Account", "Account")
    if os.path.isdir(PERSON):
        return os.path.join(PERSON, label)
    if acc.get("type") == "icloud":
        return DEST   # senza il mount della persona l'account iCloud scrive accanto a note e promemoria
    raise RuntimeError("manca il mount /icloud/persona (la cartella della persona)")


def run_account(acc, what):
    """what: insieme di "mail", "cal", "card" ("dav" = calendari e contatti). Aggiorna la voce dell'account in pim-status.json."""
    import accounts_sync as A
    st = load_status()
    rec = st.setdefault("accounts", {}).setdefault(acc["id"], {})
    rec.update(label=acc.get("label"), type=acc.get("type"), email=acc.get("email"))
    # stato «in corso» subito, senza l'errore del giro precedente: la prima copia della posta può durare ore
    rec["running"] = {"what": sorted(what), "since": time.time()}; rec.pop("error", None)
    st.setdefault("accounts", {})[acc["id"]] = rec; save_status(st)
    # 0.2.13: ogni servizio ha il suo errore («errors»: {"mail": "…"}): prima un errore della posta fermava anche calendario e
    # contatti dello stesso giro (24-27/11/2026: contatti fermi 3 giorni per una cartella di posta spostata).
    # «error» resta (tutti gli errori del giro uniti) per le versioni di iCloud Control che non leggono «errors».
    errs = {k: v for k, v in (rec.get("errors") or {}).items()}
    def step(key, label, fn):
        t = time.time()
        try:
            rec[key] = {**fn(), "when": time.time(), "seconds": round(time.time() - t), "ok": True}
            errs.pop(key, None)
            log(f"{acc.get('label')}: {label} {rec[key]}")
        except Exception as e:
            errs[key] = f"{type(e).__name__}: {str(e)[:300]}"
            log(f"{acc.get('label')}: ERRORE {label}: {errs[key]}")
    try:
        base = account_dir(acc)
        rec["dir"] = base
        if "mail" in what and acc.get("mail"):
            step("mail", "posta", lambda: A.sync_mail(acc, base, log))
        if what & {"dav", "cal"} and (acc.get("calendar") or acc.get("ics")):
            step("calendar", "calendario", lambda: A.sync_calendar(acc, base))
        if what & {"dav", "card"} and acc.get("contacts"):
            step("contacts", "contatti", lambda: A.sync_contacts(acc, base))
        if "drive" in what and A.is_oauth(acc):
            dal = drive_in_pausa(acc["id"])
            if acc.get("drive") and dal:   # 0.4.8: pausa decisa da iCloud Control, il giro si salta (OneNote continua)
                rec["drive_pausa"] = dal
                log(f"{acc.get('label')}: drive in pausa da iCloud Control, giro saltato")
            elif acc.get("drive"):
                rec.pop("drive_pausa", None)
                step("drive", "drive", lambda: A.sync_drive(acc, base, log))
            if acc.get("onenote") and acc["oauth"]["provider"] == "microsoft":
                step("onenote", "OneNote", lambda: A.sync_onenote(acc, base, log))
        if A.can_space(acc) and time.time() - ((rec.get("spazio") or {}).get("when") or 0) >= SPACE_INTERVAL:
            # 0.4.6: spazio occupato, a parte dagli errori dei servizi (un permesso mancante non è una sincronizzazione ferma)
            try:
                sp = A.spazio(acc)
                if sp:
                    rec["spazio"] = {**sp, "when": time.time()}; rec.pop("spazio_errore", None)
                    log(f"{acc.get('label')}: spazio {sp['usato']} di {sp['totale']} byte")
                else:
                    rec["spazio"] = {"when": time.time(), "nd": True}
            except Exception as e:
                rec["spazio_errore"] = f"{type(e).__name__}: {str(e)[:200]}"
                log(f"{acc.get('label')}: spazio non letto: {rec['spazio_errore']}")
        import cancellati as C
        rec["da_parte"] = C.pending(base)
        for k in ("mail", "calendar", "contacts", "drive", "onenote"):   # servizio spento nel frattempo: niente errore vecchio
            if k in errs and not (acc.get(k) or (k == "calendar" and acc.get("ics"))):
                errs.pop(k)
    except Exception as e:
        errs["account"] = f"{type(e).__name__}: {str(e)[:300]}"
        log(f"{acc.get('label')}: ERRORE {errs['account']}")
    else:
        errs.pop("account", None)
    if A.is_oauth(acc):   # 0.4.0: stato del collegamento per iCloud Control (ricollega, ultimo rinnovo, permessi concessi)
        try:
            rec["oauth"] = {k: v for k, v in A.token(acc).stato.items() if k != "scope"}
            rec["oauth"]["scope"] = A.token(acc).stato.get("scope", "")
        except Exception as e:
            rec["oauth"] = {"ok": False, "ricollega": True, "error": str(e)[:200]}
    else:
        rec.pop("oauth", None)
    rec["errors"] = errs
    if errs:
        rec["error"] = " · ".join(errs.values())[:600]
        rec["error_when"] = time.time()
    else:
        rec.pop("error", None); rec.pop("error_when", None)
    rec.pop("running", None)
    st2 = load_status(); st2.setdefault("accounts", {})[acc["id"]] = rec
    known = {a["id"] for a in __import__("accounts_sync").load()}
    st2["accounts"] = {k: v for k, v in st2["accounts"].items() if k in known}
    save_status(st2)


def shared_items(api):
    """Cosa è condiviso (vedi condivisi.py). Un errore qui non ferma l'esportazione: si perde solo il colore."""
    import condivisi as C
    out = {}
    for key, fn in (("note", C.notes), ("liste", C.lists), ("drive", C.drive)):
        try:
            v = retry(fn, api)
            if key == "note":
                out["_note_ids"], out["_folder_ids"] = v
            elif key == "liste":
                out["_list_ids"] = v
            else:
                out["drive"] = v
        except Exception as e:
            out.setdefault("errori", {})[key] = f"{type(e).__name__}: {str(e)[:200]}"
            log(f"condivisi ({key}): {out['errori'][key]}")
    return out


def session_mark():
    """0.4.6: impronta (8 cifre esadecimali dello SHA-256, mai il valore) del trust token della sessione di iclouddr.
    Cambia quando la sessione viene rinnovata con un 2FA; i cookie invece si riscrivono di continuo e non servono a capirlo."""
    for f in sorted(glob.glob(os.path.join(SRC_SESSION, "*.session"))):
        try:
            with open(f) as fh:
                t = json.load(fh).get("trust_token")
        except (OSError, ValueError, AttributeError):
            continue
        if t:
            return hashlib.sha256(str(t).encode()).hexdigest()[:8]
    return None


EXPIRED = {"PyiCloudFailedLoginException", "PyiCloud2FARequiredException", "PyiCloudAuthRequiredException", "SessionExpired"}


class SessionExpired(RuntimeError):
    pass


def notes_next(now, st, mark):
    """0.4.6: quando fare il prossimo giro di note e promemoria, dallo stato dell'ultimo giro (pim-status.json).
    Ogni giro riparte dalla sessione di iclouddr: se è valida pyicloud la riusa (/validate) e Apple non scrive niente;
    se è scaduta pyicloud rifà l'accesso col token, Apple chiede il 2FA e manda alla persona l'email «accesso a iCloud da
    un browser web». Appdata Backup riavvia i container ogni notte alle 3 e fino alla 0.4.5 il giro ripartiva a ogni
    avvio: con la sessione di Sofia scaduta dall'11/12/2026, un'email ogni notte alle 03:05. Ora:
    - nessun giro registrato, o sessione diversa da quella dell'ultimo giro fallito (rinnovata da iCloud Control) → subito;
    - ultimo giro fallito per la sessione scaduta, con la stessa sessione → niente nuovi tentativi (inf) fino al rinnovo:
      riprovare darebbe lo stesso errore e un'altra email;
    - altrimenti → all'orario previsto (fine dell'ultimo giro + PIM_INTERVAL), anche dopo un riavvio."""
    last = st.get("finished") or st.get("started")
    if not last:
        return 0
    if not st.get("ok") and mark != st.get("sessione"):
        return 0
    if not st.get("ok") and st.get("sessione_scaduta"):
        return float("inf")
    return last + INTERVAL


def run_once():
    from pyicloud import PyiCloudService
    started = time.time()
    status = {**load_status(), "started": started, "ok": False, "sessione": session_mark()}
    status.pop("error", None); status.pop("sessione_scaduta", None)
    work = None
    try:
        user = username()
        work = session_copy(user)
        api = PyiCloudService(user, password=None, cookie_directory=work)
        if api.requires_2fa or getattr(api, "requires_2sa", False):
            raise SessionExpired("la sessione Apple chiede un nuovo 2FA: rinnovala da iCloud Control (#nome auth)")
        try:   # 0.4.6: spazio del piano iCloud, con la stessa sessione (per iCloud Control); non ferma note e promemoria
            import spazio as SP
            status["spazio"] = {**SP.icloud(api), "when": time.time()}
            log(f"spazio iCloud: {status['spazio']['usato']} di {status['spazio']['totale']} byte")
        except Exception as e:
            log(f"spazio iCloud non letto: {type(e).__name__}: {str(e)[:200]}")
        os.makedirs(DEST, exist_ok=True)
        sh = shared_items(api)
        status["note"] = export_notes(api, DEST, (sh.pop("_note_ids", set()), sh.pop("_folder_ids", set())))
        log(f"note esportate: {status['note']}")
        status["promemoria"] = export_reminders(api, DEST, sh.pop("_list_ids", set()))
        sh.update(note=status["note"].pop("condivise", []), liste=status["promemoria"].pop("condivise", []), when=time.time())
        status["condivisi"] = sh
        log(f"promemoria esportati: {status['promemoria']}")
        import cancellati as C
        status["da_parte"] = C.pending(DEST)   # 0.3.0: cancellati da iCloud e tenuti da parte, in attesa di «Allinea»
        status["ok"] = True
    except Exception as e:
        status["error"] = f"{type(e).__name__}: {str(e)[:300]}"
        status["sessione_scaduta"] = type(e).__name__ in EXPIRED   # 0.4.6: niente nuovi tentativi fino al rinnovo
        log("ERRORE " + status["error"])
        traceback.print_exc(limit=3)
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
        status["finished"] = time.time()
        status["seconds"] = round(status["finished"] - started)
        cur = load_status(); status["accounts"] = cur.get("accounts", status.get("accounts", {}))
        save_status(status)
    return status["ok"]


def log_next_notes(t):
    if t == float("inf"):
        log("note e promemoria fermi: la sessione Apple è scaduta, ripartono da soli quando la rinnovi da iCloud Control")
    elif t > time.time() + 60:
        log(f"note e promemoria: prossimo giro alle {datetime.datetime.fromtimestamp(t):%d/%m %H:%M}")


def main():
    os.umask(0)   # come «New Permissions» di Unraid: cartelle 777 e file 666, leggibili dalle share SMB
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import accounts_sync as A
    if os.environ.get("PIM_ONCE") == "1":
        ok = run_once()
        for acc in A.load():
            run_account(acc, {"mail", "dav", "drive"})
        sys.exit(0 if ok else 1)
    time.sleep(int(os.environ.get("PIM_START_DELAY", "120")))   # lascia partire prima iclouddr
    nxt = {"notes": notes_next(time.time(), load_status(), session_mark())}   # attività → prossimo orario
    log_next_notes(nxt["notes"])
    while True:
        now = time.time()
        if os.path.exists(RUN_NOW):
            try: os.remove(RUN_NOW)
            except OSError: pass
            nxt = {k: 0 for k in nxt}; nxt["notes"] = 0
            log("sincronizzazione chiesta da iCloud Control")
        if nxt["notes"] == float("inf") and session_mark() != load_status().get("sessione"):
            nxt["notes"] = 0; log("sessione Apple rinnovata: riparto con note e promemoria")
        if now >= nxt.get("notes", 0):
            run_once(); nxt["notes"] = notes_next(time.time(), load_status(), session_mark()); log_next_notes(nxt["notes"])
        for acc in A.load():
            todo = set()
            if acc.get("mail") and time.time() >= nxt.get(acc["id"] + ":mail", 0): todo.add("mail")
            if (acc.get("calendar") or acc.get("ics")) and time.time() >= nxt.get(acc["id"] + ":cal", 0): todo.add("cal")
            if acc.get("contacts") and time.time() >= nxt.get(acc["id"] + ":card", 0): todo.add("card")
            if A.is_oauth(acc) and (acc.get("drive") or acc.get("onenote")) and time.time() >= nxt.get(acc["id"] + ":drive", 0): todo.add("drive")
            if todo:
                run_account(acc, todo)
                if "mail" in todo: nxt[acc["id"] + ":mail"] = time.time() + MAIL_INTERVAL
                if "cal" in todo: nxt[acc["id"] + ":cal"] = time.time() + DAV_INTERVAL
                if "card" in todo: nxt[acc["id"] + ":card"] = time.time() + CARD_INTERVAL
                if "drive" in todo: nxt[acc["id"] + ":drive"] = time.time() + DRIVE_INTERVAL
        time.sleep(30)


if __name__ == "__main__":
    main()
