"""Outlook.com con OAuth (0.4.0): posta, One Drive, OneNote, calendari e contatti da Microsoft Graph, in sola lettura.

Cartella dell'account (di solito <persona>/Outlook):
  Posta/<cartella>/{cur,new,tmp}   Maildir come quella di mbsync (INBOX = Posta in arrivo); niente viene mai cancellato
  One Drive/<percorso>             i file di OneDrive; un file cancellato o spostato su OneDrive resta sul NAS
  One Drive/OneNote/<blocco>/<gruppo>/<sezione>/<pagina>.html   pagine di OneNote con immagini e allegati accanto
  Calendario/<calendario>/*.ics    un evento per file (convertito da Graph: Outlook.com non ha CalDAV)
  Contatti/<rubrica>/*.vcf         un contatto per file (vCard 3.0)
Calendari e contatti seguono il server: ciò che sparisce va da parte (cancellati.py), come per iCloud e Gmail.
Lo stato dei giri (delta di Graph, cosa è già scaricato) sta in /config/pim-state/<id>/graph-*.json.
"""
import datetime, hashlib, html, json, os, re, time, urllib.parse

import oauth as O
import scrivi as S

G = "https://graph.microsoft.com/v1.0"
PREFER = {"Prefer": 'IdType="ImmutableId", odata.maxpagesize=200'}


def _q(s):
    return urllib.parse.quote(s, safe="")


def _ts(s):
    """Data ISO di Graph («2026-12-05T10:00:00.1234567Z») → epoch; None se manca o non si legge."""
    if not s:
        return None
    s = re.sub(r"\.(\d{6})\d+", r".\1", s.replace("Z", "+00:00"))
    if not re.search(r"[+-]\d\d:\d\d$", s):
        s += "+00:00"
    try:
        return datetime.datetime.fromisoformat(s).timestamp()
    except ValueError:
        return None


def _state(acc, name):
    p = os.path.join(O.STATE, acc["id"], name)
    try:
        with open(p) as f:
            return p, json.load(f)
    except (FileNotFoundError, ValueError):
        return p, {}


def _save(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w") as f:
        json.dump(d, f)
    os.replace(p + ".tmp", p)


def inventario(acc, dest, cartelle):
    """Conteggi del server per il Confronto di iCloud Control (stesso file e formato della posta IMAP)."""
    inv = os.path.join(os.path.dirname(O.STATE.rstrip("/")), "inventario")
    try:
        os.makedirs(inv, exist_ok=True)
        p = os.path.join(inv, f"posta-{acc['id']}.json")
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"completo": True, "cartelle": cartelle, "when": time.time(), "account": acc["id"], "dest": dest,
                       "esclusi": acc.get("exclude", [])}, f, ensure_ascii=False)
        os.replace(p + ".tmp", p)
    except OSError:
        pass


# ---- posta -----------------------------------------------------------------------------------------------------------
def _cartelle(tok):
    """(id, percorso con «/», messaggi sul server) di tutte le cartelle, sottocartelle comprese. Posta in arrivo = INBOX."""
    inbox = O.call(tok, f"{G}/me/mailFolders/inbox", params={"$select": "id"}, headers=PREFER)["id"]
    out = []
    def giro(url, prefix):
        for f in O.pages(tok, url, params={"includeHiddenFolders": "true", "$top": 100,
                                           "$select": "id,displayName,totalItemCount,childFolderCount"}, headers=PREFER):
            path = "INBOX" if f["id"] == inbox and not prefix else prefix + S.nome(f.get("displayName"), "Cartella")
            out.append((f["id"], path, int(f.get("totalItemCount") or 0)))
            if f.get("childFolderCount"):
                giro(f"{G}/me/mailFolders/{_q(f['id'])}/childFolders", path + "/")
    giro(f"{G}/me/mailFolders", "")
    return out


def mail(acc, base, log, tok):
    dest = os.path.join(base, "Posta")
    os.makedirs(dest, exist_ok=True)
    sp, st = _state(acc, "graph-posta.json")
    st.setdefault("cartelle", {}); ids = set(st.get("ids", []))
    excl = {x.strip().lower() for x in acc.get("exclude", []) if x.strip()}
    nuovi = 0; conteggi = {}
    for fid, path, total in _cartelle(tok):
        conteggi[path] = {"messaggi": total}
        if path.lower() in excl or path.rsplit("/", 1)[-1].lower() in excl:
            continue
        md = S.maildir(dest, path); noti = None
        link = (st["cartelle"].get(fid) or {}).get("delta") or \
            f"{G}/me/mailFolders/{_q(fid)}/messages/delta?$select=id,internetMessageId,isRead,receivedDateTime"
        while True:
            try:
                d = O.call(tok, link, headers=PREFER)
            except O.HTTPErrore as e:
                if e.status == 410 and (st["cartelle"].get(fid) or {}).get("delta"):   # delta scaduto: si rifà l'elenco
                    st["cartelle"].pop(fid, None)
                    link = f"{G}/me/mailFolders/{_q(fid)}/messages/delta?$select=id,internetMessageId,isRead,receivedDateTime"
                    continue
                raise
            for m in d.get("value", []):
                if "@removed" in m or m["id"] in ids:
                    continue
                imid = m.get("internetMessageId")
                if imid:
                    if noti is None:
                        noti = S.message_ids(md)
                    if imid in noti:
                        ids.add(m["id"]); continue
                raw = O.call(tok, f"{G}/me/messages/{_q(m['id'])}/$value", raw=True, headers=PREFER)
                S.messaggio(md, m["id"], raw, _ts(m.get("receivedDateTime")), m.get("isRead"))
                ids.add(m["id"]); nuovi += 1
                if imid and noti is not None:
                    noti.add(imid)
                if nuovi % 200 == 0:
                    st["ids"] = sorted(ids); _save(sp, st)
            if d.get("@odata.nextLink"):
                link = d["@odata.nextLink"]; continue
            st["cartelle"][fid] = {"delta": d.get("@odata.deltaLink"), "path": path}
            break
        st["ids"] = sorted(ids); _save(sp, st)
    inventario(acc, dest, conteggi)
    return {"messaggi": S.conta(dest), "nuovi": nuovi, "server": sum(v["messaggi"] for v in conteggi.values()), "server_completo": True}


# ---- One Drive ---------------------------------------------------------------------------------------------------------
DRIVE_DIR = "One Drive"


def onedrive(acc, base, log, tok):
    dest = os.path.join(base, DRIVE_DIR)
    os.makedirs(dest, exist_ok=True)
    sp, st = _state(acc, "graph-onedrive.json")
    items = st.setdefault("items", {})
    sel = "id,name,parentReference,file,folder,package,deleted,root,size,lastModifiedDateTime,cTag,eTag"
    link = st.get("delta") or f"{G}/me/drive/root/delta?$select={sel}"
    while True:
        try:
            d = O.call(tok, link, headers=PREFER)
        except O.HTTPErrore as e:
            if e.status == 410 and st.get("delta"):
                st["delta"] = None; link = f"{G}/me/drive/root/delta?$select={sel}"; continue
            raise
        for it in d.get("value", []):
            iid = it["id"]
            if "deleted" in it:
                if iid in items: items[iid]["del"] = 1
                continue
            k = "root" if "root" in it else "pkg" if "package" in it else "d" if "folder" in it else "f" if "file" in it else "x"
            old = items.get(iid, {})
            items[iid] = {"n": it.get("name", ""), "p": (it.get("parentReference") or {}).get("id"), "k": k,
                          "t": it.get("cTag") or it.get("eTag") or it.get("lastModifiedDateTime"), "m": _ts(it.get("lastModifiedDateTime")),
                          "s": it.get("size"), "ok": old.get("ok"), "rel": old.get("rel")}
        if d.get("@odata.nextLink"):
            link = d["@odata.nextLink"]; continue
        st["delta"] = d.get("@odata.deltaLink"); break

    def parti(iid, depth=0):
        it = items.get(iid)
        if not it or it.get("del") or depth > 64:
            return None
        if it["k"] == "root":
            return []
        if it["k"] == "pkg":   # blocchi appunti di OneNote: si esportano a parte come pagine HTML
            return None
        up = parti(it["p"], depth + 1)
        return None if up is None else up + [S.nome(it["n"])]

    scaricati = spostati = errori = 0; primo = ""; nfile = 0
    for iid, it in items.items():
        if it.get("del") or it["k"] not in ("f", "d"):
            continue
        p = parti(iid)
        if p is None:
            continue
        rel = "/".join(p); path = S.dentro(dest, *p)
        if it["k"] == "d":
            os.makedirs(path, exist_ok=True); continue
        nfile += 1
        if it.get("ok") == it["t"] and it.get("rel") == rel and os.path.exists(path):
            continue
        if it.get("ok") == it["t"] and it.get("rel") and it["rel"] != rel and not os.path.exists(path):
            vecchio = S.dentro(dest, *it["rel"].split("/"))
            if os.path.exists(vecchio):   # spostato o rinominato su OneDrive: si sposta anche qui
                os.makedirs(os.path.dirname(path), exist_ok=True); os.replace(vecchio, path)
                it["rel"] = rel; spostati += 1; continue
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            O.scarica(tok, f"{G}/me/drive/items/{_q(iid)}/content", path)   # Graph risponde 302: il file arriva senza token
            if it.get("m"):
                os.utime(path, (it["m"], it["m"]))
            it.update(ok=it["t"], rel=rel); scaricati += 1
        except Exception as e:
            errori += 1; primo = primo or f"{rel}: {e}"
        if (scaricati + 1) % 100 == 0:
            _save(sp, st)
    _save(sp, st)
    if errori:
        raise RuntimeError(f"{errori} file non scaricati (gli altri sì), per esempio {primo[:200]}")
    return {"file": nfile, "scaricati": scaricati, "spostati": spostati}


# ---- OneNote -----------------------------------------------------------------------------------------------------------
_RES = re.compile(r'(src|data-fullres-src|data)="(https://graph\.microsoft\.com/v1\.0/[^"]+/onenote/resources/[^"]+)"')


def onenote(acc, base, log, tok):
    dest = os.path.join(base, DRIVE_DIR, "OneNote")
    os.makedirs(dest, exist_ok=True)
    sp, st = _state(acc, "graph-onenote.json")
    done = st.setdefault("pagine", {})
    gruppi = {}
    for g in O.pages(tok, f"{G}/me/onenote/sectionGroups", params={"$top": 100, "$select": "id,displayName",
                     "$expand": "parentNotebook($select=displayName),parentSectionGroup($select=id)"}):
        gruppi[g["id"]] = (g.get("displayName"), (g.get("parentSectionGroup") or {}).get("id"), (g.get("parentNotebook") or {}).get("displayName"))

    def percorso_gruppo(gid, depth=0):
        if not gid or gid not in gruppi or depth > 32:
            return []
        n, up, _nb = gruppi[gid]
        return percorso_gruppo(up, depth + 1) + [S.nome(n, "Gruppo")]

    pagine = nuove = 0
    for sec in O.pages(tok, f"{G}/me/onenote/sections", params={"$top": 100, "$select": "id,displayName",
                       "$expand": "parentNotebook($select=displayName),parentSectionGroup($select=id)"}):
        nb = S.nome((sec.get("parentNotebook") or {}).get("displayName"), "Blocco appunti")
        parts = [nb] + percorso_gruppo((sec.get("parentSectionGroup") or {}).get("id")) + [S.nome(sec.get("displayName"), "Sezione")]
        visti = {}
        for pg in O.pages(tok, f"{G}/me/onenote/sections/{_q(sec['id'])}/pages",
                          params={"$top": 100, "$select": "id,title,lastModifiedDateTime"}):
            pagine += 1
            t = S.nome(pg.get("title"), "Senza titolo", 80); visti[t] = visti.get(t, 0) + 1
            if visti[t] > 1:
                t = f"{t} ({visti[t]})"
            rel = "/".join(parts + [t]); path = S.dentro(dest, *parts, t + ".html")
            prev = done.get(pg["id"]) or {}
            if prev.get("t") == pg.get("lastModifiedDateTime") and prev.get("rel") == rel and os.path.exists(path):
                continue
            page = O.call(tok, f"{G}/me/onenote/pages/{_q(pg['id'])}/content", raw=True).decode("utf-8", "replace")
            cartella = t + "_file"; n = 0; mappa = {}
            for tag in re.findall(r"<(?:img|object)\b[^>]*>", page):
                for attr, url in _RES.findall(tag):
                    if url in mappa:
                        continue
                    n += 1
                    tipo = re.search(r'%s-type="([^"]+)"' % ("data-fullres-src" if attr == "data-fullres-src" else "data-src" if attr == "src" else "type"), tag)
                    allegato = re.search(r'data-attachment="([^"]+)"', tag) if attr == "data" else None
                    if allegato:
                        fn = f"{n} " + S.nome(html.unescape(allegato.group(1)), "allegato", 80)
                    else:
                        ext = (tipo.group(1).split("/")[-1].replace("jpeg", "jpg") if tipo else "bin")[:8]
                        fn = f"{n}.{re.sub(r'[^a-z0-9]', '', ext.lower()) or 'bin'}"
                    try:
                        S.scrivi(S.dentro(dest, *parts, cartella, fn), O.call(tok, html.unescape(url), raw=True))
                        mappa[url] = urllib.parse.quote(cartella) + "/" + urllib.parse.quote(fn)
                    except Exception:
                        pass
            for url, local in mappa.items():
                page = page.replace(f'"{url}"', f'"{local}"')
            if "<meta charset" not in page.lower():
                page = page.replace("<head>", '<head><meta charset="utf-8">', 1)
            S.scrivi(path, page, _ts(pg.get("lastModifiedDateTime")))
            done[pg["id"]] = {"t": pg.get("lastModifiedDateTime"), "rel": rel}; nuove += 1
            if nuove % 50 == 0:
                _save(sp, st)
    _save(sp, st)
    return {"pagine": pagine, "aggiornate": nuove}


# ---- calendari ---------------------------------------------------------------------------------------------------------
_DAYS = {"sunday": "SU", "monday": "MO", "tuesday": "TU", "wednesday": "WE", "thursday": "TH", "friday": "FR", "saturday": "SA"}
_IDX = {"first": "1", "second": "2", "third": "3", "fourth": "4", "last": "-1"}


def _esc(s):
    return str(s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def _fold(line):
    b = line.encode("utf-8"); out = []
    while len(b) > 74:
        cut = 74
        while cut and (b[cut] & 0xC0) == 0x80:   # non spezzare un carattere UTF-8
            cut -= 1
        out.append(b[:cut].decode()); b = b" " + b[cut:]
    out.append(b.decode())
    return "\r\n".join(out)


def _dt(v, allday):
    s = (v or {}).get("dateTime", "")[:19]
    if allday:
        return ";VALUE=DATE:" + s[:10].replace("-", "")
    return ":" + s.replace("-", "").replace(":", "") + "Z"   # Prefer: outlook.timezone="UTC"


def rrule(rec):
    if not rec:
        return None
    p, r = rec.get("pattern") or {}, rec.get("range") or {}
    t = p.get("type"); parts = []
    days = ",".join(_DAYS[d.lower()] for d in p.get("daysOfWeek") or [] if d.lower() in _DAYS)
    idx = _IDX.get((p.get("index") or "first").lower(), "1")
    if t == "daily":
        parts.append("FREQ=DAILY")
    elif t == "weekly":
        parts += ["FREQ=WEEKLY"] + ([f"BYDAY={days}"] if days else [])
        if p.get("firstDayOfWeek"):
            parts.append("WKST=" + _DAYS.get(p["firstDayOfWeek"].lower(), "MO"))
    elif t == "absoluteMonthly":
        parts += ["FREQ=MONTHLY", f"BYMONTHDAY={p.get('dayOfMonth')}"]
    elif t == "relativeMonthly":
        parts += ["FREQ=MONTHLY", "BYDAY=" + ",".join(idx + d for d in days.split(",") if d)]
    elif t == "absoluteYearly":
        parts += ["FREQ=YEARLY", f"BYMONTH={p.get('month')}", f"BYMONTHDAY={p.get('dayOfMonth')}"]
    elif t == "relativeYearly":
        parts += ["FREQ=YEARLY", f"BYMONTH={p.get('month')}", "BYDAY=" + ",".join(idx + d for d in days.split(",") if d)]
    else:
        return None
    if int(p.get("interval") or 1) > 1:
        parts.append(f"INTERVAL={int(p['interval'])}")
    if r.get("type") == "endDate" and r.get("endDate"):
        parts.append("UNTIL=" + r["endDate"].replace("-", "") + "T235959Z")
    elif r.get("type") == "numbered" and r.get("numberOfOccurrences"):
        parts.append(f"COUNT={int(r['numberOfOccurrences'])}")
    return ";".join(parts)


def evento_ics(e):
    allday = bool(e.get("isAllDay"))
    uid = e.get("iCalUId") or e["id"]
    L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//sidimam//iclouddr Microsoft Graph//IT", "BEGIN:VEVENT", "UID:" + _esc(uid),
         "DTSTAMP:" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
         "DTSTART" + _dt(e.get("start"), allday), "DTEND" + _dt(e.get("end"), allday), "SUMMARY:" + _esc(e.get("subject"))]
    loc = (e.get("location") or {}).get("displayName")
    if loc:
        L.append("LOCATION:" + _esc(loc))
    body = (e.get("body") or {}).get("content") or ""
    if body.strip():
        L.append("DESCRIPTION:" + _esc(body.strip()[:20000]))
    rr = rrule(e.get("recurrence"))
    if rr:
        L.append("RRULE:" + rr)
    if e.get("isCancelled"):
        L.append("STATUS:CANCELLED")
    for k, n in (("createdDateTime", "CREATED"), ("lastModifiedDateTime", "LAST-MODIFIED")):
        if e.get(k):
            L.append(n + ":" + re.sub(r"\.\d+", "", e[k]).replace("-", "").replace(":", "").rstrip("Z") + "Z")
    org = ((e.get("organizer") or {}).get("emailAddress") or {})
    if org.get("address"):
        L.append(f"ORGANIZER;CN={_esc(org.get('name') or org['address'])}:mailto:{org['address']}")
    if e.get("showAs") == "free":
        L.append("TRANSP:TRANSPARENT")
    L += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(_fold(x) for x in L) + "\r\n"


_COLORS = {"lightBlue": "#5E9CE6", "lightGreen": "#5FBE7D", "lightOrange": "#F2A04A", "lightGray": "#9AA0A6", "lightYellow": "#E8C94A",
           "lightTeal": "#4DBBB7", "lightPink": "#E3789E", "lightBrown": "#B08463", "lightRed": "#E0605E"}


def calendari(acc, base, log, tok):
    colls = {}
    hdr = {"Prefer": 'outlook.timezone="UTC", outlook.body-content-type="text", IdType="ImmutableId"'}
    dest = os.path.join(base, "Calendario"); saltati = []
    for c in O.pages(tok, f"{G}/me/calendars", params={"$top": 100, "$select": "id,name,hexColor,color"}):
        key = hashlib.sha1(c["id"].encode()).hexdigest()[:16]
        try:
            items = [evento_ics(e) for e in O.pages(tok, f"{G}/me/calendars/{_q(c['id'])}/events", params={"$top": 100}, headers=hdr)
                     if e.get("type") in (None, "singleInstance", "seriesMaster")]
        except O.HTTPErrore as e:   # un calendario che non si legge non ferma gli altri e non perde nulla
            items = S.esistenti(dest, key, ".ics"); saltati.append(f"{c.get('name')}: {e}")
        col = c.get("hexColor") or _COLORS.get(c.get("color") or "", "")
        colls[key] = {"displayname": c.get("name") or "Calendario", "color": (col + "FF") if col and len(col) == 7 else col, "items": items}
    n, gone = S.raccolte(dest, base, "cal", ".ics", colls)
    return {"eventi": n, "cancellati": gone, "calendari": len(colls), **({"non_letti": saltati} if saltati else {})}


# ---- contatti ----------------------------------------------------------------------------------------------------------
def _v(s):
    return str(s or "").replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")


def vcard(c):
    L = ["BEGIN:VCARD", "VERSION:3.0", "UID:" + _v(c["id"]),
         "FN:" + _v(c.get("displayName") or " ".join(x for x in (c.get("givenName"), c.get("surname")) if x) or (c.get("emailAddresses") or [{}])[0].get("address", "")),
         "N:" + ";".join(_v(c.get(k)) for k in ("surname", "givenName", "middleName", "title", "generation"))]
    if c.get("nickName"): L.append("NICKNAME:" + _v(c["nickName"]))
    if c.get("companyName") or c.get("department"): L.append("ORG:" + _v(c.get("companyName")) + ";" + _v(c.get("department")))
    if c.get("jobTitle"): L.append("TITLE:" + _v(c["jobTitle"]))
    for e in c.get("emailAddresses") or []:
        if e.get("address"): L.append("EMAIL;TYPE=INTERNET:" + _v(e["address"]))
    if c.get("mobilePhone"): L.append("TEL;TYPE=CELL:" + _v(c["mobilePhone"]))
    for k, t in (("homePhones", "HOME"), ("businessPhones", "WORK")):
        for p in c.get(k) or []:
            L.append(f"TEL;TYPE={t}:" + _v(p))
    for k, t in (("homeAddress", "HOME"), ("businessAddress", "WORK"), ("otherAddress", "OTHER")):
        a = c.get(k) or {}
        if any(a.values()):
            L.append(f"ADR;TYPE={t}:;;" + ";".join(_v(a.get(x)) for x in ("street", "city", "state", "postalCode", "countryOrRegion")))
    if c.get("birthday"): L.append("BDAY:" + c["birthday"][:10])
    if c.get("businessHomePage"): L.append("URL:" + _v(c["businessHomePage"]))
    if c.get("personalNotes"): L.append("NOTE:" + _v(c["personalNotes"][:20000]))
    L.append("END:VCARD")
    return "\r\n".join(_fold(x) for x in L) + "\r\n"


def contatti(acc, base, log, tok):
    colls = {"default": {"displayname": "Contatti", "items": [vcard(c) for c in O.pages(tok, f"{G}/me/contacts", params={"$top": 100}, headers=PREFER)]}}
    for f in O.pages(tok, f"{G}/me/contactFolders", params={"$top": 100}, headers=PREFER):
        key = hashlib.sha1(f["id"].encode()).hexdigest()[:16]
        colls[key] = {"displayname": f.get("displayName") or "Rubrica",
                      "items": [vcard(c) for c in O.pages(tok, f"{G}/me/contactFolders/{_q(f['id'])}/contacts", params={"$top": 100}, headers=PREFER)]}
    n, gone = S.raccolte(os.path.join(base, "Contatti"), base, "card", ".vcf", colls)
    return {"contatti": n, "cancellati": gone}
