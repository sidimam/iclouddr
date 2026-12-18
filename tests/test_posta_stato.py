"""Prove della 0.4.10: stato della posta in una sessione IMAP (LIST-STATUS) e mbsync solo sulle cartelle cambiate
(HIGHESTMODSEQ). Server IMAP FINTO e mbsync finto: nessuna rete, nessun account vero."""
import json, os, sys, tempfile, time, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pim"))
os.environ.setdefault("PIM_STATE", tempfile.mkdtemp())
import accounts_sync as A   # noqa: E402


def _leggi(p):
    with open(p) as f:
        return f.read()


class FintoIMAP:
    """Risponde come imaplib.IMAP4_SSL: cartelle {nome grezzo: (flag, messaggi, uidnext, modseq)}."""
    cartelle = {}
    caps = ("IMAP4REV1", "LIST-STATUS", "CONDSTORE")
    sessioni = []

    def __init__(self, host, port, timeout=None):
        self.capabilities = self.caps
        self.status_singoli = 0
        self._ut = {}
        FintoIMAP.sessioni.append(self)

    def login(self, u, p):
        return "OK", [b"ok"]

    def logout(self):
        return "BYE", [b""]

    def _riga(self, n, f):
        return f'({f}) "/" "{n}"'.encode()

    def _attr(self, n):
        _f, msg, un, ms = self.cartelle[n]
        a = f"MESSAGES {msg} UIDNEXT {un} UIDVALIDITY 7"
        return a + (f" HIGHESTMODSEQ {ms}" if "CONDSTORE" in self.caps else "")

    def list(self):
        return "OK", [self._riga(n, v[0]) for n, v in self.cartelle.items()]

    def _simple_command(self, *args):
        assert args[0] == "LIST" and "RETURN" in args
        self._ut = {"LIST": [self._riga(n, v[0]) for n, v in self.cartelle.items()],
                    "STATUS": [f'"{n}" ({self._attr(n)})'.encode() for n, v in self.cartelle.items() if "Noselect" not in v[0]]}
        return "OK", [b"done"]

    def _untagged_response(self, typ, dat, name):
        return typ, self._ut.pop(name, dat)

    def status(self, q, items):
        self.status_singoli += 1
        n = q.strip('"')
        return "OK", [f'"{n}" ({self._attr(n)})'.encode()]


class Stato(unittest.TestCase):
    def setUp(self):
        FintoIMAP.cartelle = {"INBOX": ("\\HasNoChildren", 10, 11, 100), "Lavoro": ("\\HasChildren", 5, 6, 50),
                              "Lavoro/2025": ("\\HasNoChildren", 3, 4, 30), "Vuota": ("\\Noselect", 0, 0, 0)}
        FintoIMAP.caps = ("IMAP4REV1", "LIST-STATUS", "CONDSTORE")
        FintoIMAP.sessioni = []
        p = mock.patch.object(A.imaplib, "IMAP4_SSL", FintoIMAP); p.start(); self.addCleanup(p.stop)

    def test_list_status_un_comando(self):
        st = A.imap_stato("h", 993, "u", "p")
        self.assertTrue(st["list_status"]); self.assertTrue(st["completo"])
        self.assertEqual(st["cartelle"], ["INBOX", "Lavoro", "Lavoro/2025", "Vuota"])
        self.assertEqual(sorted(st["stati"]), ["INBOX", "Lavoro", "Lavoro/2025"])   # \Noselect non si conta
        self.assertEqual(st["stati"]["INBOX"], {"messaggi": 10, "uidnext": 11, "uidvalidity": 7, "modseq": 100})
        self.assertEqual(FintoIMAP.sessioni[0].status_singoli, 0)

    def test_senza_list_status_uno_per_cartella(self):
        FintoIMAP.caps = ("IMAP4REV1",)
        st = A.imap_stato("h", 993, "u", "p")
        self.assertFalse(st["list_status"]); self.assertTrue(st["completo"])
        self.assertEqual(FintoIMAP.sessioni[0].status_singoli, 3)
        self.assertIsNone(st["stati"]["INBOX"]["modseq"])
        self.assertIsNone(A.cartelle_cambiate(st["stati"], st))   # senza HIGHESTMODSEQ: giro su tutte

    def test_server_counts_come_prima(self):
        sc = A.server_counts("h", 993, "u", "p")
        self.assertEqual(sc, {"completo": True, "cartelle": {"INBOX": {"messaggi": 10, "uidvalidity": 7},
                                                             "Lavoro": {"messaggi": 5, "uidvalidity": 7},
                                                             "Lavoro/2025": {"messaggi": 3, "uidvalidity": 7}}})

    def test_gmail_solo_tutti_i_messaggi(self):
        FintoIMAP.cartelle = {"INBOX": ("\\HasNoChildren", 4, 5, 9), "[Gmail]/Tutti i messaggi": ("\\All \\HasNoChildren", 40, 41, 90)}
        st = A.imap_stato("h", 993, "u", "p", solo_tutti=True)
        self.assertEqual(list(st["stati"]), ["[Gmail]/Tutti i messaggi"])
        self.assertEqual(st["tutti_raw"], "[Gmail]/Tutti i messaggi")

    def test_status_con_nome_letterale(self):
        r = A._status_lines([(b"{6}", b"Caff\xc3\xa8"), b" (MESSAGES 2 UIDNEXT 3)", b'"A B" (MESSAGES 1)', None])
        self.assertEqual(r, {"Caffè": "MESSAGES 2 UIDNEXT 3", "A B": "MESSAGES 1"})

    def test_cartelle_cambiate(self):
        prima = A.imap_stato("h", 993, "u", "p")
        self.assertEqual(A.cartelle_cambiate(prima["stati"], prima), [])
        FintoIMAP.cartelle["Lavoro"] = ("\\HasChildren", 5, 6, 51)   # un messaggio letto: cambia solo HIGHESTMODSEQ
        FintoIMAP.cartelle["Nuova"] = ("\\HasNoChildren", 1, 2, 1)
        self.assertEqual(A.cartelle_cambiate(prima["stati"], A.imap_stato("h", 993, "u", "p")), ["Lavoro", "Nuova"])


class GiroPosta(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        FintoIMAP.cartelle = {"INBOX": ("\\HasNoChildren", 10, 11, 100), "Lavoro": ("\\HasNoChildren", 5, 6, 50)}
        FintoIMAP.caps = ("IMAP4REV1", "LIST-STATUS", "CONDSTORE")
        self.cfg = []
        def finto_run(cmd, timeout, **kw):
            self.cfg.append(_leggi(cmd[2]))
            return 0, ""
        for p in (mock.patch.object(A.imaplib, "IMAP4_SSL", FintoIMAP), mock.patch.object(A, "_run", finto_run),
                  mock.patch.object(A, "STATE", os.path.join(self.d, "state"))):
            p.start(); self.addCleanup(p.stop)
        self.acc = {"id": "a1", "type": "icloud", "email": "x@example.com", "password": "finta", "exclude": ["Junk"]}

    def giro(self):
        return A.sync_mail(self.acc, self.d, print)

    def test_primo_giro_completo_poi_nulla_poi_solo_la_cambiata(self):
        r = self.giro()
        self.assertEqual(r["mbsync"], "tutte"); self.assertEqual(r["server"], 15)
        self.assertIn('Patterns "INBOX"\nPatterns "Lavoro"\nPatterns !"Junk"', self.cfg[-1])
        inv = json.loads(_leggi(os.path.join(self.d, "inventario", "posta-a1.json")))
        self.assertEqual(inv["cartelle"]["INBOX"]["messaggi"], 10)
        r = self.giro()   # niente di nuovo: mbsync non parte
        self.assertEqual(r["mbsync"], "nessuna"); self.assertEqual(len(self.cfg), 1); self.assertEqual(r["server"], 15)
        FintoIMAP.cartelle["Lavoro"] = ("\\HasNoChildren", 6, 7, 52)
        r = self.giro()
        self.assertEqual(r["mbsync"], "1"); self.assertEqual(r["server"], 16)
        self.assertIn('Patterns "Lavoro"\nPatterns !"Junk"', self.cfg[-1]); self.assertNotIn('"INBOX"', self.cfg[-1])

    def test_giro_completo_dopo_sei_ore(self):
        self.giro()
        p = A._stato_path(self.acc)
        s = json.loads(_leggi(p)); s["completo_ts"] = time.time() - A.GIRO_COMPLETO_S - 1
        with open(p, "w") as f:
            json.dump(s, f)
        self.assertEqual(self.giro()["mbsync"], "tutte")
        self.assertEqual(self.giro()["mbsync"], "nessuna")

    def test_errore_di_mbsync_non_sposta_la_base(self):
        self.giro()
        FintoIMAP.cartelle["INBOX"] = ("\\HasNoChildren", 11, 12, 101)
        with mock.patch.object(A, "_run", lambda cmd, timeout, **kw: (1, "errore finto")):
            with self.assertRaises(RuntimeError):
                self.giro()
        self.assertEqual(self.giro()["mbsync"], "1")   # al giro dopo la cartella cambiata si riprova

    def test_server_senza_condstore_come_prima(self):
        FintoIMAP.caps = ("IMAP4REV1",)
        self.assertEqual(self.giro()["mbsync"], "tutte")
        self.assertEqual(self.giro()["mbsync"], "tutte")   # senza HIGHESTMODSEQ mbsync gira sempre su tutto


if __name__ == "__main__":
    unittest.main()
