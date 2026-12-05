"""Scrittura sicura sul NAS per gli account OAuth (0.4.0): nomi di file, Maildir, raccolte di calendari e contatti.

I nomi arrivano dal cloud (cartelle di posta, file di OneDrive e Google Drive, calendari): ogni pezzo di percorso passa da
`nome()`, che toglie separatori, «..», caratteri di controllo e caratteri non ammessi dalle share SMB; `dentro()` controlla
che il percorso finale resti sotto la cartella di destinazione (niente uscite con link simbolici o nomi furbi).
"""
import hashlib, os, re, time

import cancellati as C

_BAD = re.compile(r'[\x00-\x1f\x7f\\/:*?"<>|]')


def nome(s, ripiego="senza nome", maxlen=120):
    s = _BAD.sub("_", str(s or "")).strip().strip(".")
    s = re.sub(r"\s+", " ", s)
    if not s or s in (".", ".."):
        s = ripiego
    if len(s.encode("utf-8")) > maxlen * 2:   # nomi lunghissimi: taglio con un pezzo di hash per non creare doppioni
        h = hashlib.sha1(s.encode()).hexdigest()[:8]
        s = s[:maxlen].rstrip() + "~" + h
    return s


def dentro(base, *parti):
    """base/parte1/parte2… con ogni parte ripulita; errore se il risultato esce da base."""
    p = os.path.join(base, *[nome(x) for x in parti])
    rb, rp = os.path.realpath(base), os.path.realpath(p)
    if rp != rb and not rp.startswith(rb + os.sep):
        raise RuntimeError("percorso fuori dalla cartella di destinazione")
    return p


def scrivi(path, data, mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
    os.replace(tmp, path)
    if mtime:
        try: os.utime(path, (mtime, mtime))
        except OSError: pass


# ---- posta (Maildir, come mbsync) ------------------------------------------------------------------------------------
def maildir(dest, cartella):
    """Cartella Maildir dest/<cartella con «/»> con cur, new e tmp."""
    parti = [p for p in cartella.split("/") if p]
    d = dentro(dest, *parti) if parti else dest
    for s in ("cur", "new", "tmp"):
        os.makedirs(os.path.join(d, s), exist_ok=True)
    return d


def messaggio(md, chiave, data, quando, letto):
    """Scrive un messaggio in md/cur. Nome stabile dalla chiave del fornitore: riscrivere lo stesso messaggio non crea doppioni."""
    h = hashlib.sha1(chiave.encode()).hexdigest()[:20]
    fn = f"{int(quando or time.time())}.{h}.oauth:2,{'S' if letto else ''}"
    tmp = os.path.join(md, "tmp", fn)
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, os.path.join(md, "cur", fn))
    if quando:
        try: os.utime(os.path.join(md, "cur", fn), (quando, quando))
        except OSError: pass
    return fn


def message_ids(md):
    """Message-ID dei messaggi già nella cartella (per non riscaricare ciò che mbsync ha già copiato con IMAP)."""
    out = set()
    for s in ("cur", "new"):
        d = os.path.join(md, s)
        if not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            try:
                with open(os.path.join(d, f), "rb") as h:
                    head = h.read(65536).split(b"\r\n\r\n", 1)[0].split(b"\n\n", 1)[0]
            except OSError:
                continue
            m = re.search(rb"(?im)^message-id:\s*(<[^>\r\n]+>)", head)
            if m:
                out.add(m.group(1).decode("utf-8", "replace").strip())
    return out


def conta(dest):
    return sum(len(fs) for dp, _d, fs in os.walk(dest) if dp.endswith((os.sep + "cur", os.sep + "new"))) if os.path.isdir(dest) else 0


# ---- calendari e contatti --------------------------------------------------------------------------------------------
def _uid(text):
    m = re.search(r"(?im)^UID[;:](?:[^:\r\n]*:)?([^\r\n]+)", text)
    return m.group(1).strip() if m else None


def esistenti(dest, coll, ext):
    """Elementi già sul NAS di una raccolta che questo giro non è riuscito a leggere: si riscrivono uguali (niente «da parte»)."""
    d = os.path.join(dest, nome(coll)); out = []
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if f.endswith(ext):
                with open(os.path.join(d, f), encoding="utf-8", errors="replace", newline="") as h:
                    out.append(h.read())
    return out


TENUTE = {"Link ICS"}   # cartelle di Calendario che non sono raccolte del server (i calendari pubblicati con un link)
SAFE_UID = re.compile(r"^[A-Za-z0-9_.\-+@]+$")   # come vdirsyncer: con questi caratteri il nome del file è l'UID


def raccolte(dest, base, kind, ext, colls):
    """Scrive la copia completa di calendari (kind "cal", ext ".ics") o contatti ("card", ".vcf"):
    colls = {cartella: {"displayname": …, "color": …, "items": [testo, …]}}.
    Ciò che c'era e non c'è più va da parte (cancellati.py), come con vdirsyncer. Un file con lo stesso UID tiene il suo nome
    (passare da password a OAuth non fa sembrare tutto cancellato e riaggiunto). Torna (numero di elementi, messi da parte)."""
    os.makedirs(dest, exist_ok=True)
    totale = sum(len(c["items"]) for c in colls.values())
    vecchi = sum(1 for _r, _d, fs in os.walk(dest) for f in fs if f.endswith(ext))
    if totale == 0 and vecchi:
        raise C.ElencoSospetto(f"il server non ha restituito nessun elemento e il NAS ne ha {vecchi}: non tocco nulla")
    snap = C.snapshot(dest, base, kind, ext)
    ok = False
    try:
        for coll, c in colls.items():
            d = dentro(dest, coll)
            os.makedirs(d, exist_ok=True)
            esistenti = {}
            for f in os.listdir(d):
                if f.endswith(ext):
                    try:
                        with open(os.path.join(d, f), encoding="utf-8", errors="replace") as h:
                            u = _uid(h.read())
                        if u: esistenti[u] = f
                    except OSError:
                        pass
            tenere = set()
            for text in c["items"]:
                u = _uid(text) or hashlib.sha1(text.encode()).hexdigest()
                fn = esistenti.get(u) or ((u if SAFE_UID.match(u) and len(u) < 150 else hashlib.sha1(u.encode()).hexdigest()) + ext)
                while fn in tenere:   # due elementi con lo stesso UID (eccezioni di una ricorrenza): nomi distinti
                    fn = fn[:-len(ext)] + "-" + hashlib.sha1(text.encode()).hexdigest()[:6] + ext
                tenere.add(fn)
                p = os.path.join(d, fn)
                try:
                    with open(p, encoding="utf-8", errors="replace", newline="") as h:
                        same = h.read() == text
                except OSError:
                    same = False
                if not same:
                    scrivi(p, text)
            for f in os.listdir(d):
                if f.endswith(ext) and f not in tenere:
                    os.remove(os.path.join(d, f))   # resta nell'istantanea: after_sync lo mette da parte
            for k in ("displayname", "color"):
                if c.get(k):
                    scrivi(os.path.join(d, k), c[k])
        for coll in os.listdir(dest):   # raccolte sparite dal server: i loro elementi vanno da parte
            pd = os.path.join(dest, coll)
            if os.path.isdir(pd) and not coll.startswith(".") and coll not in TENUTE and coll not in {nome(x) for x in colls}:
                for f in os.listdir(pd):
                    if f.endswith(ext):
                        os.remove(os.path.join(pd, f))
        ok = True
    finally:
        gone = C.after_sync(dest, base, kind, ext, snap, ok)
    return totale, gone
