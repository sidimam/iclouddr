"""Cancellati da iCloud (0.3.0): ciò che il cloud ha cancellato non sparisce più dal NAS, va da parte.

Fino alla 0.2.17 note, promemoria, calendari e contatti erano una copia esatta del cloud: una nota cancellata su iCloud
spariva anche dal NAS al giro dopo, senza cestino. Ora, prima di togliere qualcosa dalla copia, lo si sposta in

    <base>/.cancellati-da-icloud/<ambito>/<AAAA-MM-GG_HHMMSS>/<percorso originale relativo a base>

con un manifest.json accanto (posto d'origine, id, titolo, quando). Niente viene cancellato qui: iCloud Control lo
mostra nel Confronto e, quando Simone lo chiede («Allinea a iCloud»), lo porta nel cestino con la sua retention.

Ambiti: note e promemoria (base = cartella PIM della persona), calendario e contatti (base = cartella dell'account).
La cartella comincia con il punto: il Raccoglitore e l'indice di iCloud Control non la leggono come dati veri.
"""
import datetime, json, os, re, shutil, time

DIRNAME = ".cancellati-da-icloud"
SNAPDIR = ".istantanea"


class ElencoSospetto(RuntimeError):
    """Il cloud ha risposto con un elenco vuoto mentre il NAS ne ha una copia: non si tocca nulla."""


def _jload(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def _stamp(now=None):
    return datetime.datetime.fromtimestamp(now or time.time()).strftime("%Y-%m-%d_%H%M%S")


class Lotto:
    """Gli elementi messi da parte in un giro, per un ambito: una cartella con la data e il suo manifest.json."""

    def __init__(self, base, ambito, now=None):
        self.base, self.ambito = base, ambito
        self.now = now or time.time()
        self.dir = os.path.join(base, DIRNAME, ambito, _stamp(self.now))
        self.items = []

    def _dest(self, rel):
        d = os.path.join(self.dir, rel)
        if os.path.exists(d):   # stesso nome nello stesso giro (raro): un suffisso, mai sovrascrivere
            root, ext = os.path.splitext(d)
            i = 2
            while os.path.exists(f"{root} ({i}){ext}"):
                i += 1
            d = f"{root} ({i}){ext}"
        os.makedirs(os.path.dirname(d), exist_ok=True)
        return d

    def move(self, path, info=None, extra=()):
        """Sposta un file (e i suoi allegati) dalla copia al lotto; info = id, titolo… per il manifest."""
        rel = os.path.relpath(path, self.base)
        d = self._dest(rel)
        os.replace(path, d)
        moved_extra = []
        for x in extra:
            if os.path.exists(x):
                xr = os.path.relpath(x, self.base)
                xd = self._dest(xr)
                shutil.copy2(x, xd)   # gli allegati possono servire anche ad altre note: copia, non spostamento
                moved_extra.append(os.path.relpath(xd, self.dir))
        self.items.append({**(info or {}), "orig": rel, "file": os.path.relpath(d, self.dir), "allegati": moved_extra})
        return d

    def write(self, rel, text, info=None):
        """Scrive un elemento che non è un file a sé (un promemoria dentro la lista) come file del lotto."""
        d = self._dest(rel)
        with open(d, "w", encoding="utf-8") as f:
            f.write(text)
        self.items.append({**(info or {}), "orig": rel, "file": os.path.relpath(d, self.dir)})
        return d

    def close(self):
        """Scrive il manifest; un lotto vuoto non lascia cartelle. Torna il numero di elementi."""
        if not self.items:
            return 0
        os.makedirs(self.dir, exist_ok=True)
        m = {"ambito": self.ambito, "quando": self.now, "base": self.base, "elementi": self.items}
        tmp = os.path.join(self.dir, "manifest.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=1)
        os.replace(tmp, os.path.join(self.dir, "manifest.json"))
        return len(self.items)


# ---- note ---------------------------------------------------------------------------------------------------------
_ASSET_RE = re.compile(r'(?:src|href)="([^"]*_allegati/[^"]+)"')


def note_assets(html_path):
    """Allegati citati da una nota esportata (percorsi relativi verso la cartella _allegati)."""
    try:
        txt = _read(html_path)
    except OSError:
        return []
    out = []
    for m in _ASSET_RE.findall(txt):
        if "://" in m:
            continue
        p = os.path.normpath(os.path.join(os.path.dirname(html_path), m.replace("%20", " ")))
        if p not in out:
            out.append(p)
    return out


def notes_removed(old_out, new_ids, base, now=None):
    """Note che erano nell'esportazione precedente (old_out, con il suo indice.json) e non ci sono più su iCloud:
    le sposta nel lotto prima che la cartella vecchia venga tolta. new_ids = id presenti ora (anche protette e fallite).
    Torna il numero di note messe da parte."""
    try:
        old = _jload(os.path.join(old_out, "indice.json"))
    except (OSError, ValueError):
        return 0
    prev = (old.get("note") or [])
    if prev and not new_ids:
        raise ElencoSospetto(f"iCloud non ha restituito nessuna nota, il NAS ne ha {len(prev)}: esportazione non sostituita")
    lot = Lotto(base, "note", now)
    for e in prev:
        if e.get("id") in new_ids or not e.get("file"):
            continue
        p = os.path.join(old_out, e["file"])
        if os.path.isfile(p):
            lot.move(p, {"id": e.get("id"), "titolo": e.get("title"), "cartella": e.get("folder"),
                         "modificata": e.get("modified"), "orig_rel": os.path.join("Note", e["file"])},
                     extra=note_assets(p))
    # il percorso d'origine per iCloud Control è quello nella cartella Note, non in Note.old
    for it in lot.items:
        it["orig"] = it.pop("orig_rel", it["orig"])
    return lot.close()


# ---- promemoria ---------------------------------------------------------------------------------------------------
def reminders_removed(out, new_lists, base, now=None, skip=()):
    """new_lists: {nome file senza estensione: {"id": id lista, "ids": set(id promemoria)}} di questo giro.
    Confronta con i JSON già sul NAS: i promemoria spariti (non spostati in un'altra lista) e le liste sparite vanno
    nel lotto. Va chiamata PRIMA di riscrivere i JSON. Torna il numero di elementi messi da parte.
    skip (0.4.1): liste che questo giro non ha potuto leggere; restano come sono, con tutti i loro promemoria."""
    if not os.path.isdir(out):
        return 0
    olds = {}
    for f in os.listdir(out):
        if f.endswith(".json"):
            try:
                olds[f[:-5]] = _jload(os.path.join(out, f))
            except (OSError, ValueError):
                continue
    if olds and not new_lists:
        raise ElencoSospetto(f"iCloud non ha restituito nessuna lista di promemoria, il NAS ne ha {len(olds)}")
    alive = set().union(*[v["ids"] for v in new_lists.values()]) if new_lists else set()
    lot = Lotto(base, "promemoria", now)
    for name, d in olds.items():
        if name in skip:
            continue
        jp = os.path.join(out, name + ".json")
        rel = os.path.relpath(jp, base)
        gone = [r for r in d.get("promemoria") or [] if r.get("id") and r["id"] not in alive]
        keep = {k: v for k, v in d.items() if k != "promemoria"}
        for r in gone:
            lot.write(os.path.join(os.path.dirname(rel), name, f"{_safe_id(r['id'])}.json"),
                      json.dumps({**keep, "promemoria": [r]}, ensure_ascii=False, indent=1),
                      {"id": r["id"], "titolo": r.get("title"), "lista": d.get("lista"), "tipo": "promemoria",
                       "lista_file": rel})
        if name in new_lists:
            continue   # la lista c'è ancora: il suo JSON lo riscrive l'esportazione
        # lista sparita (cancellata o rinominata). Vuota: la lista stessa va da parte. Con promemoria: quelli spariti
        # sono già nel lotto, quelli vivi sono in un'altra lista; i file della lista vecchia si tolgono (il .md è solo
        # la versione da leggere del .json).
        renamed = d.get("id") and d.get("id") in {v.get("id") for v in new_lists.values()}
        if not d.get("promemoria") and not renamed:
            lot.move(jp, {"id": d.get("id"), "titolo": d.get("lista"), "tipo": "lista"})
        for ext in (".json", ".md"):
            p = os.path.join(out, name + ext)
            if os.path.exists(p):
                os.remove(p)
    return lot.close()


def _safe_id(s):
    return re.sub(r"[^A-Za-z0-9._-]", "_", str(s))[:80]


# ---- calendari e contatti (vdirsyncer) ------------------------------------------------------------------------------
def snapshot(dest, base, kind, ext):
    """Prima di vdirsyncer: un'istantanea a hardlink di tutti i file della copia (nessuna copia vera dei dati).
    vdirsyncer riscrive un file cambiato con un file nuovo (rinomina), quindi l'istantanea tiene il contenuto vecchio."""
    snap = os.path.join(base, DIRNAME, SNAPDIR + "-" + kind)
    shutil.rmtree(snap, ignore_errors=True)
    if not os.path.isdir(dest):
        return snap
    for root, _dirs, files in os.walk(dest):
        for f in files:
            if not f.endswith(ext):
                continue
            src = os.path.join(root, f)
            d = os.path.join(snap, os.path.relpath(src, dest))
            os.makedirs(os.path.dirname(d), exist_ok=True)
            try:
                os.link(src, d)
            except OSError:   # share senza hardlink: copia (file piccoli)
                shutil.copy2(src, d)
    return snap


def _vtitle(path, ext):
    key = "SUMMARY" if ext == ".ics" else "FN"
    try:
        for line in _read(path).splitlines():
            if line.upper().startswith(key + ":") or line.upper().startswith(key + ";"):
                return line.split(":", 1)[1].strip()[:200]
    except OSError:
        pass
    return None


def after_sync(dest, base, kind, ext, snap, ok, now=None):
    """Dopo vdirsyncer. Se il giro è riuscito, ciò che era nell'istantanea e non è più nella copia è stato cancellato
    dal server: va nel lotto. Se il giro è fallito non si conclude nulla. L'istantanea si toglie sempre.
    Torna il numero di elementi messi da parte."""
    n = 0
    try:
        if ok and os.path.isdir(snap):
            ambito = "calendario" if kind == "cal" else "contatti"
            lot = Lotto(base, ambito, now)
            for root, _dirs, files in os.walk(snap):
                for f in files:
                    s = os.path.join(root, f)
                    rel_in = os.path.relpath(s, snap)
                    live = os.path.join(dest, rel_in)
                    if os.path.exists(live):
                        continue
                    coll = rel_in.split(os.sep)[0]
                    target = os.path.join(dest, rel_in)   # posto d'origine
                    d = lot._dest(os.path.relpath(target, base))
                    os.replace(s, d)
                    lot.items.append({"orig": os.path.relpath(target, base), "file": os.path.relpath(d, lot.dir),
                                      "titolo": _vtitle(d, ext), "raccolta": _coll_name(dest, coll), "id": f[:-len(ext)]})
            n = lot.close()
    finally:
        shutil.rmtree(snap, ignore_errors=True)
    return n


def _coll_name(dest, coll):
    try:
        return _read(os.path.join(dest, coll, "displayname")).strip() or coll
    except OSError:
        return coll


def pending(base):
    """Riepilogo di ciò che è da parte sotto base: {ambito: numero di elementi}."""
    out = {}
    root = os.path.join(base, DIRNAME)
    if not os.path.isdir(root):
        return out
    for amb in os.listdir(root):
        if amb.startswith("."):
            continue
        for lot in os.listdir(os.path.join(root, amb)):
            try:
                m = _jload(os.path.join(root, amb, lot, "manifest.json"))
                out[amb] = out.get(amb, 0) + len(m.get("elementi") or [])
            except (OSError, ValueError):
                continue
    return out
