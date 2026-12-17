# iclouddr di casa: attesa massima predefinita per ogni richiesta HTTP di iclouddr (mandarons/icloud-drive, icloudpy).
# Senza, una connessione che Apple chiude a metà (CLOSE_WAIT) lascia il giro di iCloud Drive appeso per ore: succedeva
# a un account con 8.571 cartelle da elencare. Con l'attesa massima la richiesta fallisce, iclouddr registra «Sync failed and
# will be retried» e riparte al giro successivo. Le richieste che indicano già un timeout (download dei file) non cambiano.
# ICLOUDDR_HTTP_TIMEOUT="connessione,lettura" in secondi (default 30,120); vuoto o "0" lo spegne.
import os

PAUSA = os.environ.get("ICLOUDDR_PAUSA", "/config/pausa.json")


def pausa_icloud(path=None):
    """0.4.8: da quando iCloud Drive è in pausa (secondi epoch), 0 se non lo è o il file non si legge."""
    try:
        import json as _json
        with open(path or PAUSA) as f:
            d = _json.load(f)
        return float(d.get("icloud") or 0) if isinstance(d, dict) else 0
    except Exception:
        return 0

try:
    _t = os.environ.get("ICLOUDDR_HTTP_TIMEOUT", "30,120").strip()
    if _t and _t != "0":
        _parts = [float(x) for x in _t.split(",")]
        _default = (_parts[0], _parts[1] if len(_parts) > 1 else _parts[0])
        import requests.sessions as _rs

        _orig = _rs.Session.request

        def _request(self, method, url, **kwargs):
            if kwargs.get("timeout") is None:
                kwargs["timeout"] = _default
            return _orig(self, method, url, **kwargs)

        _rs.Session.request = _request
except Exception:   # non deve mai impedire l'avvio di iclouddr
    pass

# 0.2.8: scadenza COMPLESSIVA per la risposta. Il timeout di lettura vale per ogni singola recv: se Apple manda dati a goccia
# (~1 KB/s, visto il 6/11/2026: 4+ minuti sulla stessa connessione, status line mai completa) non scatta mai.
# Se l'intestazione della risposta non arriva entro ICLOUDDR_HTTP_DEADLINE secondi (default 300) la connessione viene chiusa:
# la richiesta fallisce e iclouddr riprova. Vale solo per l'attesa dell'intestazione, non per lo scaricamento del contenuto.
try:
    _dl = float(os.environ.get("ICLOUDDR_HTTP_DEADLINE", "300") or 0)
    if _dl > 0:
        import socket as _socket, threading as _threading
        import urllib3.connection as _uc

        _orig_getresponse = _uc.HTTPConnection.getresponse

        def _getresponse(self, *args, **kwargs):
            sock = getattr(self, "sock", None)
            timer = None
            if sock is not None:
                def _cut():
                    try:
                        sock.shutdown(_socket.SHUT_RDWR)
                    except Exception:
                        pass
                timer = _threading.Timer(_dl, _cut)
                timer.daemon = True
                timer.start()
            try:
                return _orig_getresponse(self, *args, **kwargs)
            finally:
                if timer is not None:
                    timer.cancel()

        _uc.HTTPConnection.getresponse = _getresponse
except Exception:
    pass

# 0.4.4 (punto 7 dell'audit del 5/12/2026): mandarons/icloud-drive costruisce i percorsi locali con
# os.path.join(cartella, unquote(nome)) in cartelle, file e foto. Un nome che contiene «%2F» o «..%2F» (per esempio un file
# messo da un altro in una cartella condivisa) diventava «../../x» e si scriveva fuori dalla cartella della persona.
# Qui «unquote» di quei moduli diventa nome_sicuro(): stessa decodifica, ma «/» diventa «∕» (U+2215, si legge uguale), il
# carattere nullo sparisce e «.» o «..» diventano «_.» e «_..». Sempre attivo, anche con ICLOUDDR_ELENCO=0.
nome_sicuro, _NOMI = None, ()
try:
    import sys as _sys0, importlib.abc as _iabc0
    from urllib.parse import unquote as _uq0

    def nome_sicuro(s, *a, **k):
        n = _uq0(s, *a, **k)
        if not isinstance(n, str):
            return n
        n = n.replace("/", "\u2215").replace("\x00", "")
        return "_" + n if n in (".", "..") else n

    _NOMI = ("src.drive_folder_processing", "src.drive_parallel_download", "src.sync_drive", "src.migration_check",
             "src.photo_path_utils")

    class _NomiFinder(_iabc0.MetaPathFinder):
        _iclouddr = True   # i nostri finder non si cercano a vicenda (sarebbe una ricorsione infinita)

        def find_spec(self, name, path=None, target=None):
            if name not in _NOMI:
                return None
            spec = None
            for f in _sys0.meta_path:
                if not getattr(f, "_iclouddr", False) and hasattr(f, "find_spec"):
                    spec = f.find_spec(name, path, target)
                    if spec:
                        break
            if not spec or not spec.loader:
                return None
            orig_exec = spec.loader.exec_module

            def exec_module(module, _o=orig_exec):
                _o(module)
                if hasattr(module, "unquote"):
                    module.unquote = nome_sicuro

            spec.loader.exec_module = exec_module
            return spec

    _sys0.meta_path.insert(0, _NomiFinder())
except Exception:   # non deve mai impedire l'avvio di iclouddr
    nome_sicuro = None

# 0.2.9: elenco di cosa c'è su iCloud, per l'icona «su iCloud / solo sul NAS» di iCloud Control. A fine giro iclouddr sa già
# quali file locali corrispondono a elementi presenti su iCloud: sync_drive li restituisce, sync_photos li raccoglie nel set
# «files» che passa a _sync_albums_by_configuration. Qui si avvolgono le due funzioni quando il modulo viene importato (il
# codice di mandarons non cambia) e si scrive l'elenco in /config/elenco-icloud-{drive,foto}.json.gz. Con remove_obsolete
# spento i file cancellati da iCloud restano sul NAS: sono quelli che non compaiono nell'elenco. Se una libreria di foto
# non si è potuta leggere, l'elenco delle foto non viene aggiornato (sarebbe incompleto). ICLOUDDR_ELENCO=0 lo spegne.
try:
    if os.environ.get("ICLOUDDR_ELENCO", "1") != "0":
        import sys as _sys, importlib.abc as _iabc

        _ELENCO_DIR = os.environ.get("ICLOUDDR_ELENCO_DIR", "/config")

        # 0.3.0: errori che mandarons ingoia durante il giro (cartella del Drive che non si elenca, file o foto che danno
        # un'eccezione: vengono saltati con «except Exception: pass» e mancano dall'elenco senza che nessuno lo sappia).
        # Se ce n'è almeno uno l'elenco porta «complete»: false e iCloud Control non conta come cancellato ciò che manca.
        # 0.3.1: un errore con il suo percorso (cartella o file del container) rende «da verificare» solo quel percorso e ciò
        # che sta sotto («incomplete_paths»): una cartella condivisa che Apple non lascia elencare (Passwords/<persona> per
        # chi non è il proprietario: 400 a ogni giro) non blocca più il confronto di tutto il Drive. Un errore senza percorso
        # (radice, album di foto) o più di 500 percorsi rendono ancora incompleto tutto l'elenco.
        import threading as _th
        _ERR = {"drive": [], "foto": []}
        _ERR_PATHS = {"drive": set(), "foto": set()}
        _UNPLACED = {"drive": 0, "foto": 0}
        _CUR = _th.local()   # pila delle cartelle che mandarons sta leggendo
        _META = {}   # file del Drive → [dimensione, data di modifica] su iCloud

        def _note_err(kind, what, e, path=None):
            lst = _ERR[kind]
            if len(lst) < 1000:
                lst.append(f"{what}: {type(e).__name__}: {str(e)[:160]}")
            else:
                lst[-1] = f"... e altri ({type(e).__name__})"
            if path:
                _ERR_PATHS[kind].add(path)
            else:
                _UNPLACED[kind] += 1

        def _reset(kind):
            _ERR[kind].clear(); _ERR_PATHS[kind].clear(); _UNPLACED[kind] = 0

        def _dump(kind, files, extra=None):
            import json, gzip, time
            p = os.path.join(_ELENCO_DIR, f"elenco-icloud-{kind}.json.gz")
            tmp = p + ".tmp"
            errs = list(_ERR.get(kind) or [])
            paths = sorted(_ERR_PATHS.get(kind) or [])
            ok = bool(files) and not _UNPLACED.get(kind) and len(paths) <= 500
            d = {"kind": kind, "when": time.time(), "files": sorted(str(x) for x in files),
                 "complete": ok, "errors": errs[:50], "n_errors": len(errs), "version": 2,
                 "incomplete_paths": paths[:500]}
            d.update(extra or {})
            with gzip.open(tmp, "wt", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False)
            os.replace(tmp, p)

        def _wrap_drive(m):
            orig = m.sync_drive

            def sync_drive(*a, **kw):
                _reset("drive"); _META.clear()
                files = orig(*a, **kw)
                try:
                    if files is not None:
                        cfg = kw.get("config") if "config" in kw else (a[0] if a else None)
                        ign = list(((cfg or {}).get("drive") or {}).get("ignore") or [])
                        meta = {k: v for k, v in _META.items() if k in files}
                        _dump("drive", files, {"ignore": ign, "meta": meta})
                except Exception:
                    pass
                return files

            m.sync_drive = sync_drive

        def _npath(destination_path, item):
            try:
                import unicodedata
                from urllib.parse import unquote
                return unicodedata.normalize("NFC", os.path.join(str(destination_path), (nome_sicuro or unquote)(str(getattr(item, "name", "")))))
            except Exception:
                return None

        def _wrap_drive_dir(m):
            """src.drive_sync_directory: dimensione/data di ogni file ed eccezioni sui singoli file."""
            orig = m.collect_file_for_download

            def collect_file_for_download(item, destination_path, filters, ignore, files, config=None, *a, **kw):
                n0 = len(files) if files is not None else 0
                try:
                    r = orig(item, destination_path, filters, ignore, files, config, *a, **kw)
                except Exception as e:
                    _note_err("drive", f"file {getattr(item, 'name', '?')} in {destination_path}", e, _npath(destination_path, item))
                    raise
                try:
                    if files is not None and len(files) > n0:
                        import unicodedata
                        from urllib.parse import unquote
                        lf = unicodedata.normalize("NFC", os.path.join(destination_path, (nome_sicuro or unquote)(item.name)))
                        dm = getattr(item, "date_modified", None)
                        _META[lf] = [getattr(item, "size", None), dm.timestamp() if hasattr(dm, "timestamp") else None]
                except Exception:
                    pass
                return r

            m.collect_file_for_download = collect_file_for_download

            # la cartella che si sta leggendo, per dare un percorso agli errori di get_children
            if hasattr(m, "_process_folder_item"):
                _pfi = m._process_folder_item

                def _process_folder_item(item, destination_path, *a, **kw):
                    st = getattr(_CUR, "stack", None)
                    if st is None:
                        st = _CUR.stack = []
                    st.append(_npath(destination_path, item))
                    try:
                        return _pfi(item, destination_path, *a, **kw)
                    finally:
                        st.pop()

                m._process_folder_item = _process_folder_item
            # cartelle: l'elenco dei figli è DriveNode.get_children (lo usano dir() e drive[nome])
            try:
                from icloudpy.services import drive as _d
                if not getattr(_d.DriveNode.get_children, "_iclouddr", False):
                    _gc = _d.DriveNode.get_children

                    def get_children(self):
                        try:
                            return _gc(self)
                        except Exception as e:
                            st = getattr(_CUR, "stack", None)
                            _note_err("drive", f"cartella {st[-1] if st else getattr(self, 'name', '?')}", e, st[-1] if st else None)
                            raise

                    get_children._iclouddr = True
                    _d.DriveNode.get_children = get_children
            except Exception:
                pass

        def _wrap_album(m):
            """src.album_sync_orchestrator: una foto che dà un'eccezione viene saltata (manca dall'elenco)."""
            orig = m.collect_download_task

            def collect_download_task(photo, *a, **kw):
                try:
                    return orig(photo, *a, **kw)
                except Exception as e:
                    _note_err("foto", f"foto {getattr(photo, 'id', '?')}", e)
                    raise

            m.collect_download_task = collect_download_task

        def _wrap_photos(m):
            orig_sp, orig_alb, cap = m.sync_photos, m._sync_albums_by_configuration, {}

            def albums(*a, **kw):
                cap["files"] = a[5] if len(a) > 5 else kw.get("files")
                cap["failed"] = kw.get("failed_libraries")
                return orig_alb(*a, **kw)

            def sync_photos(*a, **kw):
                cap.clear(); _reset("foto")
                r = orig_sp(*a, **kw)
                try:
                    if cap.get("files") is not None and not cap.get("failed"):
                        _dump("foto", cap["files"])
                except Exception:
                    pass
                return r

            m._sync_albums_by_configuration = albums
            m.sync_photos = sync_photos

        _WRAP = {"src.sync_drive": _wrap_drive, "src.sync_photos": _wrap_photos,
                 "src.drive_sync_directory": _wrap_drive_dir, "src.album_sync_orchestrator": _wrap_album}

        class _ElencoFinder(_iabc.MetaPathFinder):
            _iclouddr = True

            def find_spec(self, name, path=None, target=None):
                if name not in _WRAP:
                    return None
                spec = None
                for f in _sys.meta_path:
                    if not getattr(f, "_iclouddr", False) and hasattr(f, "find_spec"):
                        spec = f.find_spec(name, path, target)
                        if spec:
                            break
                if not spec or not spec.loader:
                    return None
                orig_exec = spec.loader.exec_module

                def exec_module(module, _o=orig_exec, _n=name):
                    _o(module)
                    if nome_sicuro and _n in _NOMI and hasattr(module, "unquote"):   # 0.4.4: src.sync_drive passa di qui
                        module.unquote = nome_sicuro
                    try:
                        _WRAP[_n](module)
                    except Exception:
                        pass

                spec.loader.exec_module = exec_module
                return spec

        _sys.meta_path.insert(0, _ElencoFinder())
except Exception:
    pass

# 0.4.7: un rifiuto di SERVIZIO di Apple non deve mai cancellare la password. Il 16-17/12/2026 Apple rispondeva 503
# («Service Temporarily Unavailable») all'avvio dell'accesso SRP di una persona (gli altri tre, dallo stesso IP, entravano).
# icloudpy trasforma ogni errore di /signin/init in ICloudPyFailedLoginException e la sua CLI `icloud` (cmdline.py) cancella
# allora la password dal portachiavi, stampa «Bad username or password» e torna al prompt «Enter iCloud password»: il rinnovo
# da iCloud Control restava fermo lì e Apple non mandava nessun codice. Qui:
# - nella CLI, un errore di servizio (5xx, 409/421/429/450 o nessun codice HTTP, cioè non «Invalid email/password» con
#   401/403) chiude il comando con un messaggio chiaro e l'uscita 75, SENZA toccare il portachiavi e senza riprovare;
# - la password si cancella solo con un rifiuto vero delle credenziali (anche se una versione futura di icloudpy cambia il
#   punto in cui la cancella, il controllo sta in delete_password_in_keyring);
# - nel giro di sincronizzazione, dopo un errore di servizio l'attesa prima del nuovo tentativo raddoppia da 30 minuti fino
#   a 6 ore (ICLOUDDR_ACCESSO_MAX_S), anche attraverso i riavvii: insistere ogni 30 minuti può tenere vivo il blocco di Apple;
# - lo stato va in /config/accesso-apple.json (dal, ultimo, tentativi, prossimo, codice, errore) per iCloud Control e
#   sparisce appena Apple risponde di nuovo (accesso riuscito o codice richiesto).
ACCESSO_STATO = os.environ.get("ICLOUDDR_ACCESSO_STATO", "/config/accesso-apple.json")
ACCESSO_MIN_S = 1800
try:
    ACCESSO_MAX_S = int(os.environ.get("ICLOUDDR_ACCESSO_MAX_S", "21600") or 21600)
except ValueError:
    ACCESSO_MAX_S = 21600
ACCESSO_USCITA = 75   # EX_TEMPFAIL: «riprova più tardi»


def _errori(e):
    """L'eccezione e quelle che porta con sé (argomenti, causa, contesto)."""
    out, todo, seen = [], [e], set()
    while todo:
        x = todo.pop(0)
        if x is None or id(x) in seen or not isinstance(x, BaseException):
            continue
        seen.add(id(x)); out.append(x)
        todo += [a for a in getattr(x, "args", ()) if isinstance(a, BaseException)]
        todo += [x.__cause__, x.__context__]
    return out


def accesso_codice(e):
    """Codice HTTP della risposta di Apple dentro l'errore, se c'è."""
    for x in _errori(e):
        c = getattr(x, "code", None)
        if isinstance(c, int):
            return c
    return None


def credenziali_rifiutate(e):
    """Vero solo se Apple ha rifiutato l'Apple ID o la password (icloudpy: «Invalid email/password combination.» con 401/403)."""
    if type(e).__name__ != "ICloudPyFailedLoginException":
        return False
    msg = str(e.args[0]) if getattr(e, "args", None) else str(e)
    return msg.startswith("Invalid email/password") and accesso_codice(e) in (401, 403)


def errore_servizio(e):
    """Vero se l'accesso è fallito per un problema di Apple (non della password): 5xx, 409, 421, 429, 450 o nessun codice."""
    n = type(e).__name__
    c = accesso_codice(e)
    if n == "ICloudPyFailedLoginException":
        return not credenziali_rifiutate(e) and (c is None or c >= 500 or c in (409, 421, 429, 450))
    if n == "ICloudPyAPIResponseException":
        return c is not None and (c >= 500 or c in (409, 429))
    return False


def accesso_attesa(n):
    """Attesa prima del tentativo dopo l'n-esimo errore di servizio consecutivo: 30 min, 1 h, 2 h, 4 h, poi 6 h."""
    return int(min(ACCESSO_MIN_S * 2 ** max(n - 1, 0), ACCESSO_MAX_S))


def accesso_stato():
    import json
    try:
        with open(ACCESSO_STATO, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def accesso_segna(e, now=None):
    """Registra un errore di servizio e ritorna lo stato aggiornato."""
    import json, time
    now = time.time() if now is None else now
    st = accesso_stato()
    n = int(st.get("tentativi") or 0) + 1
    st = {"dal": st.get("dal") or now, "ultimo": now, "tentativi": n, "prossimo": now + accesso_attesa(n),
          "codice": accesso_codice(e), "errore": f"{type(e).__name__}: {str(e)[:200]}"}
    try:
        tmp = ACCESSO_STATO + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(tmp, ACCESSO_STATO)
    except OSError:
        pass
    return st


def accesso_pulisci():
    try:
        os.remove(ACCESSO_STATO)
    except OSError:
        pass


def accesso_messaggio(e):
    c = accesso_codice(e)
    return ("ICLOUDDR: Apple al momento rifiuta l'accesso" + (f" (HTTP {c})" if c else "") +
            ": non è un problema di password, la password salvata resta com'è. Nessun codice in arrivo: riprova più tardi.")


try:
    import sys as _sys2, importlib.abc as _iabc2

    def _wrap_cmdline(m):
        orig_svc, utils = m.ICloudPyService, m.utils

        def ICloudPyService(*a, **kw):
            try:
                api = orig_svc(*a, **kw)
            except Exception as e:
                if errore_servizio(e):
                    accesso_segna(e)
                    print(accesso_messaggio(e), file=_sys2.stderr, flush=True)
                    raise SystemExit(ACCESSO_USCITA)
                raise
            accesso_pulisci()
            return api

        class _Utils:
            def __getattr__(self, name):
                return getattr(utils, name)

            def delete_password_in_keyring(self, username, *a, **kw):
                err = _sys2.exc_info()[1]
                if err is not None and not credenziali_rifiutate(err):
                    print("ICLOUDDR: password non cancellata: Apple non l'ha rifiutata (" + type(err).__name__ + ")",
                          file=_sys2.stderr, flush=True)
                    return None
                return utils.delete_password_in_keyring(username, *a, **kw)

        m.ICloudPyService = ICloudPyService
        m.utils = _Utils()

    def _wrap_sync(m):
        if hasattr(m, "_handle_auth_transport_error"):
            orig_h = m._handle_auth_transport_error

            def _handle_auth_transport_error(config, username, sync_state, error, *a, **kw):
                if not errore_servizio(error):
                    return orig_h(config, username, sync_state, error, *a, **kw)
                st = accesso_segna(error)
                old = getattr(m, "_AUTH_BACKOFF_FLOOR_SEC", ACCESSO_MIN_S)
                m._AUTH_BACKOFF_FLOOR_SEC = max(old, accesso_attesa(st["tentativi"]))
                try:
                    return orig_h(config, username, sync_state, error, *a, **kw)
                finally:
                    m._AUTH_BACKOFF_FLOOR_SEC = old

            m._handle_auth_transport_error = _handle_auth_transport_error
        if hasattr(m, "_authenticate_and_get_api"):
            orig_a = m._authenticate_and_get_api

            def _authenticate_and_get_api(*a, **kw):
                api = orig_a(*a, **kw)
                accesso_pulisci()   # Apple ha risposto: accesso riuscito o codice richiesto
                return api

            m._authenticate_and_get_api = _authenticate_and_get_api

    # 0.4.8: pausa di iCloud Drive decisa da iCloud Control («metti un selettore per mettere in pausa la sync dei drive»).
    # /config/pausa.json {"icloud": <da quando>, "accounts": {"<id>": <da quando>}}: con «icloud» il giro di iCloud Drive si
    # salta come fa mandarons quando manca il file-segnale del mount (attesa rimessa all'intervallo pieno, niente accessi in
    # più); le foto continuano. Gli account (Google Drive, OneDrive) li salta il modulo PIM. File assente o illeggibile =
    # nessuna pausa: un errore qui non deve mai fermare la sincronizzazione.
    def _wrap_pausa(m):
        if not hasattr(m, "_perform_drive_sync"):
            return
        orig_d = m._perform_drive_sync

        def _perform_drive_sync(config, api, sync_state, drive_sync_interval, *a, **kw):
            dal = pausa_icloud()
            if dal:
                try:
                    import datetime as _dt
                    m.LOGGER.info(f"Drive in pausa da iCloud Control (dal {_dt.datetime.fromtimestamp(dal):%d/%m %H:%M}): giro saltato")
                except Exception:
                    pass
                sync_state.drive_time_remaining = drive_sync_interval
                return None
            return orig_d(config, api, sync_state, drive_sync_interval, *a, **kw)

        m._perform_drive_sync = _perform_drive_sync

    # 0.4.9: dall'11/12/2026 Apple risponde 503 a POST idmsa.apple.com/appleauth/auth/signin/init se manca l'intestazione
    # X-Apple-Frame-Id (stesso valore di X-Apple-OAuth-State). Colpisce solo chi deve rifare l'accesso con password e codice:
    # le sessioni già aperte continuano (Sofia dal 16/12, gli altri tre no). Stessa correzione di icloud_photos_downloader
    # 1.36.2 e iCloud3 3.8.3. icloudpy 0.12.0 costruisce tutte le intestazioni di accesso in _get_auth_headers.
    def _wrap_base(m):
        cls = getattr(m, "ICloudPyService", None)
        if cls is None or not hasattr(cls, "_get_auth_headers") or getattr(cls._get_auth_headers, "_frame_id", False):
            return
        orig_h = cls._get_auth_headers

        def _get_auth_headers(self, overrides=None):
            h = orig_h(self, overrides)
            if h.get("X-Apple-OAuth-State") and not h.get("X-Apple-Frame-Id"):
                h["X-Apple-Frame-Id"] = h["X-Apple-OAuth-State"]
            return h

        _get_auth_headers._frame_id = True
        cls._get_auth_headers = _get_auth_headers

    def _wrap_sync_tutto(m):
        _wrap_sync(m)
        _wrap_pausa(m)

    _WRAP2 = {"icloudpy.cmdline": _wrap_cmdline, "src.sync": _wrap_sync_tutto, "icloudpy.base": _wrap_base}

    class _AccessoFinder(_iabc2.MetaPathFinder):
        _iclouddr = True

        def find_spec(self, name, path=None, target=None):
            if name not in _WRAP2:
                return None
            spec = None
            for f in _sys2.meta_path:
                if not getattr(f, "_iclouddr", False) and hasattr(f, "find_spec"):
                    spec = f.find_spec(name, path, target)
                    if spec:
                        break
            if not spec or not spec.loader:
                return None
            orig_exec = spec.loader.exec_module

            def exec_module(module, _o=orig_exec, _n=name):
                _o(module)
                try:
                    _WRAP2[_n](module)
                except Exception:
                    pass

            spec.loader.exec_module = exec_module
            return spec

    _sys2.meta_path.insert(0, _AccessoFinder())
except Exception:   # non deve mai impedire l'avvio di iclouddr
    pass
