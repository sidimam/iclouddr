"""Prove della 0.4.0: account Outlook e Gmail con OAuth (oauth.py, microsoft.py, google.py, scrivi.py).
Nessuna rete: le risposte di Microsoft e Google sono finte (dati sintetici). Si lanciano con:
  python3 -m unittest discover -s tests"""
import base64, json, os, shutil, stat, sys, tempfile, unittest, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pim"))
TMP = tempfile.mkdtemp()
os.environ["PIM_STATE"] = os.path.join(TMP, "config", "pim-state")
import oauth as O  # noqa: E402
import scrivi as S  # noqa: E402
import cancellati as C  # noqa: E402
import microsoft as M  # noqa: E402
import google_api as GG  # noqa: E402

O._sleep = lambda s: None


class Finto:
    """Al posto di oauth.send: rotte (metodo, url senza query) → funzione(req) che torna (status, headers, body)."""

    def __init__(self):
        self.rotte, self.chiamate = {}, []

    def __call__(self, req, opener=None, tries=6):
        u = urllib.parse.urlsplit(req.full_url)
        key = (req.get_method(), f"{u.scheme}://{u.netloc}{u.path}")
        self.chiamate.append((key, req.full_url, dict(req.header_items())))
        f = self.rotte.get(key)
        if not f:
            raise O.HTTPErrore(404, f"HTTP 404 {key}")
        r = f(req)
        return r if isinstance(r, tuple) else (200, {}, r if isinstance(r, bytes) else json.dumps(r).encode())

    def get(self, url, fn):
        self.rotte[("GET", url)] = fn if callable(fn) else (lambda req, v=fn: v)


class FintoToken:
    provider = "microsoft"
    stato = {}
    def __init__(self, provider="microsoft"): self.provider = provider; self.access = "T"
    def get(self): return "T"


def acc(provider="microsoft", **kw):
    return {"id": "acc1", "type": "outlook" if provider == "microsoft" else "gmail", "email": "persona@example.com",
            "auth": "oauth", "oauth": {"provider": provider, "client_id": "cid", "client_secret": "S3GR3T0-valore",
                                        "refresh_token": "RT0", "connected_at": 100}, **kw}


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp(dir=TMP)
        self.base = os.path.join(self.t, "Persona", "Outlook")
        os.makedirs(self.base)
        shutil.rmtree(os.environ["PIM_STATE"], ignore_errors=True)
        self.f = Finto(); self.orig = O.send; O.send = self.f

    def tearDown(self):
        O.send = self.orig


class TestToken(Base):
    def test_rinnovo_salva_il_token_nuovo_600(self):
        visti = []
        def tok(req):
            d = urllib.parse.parse_qs(req.data.decode()); visti.append(d["refresh_token"][0])
            return {"access_token": "A" + str(len(visti)), "expires_in": 3600, "refresh_token": "RT" + str(len(visti))}
        self.f.rotte[("POST", O.TOKEN_URL["microsoft"])] = tok
        t = O.Token(acc()); self.assertEqual(t.get(), "A1")
        p = os.path.join(os.environ["PIM_STATE"], "acc1", "oauth.json")
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        self.assertEqual(O.Token(acc()).get(), "A2")      # usa il refresh token ruotato, non quello vecchio
        self.assertEqual(visti, ["RT0", "RT1"])
        a = acc(); a["oauth"].update(refresh_token="NUOVO", connected_at=200)   # ricollegato da iCloud Control
        O.Token(a).get(); self.assertEqual(visti[-1], "NUOVO")

    def test_revocato_chiede_di_ricollegare(self):
        self.f.rotte[("POST", O.TOKEN_URL["google"])] = lambda r: (_ for _ in ()).throw(O.HTTPErrore(400, "HTTP 400 invalid_grant: Token has been expired or revoked."))
        t = O.Token(acc("google"))
        with self.assertRaises(O.OAuthScaduto):
            t.get()
        self.assertTrue(t.stato["ricollega"])
        self.assertNotIn("RT0", json.dumps(t.stato))

    def test_token_mai_a_un_altro_host(self):
        t = FintoToken()
        for u in ("https://evil.example.com/x", "http://graph.microsoft.com/v1.0/me", "https://graph.microsoft.com.evil.com/"):
            with self.assertRaises(RuntimeError):
                O.call(t, u)
        self.f.get(M.G + "/me/calendars", {"value": [], "@odata.nextLink": "https://evil.example.com/pagina2"})
        with self.assertRaises(RuntimeError):
            list(O.pages(t, M.G + "/me/calendars"))
        self.assertFalse(any("evil" in c[1] for c in self.f.chiamate))

    def test_errori_senza_segreti(self):
        self.f.rotte[("POST", O.TOKEN_URL["microsoft"])] = lambda r: (_ for _ in ()).throw(O.HTTPErrore(400, "HTTP 400 invalid_client"))
        try:
            O.Token(acc()).get()
        except O.OAuthScaduto as e:
            self.assertNotIn("S3GR3T0", str(e)); self.assertIn("segreto client", str(e))


class TestNomi(unittest.TestCase):
    def test_nomi_pericolosi(self):
        base = tempfile.mkdtemp(dir=TMP)
        for n in ("..", "../..", "a/../../b", "\x00x", "con:due*punti", " . "):
            p = S.dentro(base, n)
            self.assertTrue(os.path.realpath(p).startswith(os.path.realpath(base) + os.sep), repr(n))
        os.symlink("/", os.path.join(base, "fuori"))
        with self.assertRaises(RuntimeError):
            S.dentro(base, "fuori", "etc")


class TestOutlookPosta(Base):
    def setUp(self):
        super().setUp()
        self.f.get(M.G + "/me/mailFolders/inbox", {"id": "INB"})
        self.f.get(M.G + "/me/mailFolders", {"value": [
            {"id": "INB", "displayName": "Posta in arrivo", "totalItemCount": 2, "childFolderCount": 1},
            {"id": "JNK", "displayName": "Posta indesiderata", "totalItemCount": 5, "childFolderCount": 0}]})
        self.f.get(M.G + "/me/mailFolders/INB/childFolders", {"value": [{"id": "SUB", "displayName": "Scuola/2026", "totalItemCount": 1, "childFolderCount": 0}]})
        self.pagina = 0
        def delta_inb(req):
            if "token=fine" in req.full_url:
                return {"value": [], "@odata.deltaLink": M.G + "/me/mailFolders/INB/messages/delta?token=fine"}
            if "skip=2" in req.full_url:
                return {"value": [{"id": "m2", "internetMessageId": "<b@x>", "isRead": False, "receivedDateTime": "2026-12-01T10:00:00Z"},
                                  {"id": "m3", "@removed": {"reason": "deleted"}}],
                        "@odata.deltaLink": M.G + "/me/mailFolders/INB/messages/delta?token=fine"}
            return {"value": [{"id": "m1", "internetMessageId": "<gia@x>", "isRead": True, "receivedDateTime": "2026-11-30T09:00:00.1234567Z"}],
                    "@odata.nextLink": M.G + "/me/mailFolders/INB/messages/delta?skip=2"}
        self.f.get(M.G + "/me/mailFolders/INB/messages/delta", delta_inb)
        self.f.get(M.G + "/me/mailFolders/SUB/messages/delta", {"value": [{"id": "m4", "isRead": True}], "@odata.deltaLink": M.G + "/me/mailFolders/SUB/messages/delta?token=s"})
        self.f.get(M.G + "/me/mailFolders/JNK/messages/delta", lambda r: self.fail("cartella esclusa letta"))
        for mid in ("m1", "m2", "m4"):
            self.f.get(f"{M.G}/me/messages/{mid}/$value", f"Message-ID: <{mid}@x>\r\nSubject: {mid}\r\n\r\ncorpo".encode())

    def test_posta_delta_esclusi_doppioni(self):
        md = S.maildir(os.path.join(self.base, "Posta"), "INBOX")
        with open(os.path.join(md, "cur", "1.imap:2,S"), "wb") as f:
            f.write(b"Message-ID: <gia@x>\r\n\r\nvecchio")
        a = acc(exclude=["Posta indesiderata"])
        r = M.mail(a, self.base, print, FintoToken())
        self.assertEqual(r["nuovi"], 2)   # m1 c'era già (stesso Message-ID), m3 cancellato, m2 e m4 nuovi
        self.assertEqual(len(os.listdir(os.path.join(md, "cur"))), 2)
        sub = os.path.join(self.base, "Posta", "INBOX", "Scuola_2026", "cur")
        self.assertEqual(len(os.listdir(sub)), 1)
        nomi = os.listdir(os.path.join(md, "cur"))
        self.assertTrue(any(n.endswith(":2,") for n in nomi))   # m2 non letto
        inv = json.load(open(os.path.join(os.path.dirname(os.environ["PIM_STATE"]), "inventario", "posta-acc1.json")))
        self.assertEqual(inv["cartelle"]["Posta indesiderata"]["messaggi"], 5)
        self.assertEqual(inv["cartelle"]["INBOX/Scuola_2026"]["messaggi"], 1)
        n = len(self.f.chiamate)
        r2 = M.mail(a, self.base, print, FintoToken())   # secondo giro: solo i deltaLink, niente riscaricato
        self.assertEqual(r2["nuovi"], 0)
        self.assertFalse(any("/$value" in c[1] for c in self.f.chiamate[n:]))


class TestOneDrive(Base):
    def test_albero_nomi_pacchetti_spostamenti(self):
        giro = {"n": 1}
        def delta(req):
            if giro["n"] == 1:
                return {"value": [{"id": "R", "root": {}, "name": "root"},
                                  {"id": "D", "name": "Documenti", "folder": {}, "parentReference": {"id": "R"}},
                                  {"id": "F", "name": "../../evadi.txt", "file": {}, "parentReference": {"id": "D"}, "cTag": "c1",
                                   "lastModifiedDateTime": "2026-01-02T03:04:05Z"},
                                  {"id": "NB", "name": "Blocco", "package": {"type": "oneNote"}, "parentReference": {"id": "D"}},
                                  {"id": "NS", "name": "Sezione.one", "file": {}, "parentReference": {"id": "NB"}, "cTag": "x"}],
                        "@odata.deltaLink": M.G + "/me/drive/root/delta?token=1"}
            return {"value": [{"id": "D", "name": "Scuola", "folder": {}, "parentReference": {"id": "R"}},
                              {"id": "G", "deleted": {}}], "@odata.deltaLink": M.G + "/me/drive/root/delta?token=2"}
        self.f.get(M.G + "/me/drive/root/delta", delta)
        scaricati = []
        orig = O.scarica
        O.scarica = lambda tok, url, path, params=None: (scaricati.append(url), S.scrivi(path, b"dati"))
        try:
            r = M.onedrive(acc(), self.base, print, FintoToken())
            dest = os.path.join(self.base, "One Drive")
            self.assertEqual(r["scaricati"], 1)
            self.assertTrue(os.path.exists(os.path.join(dest, "Documenti", "_.._evadi.txt")))
            self.assertFalse(any("NS" in u for u in scaricati))   # dentro il blocco appunti: no
            giro["n"] = 2
            r = M.onedrive(acc(), self.base, print, FintoToken())
            self.assertEqual((r["scaricati"], r["spostati"]), (0, 1))
            self.assertTrue(os.path.exists(os.path.join(dest, "Scuola", "_.._evadi.txt")))
        finally:
            O.scarica = orig


class TestOneNote(Base):
    def test_pagina_con_immagine(self):
        res = M.G + "/users/u/onenote/resources/IMG1/$value"
        self.f.get(M.G + "/me/onenote/sectionGroups", {"value": []})
        self.f.get(M.G + "/me/onenote/sections", {"value": [{"id": "S1", "displayName": "Ricette", "parentNotebook": {"displayName": "Casa"}}]})
        self.f.get(M.G + "/me/onenote/sections/S1/pages", {"value": [{"id": "P1", "title": "Torta", "lastModifiedDateTime": "2026-12-01T00:00:00Z"}]})
        self.f.get(M.G + "/me/onenote/pages/P1/content",
                   f'<html><head></head><body><img src="{res}" data-src-type="image/png"/></body></html>'.encode())
        self.f.get(M.G + "/users/u/onenote/resources/IMG1/$value", b"PNG")
        r = M.onenote(acc(), self.base, print, FintoToken())
        self.assertEqual(r["aggiornate"], 1)
        d = os.path.join(self.base, "One Drive", "OneNote", "Casa", "Ricette")
        page = open(os.path.join(d, "Torta.html")).read()
        self.assertIn('src="Torta_file/1.png"', page); self.assertNotIn("graph.microsoft.com", page)
        self.assertEqual(open(os.path.join(d, "Torta_file", "1.png"), "rb").read(), b"PNG")


class TestConversioni(unittest.TestCase):
    def test_rrule(self):
        self.assertEqual(M.rrule({"pattern": {"type": "weekly", "interval": 2, "daysOfWeek": ["monday", "friday"], "firstDayOfWeek": "monday"},
                                  "range": {"type": "endDate", "endDate": "2027-06-30"}}), "FREQ=WEEKLY;BYDAY=MO,FR;WKST=MO;INTERVAL=2;UNTIL=20270630T235959Z")
        self.assertEqual(M.rrule({"pattern": {"type": "relativeMonthly", "daysOfWeek": ["thursday"], "index": "last"}, "range": {"type": "numbered", "numberOfOccurrences": 5}}),
                         "FREQ=MONTHLY;BYDAY=-1TH;COUNT=5")
        self.assertEqual(M.rrule({"pattern": {"type": "absoluteYearly", "month": 3, "dayOfMonth": 8}, "range": {"type": "noEnd"}}), "FREQ=YEARLY;BYMONTH=3;BYMONTHDAY=8")

    def test_evento_e_contatto(self):
        e = M.evento_ics({"id": "E1", "iCalUId": "uid-1", "subject": "Cena, amici; tutti", "isAllDay": True,
                          "start": {"dateTime": "2026-12-24T00:00:00.0000000"}, "end": {"dateTime": "2026-12-25T00:00:00.0000000"},
                          "body": {"content": "riga 1\nriga 2"}, "location": {"displayName": "Casa"}})
        self.assertIn("DTSTART;VALUE=DATE:20261224", e); self.assertIn("SUMMARY:Cena\\, amici\\; tutti", e)
        self.assertIn("DESCRIPTION:riga 1\\nriga 2", e); self.assertTrue(e.endswith("END:VCALENDAR\r\n"))
        v = M.vcard({"id": "C1", "givenName": "Anna", "surname": "Rossi", "displayName": "Anna Rossi", "mobilePhone": "+39 333",
                     "emailAddresses": [{"address": "anna@example.com"}], "homeAddress": {"street": "Via Roma 1", "city": "Roma"}})
        self.assertIn("N:Rossi;Anna;;;", v); self.assertIn("TEL;TYPE=CELL:+39 333", v); self.assertIn("ADR;TYPE=HOME:;;Via Roma 1;Roma;;;", v)
        self.assertTrue(all(len(l.encode()) <= 75 for l in M.evento_ics({"id": "x", "subject": "è" * 200, "start": {}, "end": {}}).split("\r\n")))


class TestGmail(Base):
    def test_continua_la_copia_imap_senza_doppioni(self):
        dest = os.path.join(self.base, "Posta")
        md = S.maildir(dest, "[Gmail]/Tutti i messaggi")
        with open(os.path.join(md, "cur", "1.imap:2,S"), "wb") as f:
            f.write(b"Message-ID: <vecchio@x>\r\n\r\nciao")
        self.f.get(GG.GM + "/messages", {"messages": [{"id": "g1"}, {"id": "g2"}]})
        def msg(req):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)
            gid = urllib.parse.urlsplit(req.full_url).path.rsplit("/", 1)[1]
            if q["format"] == ["metadata"]:
                return {"payload": {"headers": [{"name": "Message-ID", "value": "<vecchio@x>" if gid == "g1" else "<nuovo@x>"}]}}
            raw = base64.urlsafe_b64encode(b"Message-ID: <nuovo@x>\r\n\r\nnuovo").decode().rstrip("=")
            return {"raw": raw, "internalDate": "1764900000000", "labelIds": ["UNREAD", "INBOX"]}
        self.f.get(GG.GM + "/messages/g1", msg); self.f.get(GG.GM + "/messages/g2", msg)
        r = GG.mail(acc("google"), self.base, print, FintoToken("google"))
        self.assertEqual((r["nuovi"], r["server"], r["messaggi"]), (1, 2, 2))
        self.assertFalse(any("format=raw" in c[1] and "/g1" in c[1] for c in self.f.chiamate))
        nuovo = [n for n in os.listdir(os.path.join(md, "cur")) if "oauth" in n][0]
        self.assertTrue(nuovo.endswith(":2,"))
        n = len(self.f.chiamate)
        self.assertEqual(GG.mail(acc("google"), self.base, print, FintoToken("google"))["nuovi"], 0)
        self.assertEqual([c for c in self.f.chiamate[n:] if "/messages/g" in c[1]], [])


class TestGoogleDrive(Base):
    def test_esportazioni_doppioni_condivisi(self):
        self.f.get(GG.DR + "/files/root", {"id": "ROOT"})
        self.f.get(GG.DR + "/files", {"files": [
            {"id": "a1", "name": "Tema", "mimeType": "application/vnd.google-apps.document", "parents": ["ROOT"], "modifiedTime": "2026-01-01T00:00:00Z"},
            {"id": "b1", "name": "foto.jpg", "mimeType": "image/jpeg", "parents": ["F"], "modifiedTime": "2026-01-01T00:00:00Z"},
            {"id": "b2", "name": "foto.jpg", "mimeType": "image/jpeg", "parents": ["F"], "modifiedTime": "2026-01-01T00:00:00Z"},
            {"id": "F", "name": "Vacanze", "mimeType": GG.FOLDER, "parents": ["ROOT"]},
            {"id": "q1", "name": "Sondaggio", "mimeType": "application/vnd.google-apps.form", "parents": ["ROOT"]},
            {"id": "s1", "name": "di altri.pdf", "mimeType": "application/pdf", "parents": ["CARTELLA_DI_ALTRI"], "modifiedTime": "x"}]})
        presi = []
        orig = O.scarica
        O.scarica = lambda tok, url, path, params=None: (presi.append((url, params)), S.scrivi(path, b"x"))
        try:
            r = GG.drive(acc("google"), self.base, print, FintoToken("google"))
        finally:
            O.scarica = orig
        dest = os.path.join(self.base, "Google Drive")
        self.assertEqual(sorted(os.listdir(os.path.join(dest, "Vacanze"))), ["foto (2).jpg", "foto.jpg"])
        self.assertTrue(os.path.exists(os.path.join(dest, "Tema.docx")))
        self.assertEqual((r["file"], r["scaricati"], r["non_file"]), (3, 3, 1))
        self.assertIn((GG.DR + "/files/a1/export", {"mimeType": GG.EXPORT["application/vnd.google-apps.document"][0]}), presi)
        self.assertFalse(any("s1" in u for u, _p in presi))

    def test_troppo_grande_e_avviso_non_errore(self):
        """0.4.3: il 403 «too large to be exported» di Google è un avviso con i dettagli del file, il giro resta riuscito;
        un errore diverso fa ancora fallire il giro."""
        self.f.get(GG.DR + "/files/root", {"id": "ROOT"})
        self.f.get(GG.DR + "/files", {"files": [
            {"id": "F", "name": "Scuola", "mimeType": GG.FOLDER, "parents": ["ROOT"]},
            {"id": "big", "name": "Tesina", "mimeType": "application/vnd.google-apps.document", "parents": ["F"],
             "createdTime": "2025-03-04T10:00:00.000Z", "modifiedTime": "2026-01-02T00:00:00Z", "size": "52428800",
             "webViewLink": "https://docs.google.com/document/d/big/edit"},
            {"id": "ok", "name": "Note", "mimeType": "application/vnd.google-apps.document", "parents": ["ROOT"], "modifiedTime": "x"}]})
        def scarica(tok, url, path, params=None):
            if "/big/" in url:
                raise O.HTTPErrore(403, "HTTP 403 403: This file is too large to be exported.")
            S.scrivi(path, b"x")
        orig = O.scarica; O.scarica = scarica
        try:
            r = GG.drive(acc("google"), self.base, print, FintoToken("google"))
        finally:
            O.scarica = orig
        self.assertEqual((r["file"], r["scaricati"], r["troppo_grandi"]), (2, 1, 1))
        a = r["avvisi"][0]
        self.assertEqual((a["tipo"], a["nome"], a["percorso"], a["file"], a["dimensione"], a["formato"]),
                         ("troppo_grande", "Tesina", "Scuola", "Tesina.docx", 52428800, "docx"))
        self.assertEqual(a["creato"], "2025-03-04T10:00:00.000Z")
        self.assertTrue(a["link"].startswith("https://docs.google.com/"))
        # un errore vero resta un errore, e dice quanti erano solo troppo grandi
        def rotto(tok, url, path, params=None):
            raise O.HTTPErrore(403, "HTTP 403 403: This file is too large to be exported.") if "/big/" in url else O.HTTPErrore(500, "HTTP 500")
        shutil.rmtree(os.environ["PIM_STATE"], ignore_errors=True)
        O.scarica = rotto
        try:
            with self.assertRaisesRegex(RuntimeError, "1 file non scaricati.*altri 1 troppo grandi"):
                GG.drive(acc("google"), self.base, print, FintoToken("google"))
        finally:
            O.scarica = orig


class TestContattiGoogle(Base):
    """0.4.2: People API in sola lettura al posto di CardDAV (che vuole il permesso di scrittura)."""
    def test_nomi_tenuti_e_cancellati_da_parte(self):
        cdir = os.path.join(self.base, "Contatti", "default")
        os.makedirs(cdir)
        S.scrivi(os.path.join(cdir, "nome-di-vdirsyncer.vcf"), "BEGIN:VCARD\r\nUID:1005e84e8add3027\r\nFN:Uno\r\nEND:VCARD\r\n")
        S.scrivi(os.path.join(cdir, "u9.vcf"), "BEGIN:VCARD\r\nUID:u9\r\nFN:Tolto\r\nEND:VCARD\r\n")
        url = "https://people.googleapis.com/v1/people/me/connections"
        pagine = {None: {"connections": [{"resourceName": "people/c1", "metadata": {"sources": [{"type": "CONTACT", "id": "1005e84e8add3027"}]},
                                          "names": [{"displayName": "Anna Uno", "givenName": "Anna", "familyName": "Uno"}],
                                          "emailAddresses": [{"value": "anna@example.com", "type": "home"}],
                                          "phoneNumbers": [{"value": "+39 333 0000000", "type": "mobile"}],
                                          "birthdays": [{"date": {"month": 3, "day": 9}}]}],
                          "nextPageToken": "p2"},
                  "p2": {"connections": [{"resourceName": "people/c2", "metadata": {"sources": [{"type": "CONTACT", "id": "abc2"}]},
                                          "names": [{"displayName": "Bruno; Due", "givenName": "Bruno"}],
                                          "organizations": [{"name": "Ditta", "title": "Capo"}],
                                          "addresses": [{"streetAddress": "Via Roma 1", "city": "Roma", "postalCode": "00100", "country": "Italia", "type": "home"}],
                                          "birthdays": [{"date": {"year": 1990, "month": 12, "day": 5}}]}]}}
        def risp(req):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(req.full_url).query))
            self.assertIn("metadata", q["personFields"])
            return pagine[q.get("pageToken")]
        self.f.get(url, risp)
        r = GG.contatti(acc("google"), self.base, None, FintoToken("google"))
        self.assertEqual((r["contatti"], r["cancellati"]), (2, 1))
        self.assertEqual(sorted(os.listdir(cdir)), ["abc2.vcf", "displayname", "nome-di-vdirsyncer.vcf"])   # stesso UID, stesso file
        uno = open(os.path.join(cdir, "nome-di-vdirsyncer.vcf"), newline="").read()
        self.assertIn("UID:1005e84e8add3027\r\n", uno); self.assertIn("TEL;TYPE=CELL:+39 333 0000000", uno); self.assertIn("BDAY:--0309", uno)
        due = open(os.path.join(cdir, "abc2.vcf"), newline="").read()
        self.assertIn("FN:Bruno\\; Due", due); self.assertIn("ORG:Ditta;", due); self.assertIn("BDAY:1990-12-05", due)
        self.assertIn("ADR;TYPE=HOME:;;Via Roma 1;Roma;;00100;Italia", due)
        self.assertEqual(C.pending(self.base), {"contatti": 1})

    def test_elenco_vuoto_non_tocca_nulla(self):
        cdir = os.path.join(self.base, "Contatti", "default"); os.makedirs(cdir)
        S.scrivi(os.path.join(cdir, "u1.vcf"), "BEGIN:VCARD\r\nUID:u1\r\nEND:VCARD\r\n")
        with self.assertRaises(C.ElencoSospetto):
            S.raccolte(os.path.join(self.base, "Contatti"), self.base, "card", ".vcf", {"default": {"items": []}})
        self.assertTrue(os.path.exists(os.path.join(cdir, "u1.vcf")))


class TestCalendari(Base):
    """0.4.2: Google Calendar API in sola lettura al posto di CalDAV."""
    def test_calendario_illeggibile_e_link_ics(self):
        dest = os.path.join(self.base, "Calendario")
        S.scrivi(os.path.join(dest, "Link ICS", "Scuola.ics"), "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n")
        S.scrivi(os.path.join(dest, "fest@x", "e1.ics"), "BEGIN:VCALENDAR\r\nUID:e1\r\nEND:VCALENDAR\r\n")
        self.f.get(GG.CAL + "/users/me/calendarList", {"items": [{"id": "fest@x", "summary": "Festività"},
                                                                 {"id": "mio@x", "summary": "Mio", "backgroundColor": "#9fe1e7", "timeZone": "Europe/Rome"}]})
        self.f.get(GG.CAL + "/calendars/fest@x/events", lambda r: (_ for _ in ()).throw(O.HTTPErrore(403, "HTTP 403")))
        self.f.get(GG.CAL + "/calendars/mio@x/events", {"items": [
            {"id": "s1", "iCalUID": "serie@google.com", "status": "confirmed", "summary": "Palestra",
             "start": {"dateTime": "2026-03-02T18:00:00+01:00", "timeZone": "Europe/Rome"}, "end": {"dateTime": "2026-03-02T19:00:00+01:00", "timeZone": "Europe/Rome"},
             "recurrence": ["RRULE:FREQ=WEEKLY;BYDAY=MO"], "updated": "2026-03-01T10:00:00.000Z"},
            {"id": "s1_x", "iCalUID": "serie@google.com", "recurringEventId": "s1", "status": "confirmed", "summary": "Palestra spostata",
             "start": {"dateTime": "2026-03-10T18:00:00+01:00"}, "end": {"dateTime": "2026-03-10T19:00:00+01:00"},
             "originalStartTime": {"dateTime": "2026-03-09T18:00:00+01:00", "timeZone": "Europe/Rome"}},
            {"id": "s1_y", "recurringEventId": "s1", "status": "cancelled", "originalStartTime": {"dateTime": "2026-03-16T18:00:00+01:00"}},
            {"id": "g1", "iCalUID": "giorno@google.com", "status": "confirmed", "summary": "Festa, grande", "transparency": "transparent",
             "start": {"date": "2026-04-25"}, "end": {"date": "2026-04-26"},
             "attendees": [{"email": "anna@example.com", "responseStatus": "accepted"}]}]})
        r = GG.calendari(acc("google"), self.base, None, FintoToken("google"))
        self.assertEqual((r["eventi"], r["cancellati"]), (3, 0))   # e1 tenuto (calendario illeggibile), serie, giorno
        self.assertTrue(os.path.exists(os.path.join(dest, "Link ICS", "Scuola.ics")))
        self.assertTrue(os.path.exists(os.path.join(dest, "fest@x", "e1.ics")))
        self.assertEqual(open(os.path.join(dest, "mio@x", "color")).read(), "#9FE1E7FF")
        self.assertEqual(len(r["non_letti"]), 1)
        serie = open(os.path.join(dest, "mio@x", "serie@google.com.ics"), newline="").read()
        self.assertEqual(serie.count("BEGIN:VEVENT"), 2)   # la serie con la sua eccezione nello stesso file
        self.assertIn("DTSTART;TZID=Europe/Rome:20260302T180000\r\n", serie); self.assertIn("RRULE:FREQ=WEEKLY;BYDAY=MO\r\n", serie)
        self.assertIn("EXDATE;TZID=Europe/Rome:20260316T180000\r\n", serie)   # occorrenza cancellata
        self.assertIn("RECURRENCE-ID;TZID=Europe/Rome:20260309T180000\r\n", serie)
        self.assertLess(serie.index("RRULE"), serie.index("RECURRENCE-ID"))
        giorno = open(os.path.join(dest, "mio@x", "giorno@google.com.ics"), newline="").read()
        self.assertIn("DTSTART;VALUE=DATE:20260425", giorno); self.assertIn("SUMMARY:Festa\\, grande", giorno)
        self.assertIn("TRANSP:TRANSPARENT", giorno); self.assertIn("PARTSTAT=ACCEPTED:mailto:anna@example.com", giorno)


class TestNomiDeiModuli(unittest.TestCase):
    def test_nessun_conflitto_con_i_pacchetti_del_venv(self):
        """Nel venv del PIM c'è il pacchetto «google» (protobuf, per pyicloud): un modulo pim/google.py verrebbe oscurato."""
        try:
            import google  # noqa: F401
        except ImportError:
            pass
        import accounts_sync as A
        m = A._mod({"oauth": {"provider": "google"}})
        self.assertTrue(hasattr(m, "mail") and hasattr(m, "drive") and hasattr(m, "contatti"))
        self.assertTrue(hasattr(A._mod({"oauth": {"provider": "microsoft"}}), "onenote"))


class TestCalendarioVuoto(unittest.TestCase):
    def test_gmail_senza_oauth_ne_link_non_e_ok(self):
        import accounts_sync as A
        for tipo in ("gmail", "outlook"):
            with self.assertRaises(RuntimeError) as e:
                A.sync_calendar({"id": "x", "type": tipo, "email": "a@example.com", "calendar": True}, tempfile.mkdtemp(dir=TMP))
            self.assertIn("OAuth", str(e.exception))


if __name__ == "__main__":
    unittest.main()
