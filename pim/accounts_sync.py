"""Account di posta, calendario e contatti di una persona (iCloud, Gmail, Outlook, altro IMAP), in sola lettura.

Gli account stanno in /config/pim-accounts.json (permessi 600), scritto da iCloud Control:
  {"accounts": [{"id": "icloud", "type": "icloud", "label": "iCloud", "email": "…", "password": "<password per app>",
                 "mail": true, "calendar": true, "contacts": true, "ics": ["https://…"], "exclude": ["Junk"]}]}
Ogni account scrive in <persona>/<label>/: Posta/ (Maildir, niente viene mai cancellato), Calendario/ (un .ics per evento,
una cartella per calendario), Contatti/ (un .vcf per contatto). Le password vanno solo in file temporanei 600 in /tmp.

- Posta: mbsync (isync) in sola lettura: Sync Pull, Remove None, Expunge None. Per Gmail solo «Tutti i messaggi» (la
  cartella con il flag \\All, trovata via IMAP): contiene tutto una volta sola, le etichette non si copiano.
- Calendario e contatti: vdirsyncer, server in sola lettura (read_only), «a wins»: segue il server.
- Calendari con link ICS (Gmail «indirizzo segreto in formato iCal», Outlook «pubblica calendario»): scaricati così come sono.
"""
import imaplib, json, os, re, shutil, subprocess, tempfile, time, urllib.request

ACCOUNTS = os.environ.get("PIM_ACCOUNTS", "/config/pim-accounts.json")
STATE = os.environ.get("PIM_STATE", "/config/pim-state")
# 0.4.5: vdirsyncer passa da vdir.py, che completa il FN vuoto dei contatti iCloud (vcard.py) prima di scriverli.
VDIR = "/opt/pim/venv/bin/python /opt/pim/vdir.py"

PRESETS = {
    "icloud": {"imap": ("imap.mail.me.com", 993), "caldav": "https://caldav.icloud.com/", "carddav": "https://contacts.icloud.com/"},
    # Contatti Gmail: CardDAV di Google con la password per app (provato il 23/11/2026: 207 e 3.672 contatti);
    # {email} viene sostituito con l'indirizzo dell'account.
    "gmail": {"imap": ("imap.gmail.com", 993), "carddav": "https://www.googleapis.com/carddav/v1/principals/{email}/lists/"},
    "outlook": {"imap": ("outlook.office365.com", 993)},   # Outlook.com dal 2024 vuole OAuth: senza, l'accesso viene rifiutato
}


# ---- OAuth (0.4.0): Outlook.com con Microsoft Graph, Gmail/Google con le loro API (oauth.py, microsoft.py, google_api.py)
_TOKENS = {}


def is_oauth(acc):
    return acc.get("auth") == "oauth" and (acc.get("oauth") or {}).get("provider") in ("microsoft", "google")


def token(acc):
    """Un token per account, tenuto per la vita del processo (si rinnova da solo); nuovo se iCloud Control ricollega."""
    import oauth
    o = acc.get("oauth") or {}
    key = (acc["id"], o.get("connected_at"), o.get("client_id"), o.get("client_secret"))
    t = _TOKENS.get(acc["id"])
    if not t or t[0] != key:
        t = _TOKENS[acc["id"]] = (key, oauth.Token(acc))
    return t[1]


def _mod(acc):
    import google_api, microsoft
    return microsoft if acc["oauth"]["provider"] == "microsoft" else google_api


def sync_drive(acc, base, log):
    """One Drive (Outlook) o Google Drive (Gmail), solo con OAuth."""
    m = _mod(acc)
    return m.onedrive(acc, base, log, token(acc)) if m.__name__ == "microsoft" else m.drive(acc, base, log, token(acc))


def can_space(acc):
    """0.4.6: account di cui si legge lo spazio: OAuth (Google, Microsoft) o con password, tranne iCloud (lo legge pim.run_once
    con la sessione Apple: l'IMAP di iCloud Mail conta come usata solo la posta)."""
    return is_oauth(acc) or bool(acc.get("password") and acc.get("type") != "icloud" and acc.get("mail"))


def spazio(acc):
    import spazio as SP
    if is_oauth(acc):
        return SP.onedrive(token(acc)) if acc["oauth"]["provider"] == "microsoft" else SP.google(token(acc))
    host, port = (acc.get("imap_host"), int(acc.get("imap_port") or 993)) if acc.get("imap_host") else PRESETS.get(acc["type"], {}).get("imap", (None, 993))
    if not host:
        return None
    r = SP.imap(host, port, acc["email"], acc["password"])
    if r and acc.get("type") == "gmail":
        r["servizio"] = "google"   # la quota IMAP di Gmail è lo spazio unico di Google (Gmail, Drive, Foto)
    return r


def sync_onenote(acc, base, log):
    if acc["oauth"]["provider"] != "microsoft":
        raise RuntimeError("OneNote c'è solo per gli account Microsoft")
    return _mod(acc).onenote(acc, base, log, token(acc))


def load():
    try:
        return json.load(open(ACCOUNTS)).get("accounts", [])
    except (FileNotFoundError, ValueError):
        return []


def _secret_file(text, tmp):
    p = os.path.join(tmp, "pw")
    with open(p, "w") as f:
        f.write(text)
    os.chmod(p, 0o600)
    return p


def _run(cmd, timeout, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _mutf7(s):
    """Nome di cartella IMAP in UTF-7 modificato (RFC 3501 §5.1.3) → testo normale (es. «Ricevute &AOg-» → «Ricevute è»)."""
    import base64
    out, i = [], 0
    while i < len(s):
        if s[i] == "&":
            j = s.index("-", i)
            if j == i + 1:
                out.append("&")
            else:
                b = s[i + 1:j].replace(",", "/")
                out.append(base64.b64decode(b + "=" * (-len(b) % 4)).decode("utf-16-be"))
            i = j + 1
        else:
            out.append(s[i]); i += 1
    return "".join(out)


def _list_names(data):
    """Risposta di IMAP LIST → [(nome con «/» come separatore, nome grezzo da usare nei comandi, flag)]."""
    out, i = [], 0
    while i < len(data or []):
        raw = data[i]
        if isinstance(raw, tuple):   # nome come letterale IMAP: (intestazione, nome)
            head, name = raw[0].decode("utf-8", "replace"), raw[1].decode("utf-8", "replace")
        elif raw is None:
            i += 1; continue
        else:
            head = raw.decode("utf-8", "replace"); name = None
        mm = re.match(r'\((?P<f>[^)]*)\)\s+(?P<d>"(?:[^"\\]|\\.)*"|NIL)\s*(?P<n>.*)$', head)
        if not mm:
            i += 1; continue
        if name is None:
            n = mm.group("n").strip()
            name = re.sub(r'\\(.)', r'\1', n[1:-1]) if n.startswith('"') and n.endswith('"') else n
        rawname = name
        delim = mm.group("d").strip('"').replace("\\\\", "\\") if mm.group("d") != "NIL" else ""
        name = _mutf7(name)
        if delim and delim != "/":
            name = name.replace(delim, "/")
        out.append((name, rawname, mm.group("f")))
        i += 1
    return out


# 0.4.10: una sola sessione IMAP dice cartelle, conteggi e se qualcosa è cambiato. Prima ogni giro della posta faceva tre
# accessi (LIST per l'elenco, mbsync, poi uno STATUS per cartella): con le 112 cartelle di Simone gli STATUS da soli
# costavano 31 s. Con LIST-STATUS (RFC 5819, iCloud e altri) tutti i conteggi arrivano in un comando (0,9 s); con
# HIGHESTMODSEQ (CONDSTORE, RFC 7162) si vede anche un messaggio letto o spostato, quindi mbsync gira solo sulle cartelle
# cambiate. Senza queste estensioni: STATUS per cartella e mbsync su tutto, come prima.
STATUS_ITEMS = "MESSAGES UIDNEXT UIDVALIDITY HIGHESTMODSEQ"
GIRO_COMPLETO_S = int(os.environ.get("PIM_POSTA_COMPLETA_S", str(6 * 3600)))   # mbsync su tutte le cartelle almeno ogni 6 ore


def _status_attrs(txt):
    """«MESSAGES 149 UIDNEXT 150 …» → {"messaggi", "uidnext", "uidvalidity", "modseq"} (None per ciò che manca)."""
    def num(k):
        m = re.search(k + r" (\d+)", txt)
        return int(m.group(1)) if m else None
    return {"messaggi": num("MESSAGES"), "uidnext": num("UIDNEXT"), "uidvalidity": num("UIDVALIDITY"), "modseq": num("HIGHESTMODSEQ")}


def _status_lines(data):
    """Risposte non etichettate STATUS → {nome grezzo: testo degli attributi}. Un nome come letterale arriva da imaplib come
    (b'{n}', b'nome') con gli attributi nel pezzo successivo."""
    out, pending = {}, None
    for raw in data or []:
        if raw is None:
            continue
        if isinstance(raw, tuple):
            pending = raw[1].decode("utf-8", "replace")
            continue
        t = raw.decode("utf-8", "replace")
        if pending is not None:
            m = re.search(r"\(([^)]*)\)", t)
            if m:
                out[pending] = m.group(1)
            pending = None
            continue
        m = re.match(r'^(?P<n>"(?:[^"\\]|\\.)*"|\S+)\s+\((?P<a>[^)]*)\)\s*$', t)
        if m:
            n = m.group("n")
            n = re.sub(r'\\(.)', r'\1', n[1:-1]) if n.startswith('"') else n
            out[n] = m.group("a")
    return out


def imap_stato(host, port, user, pw, only=None, solo_tutti=False):
    """Stato del server in UNA sessione: {"cartelle": [nomi con «/»], "stati": {nome: attributi}, "completo": bool,
    "list_status": bool, "tutti": nome della cartella Gmail con \\All o None}. only = nomi da contare (Gmail: solo «Tutti i
    messaggi»). None se l'elenco delle cartelle non arriva."""
    m = imaplib.IMAP4_SSL(host, port, timeout=60)
    try:
        m.login(user, pw)
        caps = " ".join(m.capabilities or ())
        ls = "LIST-STATUS" in caps
        items = STATUS_ITEMS if "CONDSTORE" in caps else "MESSAGES UIDNEXT UIDVALIDITY"
        if ls:
            typ, data = m._simple_command("LIST", '""', '"*"', "RETURN", f"(STATUS ({items}))")
            if typ != "OK":
                ls = False
            else:
                _t, data = m._untagged_response(typ, data, "LIST")
                _t, st = m._untagged_response(typ, [None], "STATUS")
                stat = _status_lines(st)
        if not ls:
            typ, data = m.list()
            if typ != "OK":
                return None
            stat = {}
        names = _list_names(data)
        if not names:
            return None
        out = {"cartelle": [n for n, _r, _f in names], "stati": {}, "completo": True, "list_status": ls,
               "tutti": next((n for n, _r, f in names if "\\All" in f), None),
               "tutti_raw": next((r for _n, r, f in names if "\\All" in f), None)}
        for name, rawname, flags in names:
            if "\\Noselect" in flags or "\\NonExistent" in flags or (only is not None and name not in only):
                continue
            if solo_tutti and "\\All" not in flags:   # Gmail: si scarica e si conta solo «Tutti i messaggi»
                continue
            txt = stat.get(rawname)
            if txt is None:   # senza LIST-STATUS, o cartella che non ha risposto nel LIST: STATUS di quella sola
                q = '"' + rawname.replace("\\", "\\\\").replace('"', '\\"') + '"'
                try:
                    typ, r = m.status(q, f"({items})")
                    txt = (r[0] or b"").decode("utf-8", "replace") if typ == "OK" and r and isinstance(r[0], bytes) else ""
                except Exception:
                    txt = ""
            a = _status_attrs(txt)
            if a["messaggi"] is None:
                out["completo"] = False
                continue
            out["stati"][name] = a
        return out
    except Exception:
        return None
    finally:
        try:
            m.logout()
        except Exception:
            pass


def server_counts(host, port, user, pw, only=None):
    """0.3.0, per il Confronto di iCloud Control: quanti messaggi ha ogni cartella SUL SERVER adesso
    ({"completo": bool, "cartelle": {cartella: {"messaggi": n, "uidvalidity": v}}}), in sola lettura."""
    st = imap_stato(host, port, user, pw, only)
    if st is None:
        return {"completo": False, "cartelle": {}, "errore": "elenco delle cartelle non letto"}
    return _counts(st)


def _counts(st):
    return {"completo": st["completo"], "cartelle": {n: {"messaggi": a["messaggi"], "uidvalidity": a["uidvalidity"]} for n, a in st["stati"].items()}}


def cartelle_cambiate(prima, ora):
    """Cartelle (con stato letto) da passare a mbsync: nuove, o con un conteggio, UIDNEXT, UIDVALIDITY o HIGHESTMODSEQ diverso
    dall'ultimo giro riuscito. None = serve il giro su tutte (manca HIGHESTMODSEQ: un messaggio letto non si vedrebbe)."""
    cambiate = []
    for n, a in ora["stati"].items():
        if a.get("modseq") is None:
            return None
        if (prima or {}).get(n) != a:
            cambiate.append(n)
    return cambiate


def _stato_path(acc):
    return os.path.join(STATE, acc["id"], "posta-stato.json")


def _stato_load(acc):
    try:
        with open(_stato_path(acc)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _stato_save(acc, d):
    p = _stato_path(acc)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w") as f:
        json.dump(d, f)
    os.replace(p + ".tmp", p)


def _q(x):
    return '"' + x.replace("\\", "\\\\").replace('"', '\\"') + '"'


def sync_mail(acc, base, log):
    if is_oauth(acc):
        return _mod(acc).mail(acc, base, log, token(acc))
    host, port = (acc.get("imap_host"), int(acc.get("imap_port") or 993)) if acc.get("imap_host") else PRESETS.get(acc["type"], {}).get("imap", (None, 993))
    if not host:
        raise RuntimeError("server IMAP mancante")
    dest = os.path.join(base, "Posta")
    os.makedirs(dest, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="pim-mail-")
    try:
        pw = _secret_file(acc["password"], tmp)
        gmail = acc["type"] == "gmail"
        # 0.4.10: una sessione IMAP prima di mbsync dice cartelle, conteggi e cosa è cambiato dall'ultimo giro riuscito
        st = imap_stato(host, port, acc["email"], acc["password"], solo_tutti=gmail)
        prev = _stato_load(acc)
        patterns = "*"
        if gmail:
            allm = (st or {}).get("tutti_raw")
            if not allm:
                raise RuntimeError("cartella «Tutti i messaggi» di Gmail non trovata (IMAP attivo?)")
            patterns = f'"{allm}"'
        elif st:   # solo le cartelle che il server ha adesso (0.2.13); se l'elenco non riesce resta «*»
            # una riga «Patterns» per cartella: mbsync legge righe di lunghezza limitata (102 cartelle su una riga
            # spezzavano la configurazione) e somma le righe Patterns nell'ordine in cui le trova
            patterns = "\nPatterns ".join(_q(x) for x in st["cartelle"])
        completo_dovuto = (not st or not st["completo"] or not prev.get("stati")
                           or time.time() - (prev.get("completo_ts") or 0) >= GIRO_COMPLETO_S)
        cambiate = None if completo_dovuto else cartelle_cambiate(prev["stati"], st)
        if cambiate is not None and not gmail and cambiate:
            patterns = "\nPatterns ".join(_q(x) for x in cambiate)   # mbsync solo dove il server è cambiato
        excl = "".join(f'Patterns !"{x}"\n' for x in acc.get("exclude", []) if x)   # esclusioni dopo: vince l'ultima riga che corrisponde
        state = os.path.join(STATE, acc["id"], "mbsync")
        os.makedirs(state, exist_ok=True)
        cfg = os.path.join(tmp, "mbsyncrc")
        with open(cfg, "w") as f:
            f.write(f"""IMAPAccount a
Host {host}
Port {port}
User "{acc["email"]}"
PassCmd "cat '{pw}'"
TLSType IMAPS
Timeout 180
PipelineDepth 8

IMAPStore remote
Account a

MaildirStore local
Path "{dest}/"
Inbox "{dest}/INBOX"
SubFolders Verbatim

Channel c
Far :remote:
Near :local:
Patterns {patterns}
{excl}Create Near
Remove None
Expunge None
Sync Pull
SyncState "{state}/"
CopyArrivalDate yes
""")
        os.chmod(cfg, 0o600)
        if cambiate == []:
            fatto = "nessuna"   # niente di nuovo sul server: mbsync non serve, i conteggi sono quelli appena letti
            sc = _counts(st)
        else:
            rc, out = _run(["mbsync", "-c", cfg, "-a"], timeout=6 * 3600)
            if rc != 0:
                raise RuntimeError("mbsync: " + " ".join(out.strip().splitlines()[-3:])[:300])
            fatto = "tutte" if cambiate is None else str(len(cambiate))
            # 0.3.0: quanti messaggi ha il server per cartella, DOPO il giro, per il Confronto di iCloud Control. Le
            # cartelle escluse (Junk…) si contano lo stesso: il Confronto le mostra come «escluse», non come mancanti.
            dopo = imap_stato(host, port, acc["email"], acc["password"], solo_tutti=gmail)
            sc = _counts(dopo) if dopo else {"completo": False, "cartelle": {}, "errore": "elenco delle cartelle non letto"}
        if st:   # base del prossimo confronto: lo stato PRIMA del giro (ciò che arriva durante mbsync si prende al giro dopo)
            _stato_save(acc, {"stati": st["stati"], "when": time.time(),
                              "completo_ts": time.time() if cambiate is None and st["completo"] else prev.get("completo_ts")})
        n = sum(len(fs) for _, _, fs in os.walk(dest) if fs) if os.path.isdir(dest) else 0
        sc["when"] = time.time()
        try:
            inv = os.path.join(os.path.dirname(STATE.rstrip("/")), "inventario")
            os.makedirs(inv, exist_ok=True)
            with open(os.path.join(inv, f"posta-{acc['id']}.json.tmp"), "w", encoding="utf-8") as f:
                json.dump({**sc, "account": acc["id"], "dest": dest, "esclusi": acc.get("exclude", [])}, f, ensure_ascii=False)
            os.replace(os.path.join(inv, f"posta-{acc['id']}.json.tmp"), os.path.join(inv, f"posta-{acc['id']}.json"))
        except OSError:
            pass
        return {"messaggi": n, "server": sum(v["messaggi"] for v in sc["cartelle"].values()), "server_completo": sc["completo"],
                "mbsync": fatto}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _vdir(acc, kind, url, dest, ext):
    tmp = tempfile.mkdtemp(prefix=f"pim-{kind}-")
    try:
        pw = _secret_file(acc["password"], tmp)
        st = os.path.join(STATE, acc["id"], "vdir-" + kind)
        os.makedirs(st, exist_ok=True)
        os.makedirs(dest, exist_ok=True)
        typ = "caldav" if kind == "cal" else "carddav"
        # 0.2.16: per i calendari anche il colore che hanno in Apple (file «color» accanto a «displayname», es. #FF2968FF),
        # letto dal Raccoglitore di famiglia per colorare il suo calendario; le rubriche CardDAV non hanno colore.
        meta = '["displayname", "color"]' if kind == "cal" else '["displayname"]'
        cfg = os.path.join(tmp, "config")
        with open(cfg, "w") as f:
            f.write(f"""[general]
status_path = "{st}/"

[pair p]
a = "remote"
b = "local"
collections = ["from a"]
conflict_resolution = "a wins"
metadata = {meta}

[storage remote]
type = "{typ}"
url = "{url}"
username = "{acc["email"]}"
password.fetch = ["command", "cat", "{pw}"]
read_only = true

[storage local]
type = "filesystem"
path = "{dest}/"
fileext = "{ext}"
""")
        env = {**os.environ, "HOME": tmp}
        # 0.3.0: istantanea a hardlink prima del giro; ciò che il server ha cancellato non sparisce, va in
        # .cancellati-da-icloud accanto a Calendario/Contatti (cancellati.py). Con un giro fallito non si conclude nulla.
        import cancellati as C
        base = os.path.dirname(dest.rstrip("/"))
        snap = C.snapshot(dest, base, kind, ext)
        rc = 1
        try:
            rc, out = _run(["sh", "-c", f'yes | {VDIR} -c "{cfg}" discover && {VDIR} -c "{cfg}" metasync; {VDIR} -c "{cfg}" sync'], timeout=3600, env=env)
        finally:
            gone = C.after_sync(dest, base, kind, ext, snap, rc == 0)
        if rc != 0:
            raise RuntimeError(f"vdirsyncer {kind}: " + " ".join(out.strip().splitlines()[-3:])[:300])
        if kind == "card":
            # 0.4.5: i contatti scritti prima della 0.4.5 con FN vuoto, completati sul posto (stesso etag per vdirsyncer).
            try:
                import vcard
                vcard.ripara_cartella(dest, ext)
            except Exception:
                pass
        n = sum(1 for _, _, fs in os.walk(dest) for x in fs if x.endswith(ext))
        return n, gone
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def sync_calendar(acc, base):
    dest = os.path.join(base, "Calendario")
    res = {}
    url = acc.get("caldav") or PRESETS.get(acc["type"], {}).get("caldav")
    if is_oauth(acc) and acc.get("calendar"):
        res.update(_mod(acc).calendari(acc, base, None, token(acc)))
    elif url and acc.get("password"):
        res["eventi"], res["cancellati"] = _vdir(acc, "cal", url, dest, ".ics")
    links = [u for u in acc.get("ics", []) if u.strip()]
    if links:
        os.makedirs(os.path.join(dest, "Link ICS"), exist_ok=True)
        for i, u in enumerate(links, 1):
            req = urllib.request.Request(u.strip(), headers={"User-Agent": "iclouddr-pim"})
            data = urllib.request.urlopen(req, timeout=120).read()
            if b"BEGIN:VCALENDAR" not in data[:2000]:
                raise RuntimeError(f"il link ICS {i} non restituisce un calendario")
            name = re.search(rb"X-WR-CALNAME:([^\r\n]+)", data)
            fname = re.sub(r'[\\/:*?"<>|]', "_", name.group(1).decode("utf-8", "replace").strip() if name else f"Calendario {i}")[:80]
            with open(os.path.join(dest, "Link ICS", fname + ".ics"), "wb") as f:
                f.write(data)
        res["link_ics"] = len(links)
    if not res:   # 0.4.0: prima tornava {} e il calendario risultava «ok» senza copiare nulla (Gmail e Outlook di Sofia)
        raise RuntimeError("nessun calendario da copiare: collega l'account con OAuth da iCloud Control o aggiungi i link ICS"
                           if acc.get("type") in ("gmail", "outlook") else "nessun calendario da copiare: manca l'indirizzo CalDAV o la password")
    return res


def sync_contacts(acc, base):
    if is_oauth(acc):
        return _mod(acc).contatti(acc, base, None, token(acc))
    url = acc.get("carddav") or PRESETS.get(acc["type"], {}).get("carddav")
    if not url:
        # Prima della 0.2.12 qui tornava {} e il giro risultava «ok» senza copiare nulla (account «in attesa» per sempre).
        raise RuntimeError(f"contatti non disponibili per gli account {acc['type']}: manca l'indirizzo CardDAV")
    if not acc.get("password"):
        raise RuntimeError("manca la password per app")
    n, gone = _vdir(acc, "card", url.format(email=acc["email"]), os.path.join(base, "Contatti"), ".vcf")
    return {"contatti": n, "cancellati": gone}
