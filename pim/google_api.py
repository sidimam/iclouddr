"""Gmail e Google con OAuth (0.4.0): posta, Google Drive, calendari e contatti, in sola lettura, senza password per le app.

Cartella dell'account (di solito <persona>/Gmail):
  Posta/[Gmail]/Tutti i messaggi/   la stessa cartella della copia IMAP: i messaggi già scaricati con la password per le app
                                    non si riscaricano (confronto per Message-ID al primo giro); spam e cestino esclusi come
                                    in «Tutti i messaggi»; niente viene mai cancellato
  Google Drive/<percorso>           «Il mio Drive»: Documenti, Fogli, Presentazioni e Disegni esportati in .docx, .xlsx, .pptx,
                                    .pdf; un file cancellato o spostato su Drive resta sul NAS
  Calendario/<calendario>/*.ics     CalDAV di Google (apidata.googleusercontent.com) con il token, file .ics originali
  Contatti/default/*.vcf            CardDAV di Google con il token (stessa cartella e stessi nomi della copia con password)
"""
import base64, hashlib, json, os, re, time, urllib.parse
import xml.etree.ElementTree as ET

import oauth as O
import scrivi as S
from microsoft import _state, _save, _ts, inventario

GM = "https://gmail.googleapis.com/gmail/v1/users/me"
DR = "https://www.googleapis.com/drive/v3"
CAL = "https://www.googleapis.com/calendar/v3"
CALDAV = "https://apidata.googleusercontent.com/caldav/v2/"
CARDDAV = "https://www.googleapis.com/carddav/v1/principals/{email}/lists/"
ALL_MAIL = ("Tutti i messaggi", "All Mail", "Alle Nachrichten", "Tous les messages", "Todos", "Todos los mensajes", "Alle berichten")


def _google_pages(tok, url, params, key):
    p = dict(params)
    while True:
        d = O.call(tok, url, params=p)
        for x in d.get(key, []):
            yield x
        if not d.get("nextPageToken"):
            return
        p["pageToken"] = d["nextPageToken"]


# ---- posta -------------------------------------------------------------------------------------------------------------
def _cartella_tutti(dest):
    for dp, dirs, _fs in os.walk(dest):
        if "cur" in dirs and os.path.basename(dp) in ALL_MAIL:
            return os.path.relpath(dp, dest).replace(os.sep, "/")
    return "[Gmail]/Tutti i messaggi"


def mail(acc, base, log, tok):
    dest = os.path.join(base, "Posta")
    os.makedirs(dest, exist_ok=True)
    rel = _cartella_tutti(dest); md = S.maildir(dest, rel)
    sp, st = _state(acc, "google-posta.json"); ids = set(st.get("ids", []))
    tutti = [m["id"] for m in _google_pages(tok, f"{GM}/messages", {"maxResults": 500, "includeSpamTrash": "false"}, "messages")]
    nuovi = [i for i in tutti if i not in ids]
    noti = S.message_ids(md) if (nuovi and not ids and S.conta(md)) else None   # primo giro dopo la copia IMAP
    scritti = 0
    for n, gid in enumerate(nuovi, 1):
        if noti is not None:
            meta = O.call(tok, f"{GM}/messages/{gid}", params={"format": "metadata", "metadataHeaders": "Message-ID"})
            mid = next((h.get("value", "").strip() for h in (meta.get("payload") or {}).get("headers", []) if h.get("name", "").lower() == "message-id"), "")
            if mid and mid in noti:
                ids.add(gid); continue
        m = O.call(tok, f"{GM}/messages/{gid}", params={"format": "raw"})
        raw = base64.urlsafe_b64decode(m["raw"] + "=" * (-len(m["raw"]) % 4))
        S.messaggio(md, gid, raw, int(m.get("internalDate", 0)) / 1000 or None, "UNREAD" not in (m.get("labelIds") or []))
        ids.add(gid); scritti += 1
        if n % 200 == 0:
            st["ids"] = sorted(ids); _save(sp, st)
    st["ids"] = sorted(ids); _save(sp, st)
    inventario(acc, dest, {rel: {"messaggi": len(tutti)}})
    return {"messaggi": S.conta(dest), "nuovi": scritti, "server": len(tutti), "server_completo": True}


# ---- Google Drive ------------------------------------------------------------------------------------------------------
DRIVE_DIR = "Google Drive"
FOLDER = "application/vnd.google-apps.folder"
EXPORT = {"application/vnd.google-apps.document": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
          "application/vnd.google-apps.spreadsheet": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
          "application/vnd.google-apps.presentation": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx"),
          "application/vnd.google-apps.drawing": ("application/pdf", ".pdf")}


def drive(acc, base, log, tok):
    dest = os.path.join(base, DRIVE_DIR)
    os.makedirs(dest, exist_ok=True)
    sp, st = _state(acc, "google-drive.json"); fatti = st.setdefault("file", {})
    root = O.call(tok, f"{DR}/files/root", params={"fields": "id"})["id"]
    items = {f["id"]: f for f in _google_pages(tok, f"{DR}/files", {"q": "trashed=false", "spaces": "drive", "pageSize": 1000,
             "fields": "nextPageToken,files(id,name,mimeType,parents,md5Checksum,modifiedTime,size)"}, "files")}
    # nomi uguali nella stessa cartella (Drive lo permette): «nome (2).ext» in ordine di id, stabile da un giro all'altro
    nomi = {}
    per_cartella = {}
    for f in sorted(items.values(), key=lambda x: x["id"]):
        n = S.nome(f["name"]) + (EXPORT[f["mimeType"]][1] if f["mimeType"] in EXPORT else "")
        p = (f.get("parents") or [None])[0]
        k = (p, n.lower()); per_cartella[k] = per_cartella.get(k, 0) + 1
        if per_cartella[k] > 1:
            b, e = os.path.splitext(n); n = f"{b} ({per_cartella[k]}){e}"
        nomi[f["id"]] = n

    def parti(fid, depth=0):
        if fid == root:
            return []
        f = items.get(fid)
        if not f or depth > 64:
            return None   # fuori da «Il mio Drive» (condiviso con me): non si scarica
        up = parti((f.get("parents") or [None])[0], depth + 1)
        return None if up is None else up + [nomi[fid]]

    scaricati = spostati = saltati = errori = nfile = 0; primo = ""
    for fid, f in items.items():
        p = parti(fid)
        if p is None:
            continue
        path = S.dentro(dest, *p); rel = "/".join(p)
        if f["mimeType"] == FOLDER:
            os.makedirs(path, exist_ok=True); continue
        if f["mimeType"].startswith("application/vnd.google-apps.") and f["mimeType"] not in EXPORT:
            saltati += 1; continue   # moduli, siti, mappe, scorciatoie: non sono file
        nfile += 1
        prev = fatti.get(fid) or {}
        if prev.get("t") == f.get("modifiedTime") and prev.get("rel") == rel and os.path.exists(path):
            continue
        if prev.get("t") == f.get("modifiedTime") and prev.get("rel") and prev["rel"] != rel:
            vecchio = S.dentro(dest, *prev["rel"].split("/"))
            if os.path.exists(vecchio) and not os.path.exists(path):
                os.makedirs(os.path.dirname(path), exist_ok=True); os.replace(vecchio, path)
                fatti[fid] = {"t": f.get("modifiedTime"), "rel": rel}; spostati += 1; continue
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if f["mimeType"] in EXPORT:
                O.scarica(tok, f"{DR}/files/{fid}/export", path, {"mimeType": EXPORT[f["mimeType"]][0]})
            else:
                O.scarica(tok, f"{DR}/files/{fid}", path, {"alt": "media"})
            m = _ts(f.get("modifiedTime"))
            if m:
                os.utime(path, (m, m))
            fatti[fid] = {"t": f.get("modifiedTime"), "rel": rel}; scaricati += 1
        except Exception as e:
            errori += 1; primo = primo or f"{rel}: {e}"
        if (scaricati + 1) % 100 == 0:
            _save(sp, st)
    _save(sp, st)
    if errori:
        raise RuntimeError(f"{errori} file non scaricati (gli altri sì), per esempio {primo[:200]}")
    return {"file": nfile, "scaricati": scaricati, "spostati": spostati, "non_file": saltati}


# ---- CalDAV / CardDAV con il token -------------------------------------------------------------------------------------
NS = {"d": "DAV:", "c": "urn:ietf:params:xml:ns:caldav", "card": "urn:ietf:params:xml:ns:carddav"}


def _hrefs(tok, url):
    body = b'<?xml version="1.0" encoding="utf-8"?><d:propfind xmlns:d="DAV:"><d:prop><d:getetag/><d:resourcetype/></d:prop></d:propfind>'
    x = ET.fromstring(O.call(tok, url, method="PROPFIND", data=body, raw=True,
                             headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8"}))
    out = []
    for r in x.findall("d:response", NS):
        h = r.findtext("d:href", "", NS)
        if r.find(".//d:resourcetype/d:collection", NS) is None and h:
            out.append(h)
    return out


def _multiget(tok, url, hrefs, kind):
    root, data = ("c:calendar-multiget", "c:calendar-data") if kind == "cal" else ("card:addressbook-multiget", "card:address-data")
    ns = 'xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"' if kind == "cal" else 'xmlns:d="DAV:" xmlns:card="urn:ietf:params:xml:ns:carddav"'
    out = []
    for i in range(0, len(hrefs), 100):
        hs = "".join(f"<d:href>{h.replace('&', '&amp;').replace('<', '&lt;')}</d:href>" for h in hrefs[i:i + 100])
        body = f'<?xml version="1.0" encoding="utf-8"?><{root} {ns}><d:prop><d:getetag/><{data}/></d:prop>{hs}</{root}>'.encode()
        x = ET.fromstring(O.call(tok, url, method="REPORT", data=body, raw=True,
                                 headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8"}))
        for r in x.findall("d:response", NS):
            t = r.findtext(".//" + data, None, NS)
            if t and t.strip():
                out.append(t.replace("\r\n", "\n").replace("\n", "\r\n"))
    return out


def _abs(url, href):
    return urllib.parse.urljoin(url, href)


def calendari(acc, base, log, tok):
    caldav = (acc.get("caldav") or CALDAV).rstrip("/") + "/"
    dest = os.path.join(base, "Calendario"); colls = {}; saltati = []
    for c in _google_pages(tok, f"{CAL}/users/me/calendarList", {"maxResults": 250}, "items"):
        url = caldav + urllib.parse.quote(c["id"], safe="@") + "/events/"
        try:
            hrefs = _hrefs(tok, url)
            items = _multiget(tok, url, hrefs, "cal") if hrefs else []
        except O.HTTPErrore as e:   # es. calendari di festività o compleanni senza CalDAV: non fermano gli altri
            items = S.esistenti(dest, c["id"], ".ics"); saltati.append(f"{c.get('summary')}: {e}")
        colls[c["id"]] = {"displayname": c.get("summaryOverride") or c.get("summary") or "Calendario",
                          "color": (c["backgroundColor"].upper() + "FF") if re.fullmatch(r"#[0-9a-fA-F]{6}", c.get("backgroundColor") or "") else "",
                          "items": items}
    n, gone = S.raccolte(dest, base, "cal", ".ics", colls)
    return {"eventi": n, "cancellati": gone, "calendari": len(colls), **({"non_letti": saltati} if saltati else {})}


def contatti(acc, base, log, tok):
    lists = (acc.get("carddav") or CARDDAV).format(email=urllib.parse.quote(acc.get("email", ""), safe="@"))
    url = lists if not lists.rstrip("/").endswith("/lists") else lists.rstrip("/") + "/default/"
    hrefs = _hrefs(tok, url)
    colls = {"default": {"displayname": "Contatti", "items": _multiget(tok, url, hrefs, "card") if hrefs else []}}
    n, gone = S.raccolte(os.path.join(base, "Contatti"), base, "card", ".vcf", colls)
    return {"contatti": n, "cancellati": gone}
