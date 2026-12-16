"""Prove della 0.4.6: note e promemoria dopo un riavvio del container e con la sessione Apple scaduta.
Appdata Backup riavvia i container ogni notte alle 3; fino alla 0.4.5 il giro ripartiva a ogni avvio e, con la sessione di
Sofia scaduta, Apple le mandava ogni notte l'email «accesso a iCloud da un browser web». Dati sintetici, nessun accesso ad Apple.
Si lanciano dal Mac o dal container con:  python3 -m unittest discover -s tests"""
import json, os, shutil, sys, tempfile, types, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pim"))
import pim  # noqa: E402

DAY = pim.INTERVAL
NOW = 1_800_000_000.0


class NotesNext(unittest.TestCase):
    def test_nessun_giro_registrato_parte_subito(self):
        self.assertEqual(pim.notes_next(NOW, {}, "aaaa"), 0)

    def test_dopo_un_giro_riuscito_il_riavvio_aspetta_l_orario(self):
        st = {"ok": True, "started": NOW - 3700, "finished": NOW - 3600, "sessione": "aaaa"}
        self.assertEqual(pim.notes_next(NOW, st, "aaaa"), NOW - 3600 + DAY)

    def test_giro_riuscito_vecchio_parte_subito(self):
        st = {"ok": True, "finished": NOW - DAY - 10, "sessione": "aaaa"}
        self.assertLess(pim.notes_next(NOW, st, "aaaa"), NOW)

    def test_sessione_scaduta_niente_tentativi_fino_al_rinnovo(self):
        st = {"ok": False, "finished": NOW - DAY - 10, "sessione": "aaaa", "sessione_scaduta": True}
        self.assertEqual(pim.notes_next(NOW, st, "aaaa"), float("inf"))

    def test_sessione_rinnovata_parte_subito(self):
        st = {"ok": False, "finished": NOW - 60, "sessione": "aaaa", "sessione_scaduta": True}
        self.assertEqual(pim.notes_next(NOW, st, "bbbb"), 0)

    def test_altro_errore_riprova_all_orario(self):
        st = {"ok": False, "finished": NOW - 60, "sessione": "aaaa", "sessione_scaduta": False}
        self.assertEqual(pim.notes_next(NOW, st, "aaaa"), NOW - 60 + DAY)

    def test_stato_della_0_4_5_senza_impronta_riprova_una_volta(self):
        st = {"ok": False, "finished": NOW - 60, "error": "PyiCloudFailedLoginException: No password set"}
        self.assertEqual(pim.notes_next(NOW, st, "aaaa"), 0)


class SessionMark(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.old = pim.SRC_SESSION
        pim.SRC_SESSION = self.d

    def tearDown(self):
        pim.SRC_SESSION = self.old
        shutil.rmtree(self.d)

    def write(self, **kw):
        with open(os.path.join(self.d, "utente.session"), "w") as f:
            json.dump({"session_token": "s", **kw}, f)

    def test_impronta_dal_trust_token_senza_il_valore(self):
        self.write(trust_token="segreto-di-prova")
        m = pim.session_mark()
        self.assertEqual(len(m), 8)
        self.assertNotIn("segreto", m)

    def test_cambia_col_trust_token_non_coi_cookie(self):
        self.write(trust_token="t1", scnt="x")
        a = pim.session_mark()
        self.write(trust_token="t1", scnt="y", session_token="altro")
        self.assertEqual(pim.session_mark(), a)
        self.write(trust_token="t2")
        self.assertNotEqual(pim.session_mark(), a)

    def test_senza_sessione(self):
        self.assertIsNone(pim.session_mark())


class RunOnceStato(unittest.TestCase):
    """run_once con un PyiCloudService finto: segna sessione e «sessione_scaduta» in pim-status.json."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.sess = os.path.join(self.d, "session_data"); os.makedirs(self.sess)
        with open(os.path.join(self.sess, "utenteicloudcom.session"), "w") as f:
            json.dump({"trust_token": "t1"}, f)
        with open(os.path.join(self.d, "config.yaml"), "w") as f:
            f.write('app:\n  credentials:\n    username: "utente@icloud.com"\n')
        self.saved = (pim.SRC_SESSION, pim.CONFIG, pim.STATUS, pim.DEST)
        pim.SRC_SESSION, pim.CONFIG = self.sess, os.path.join(self.d, "config.yaml")
        pim.STATUS, pim.DEST = os.path.join(self.d, "pim-status.json"), os.path.join(self.d, "pim")
        self.mod = sys.modules.get("pyicloud")

    def tearDown(self):
        pim.SRC_SESSION, pim.CONFIG, pim.STATUS, pim.DEST = self.saved
        if self.mod is None: sys.modules.pop("pyicloud", None)
        else: sys.modules["pyicloud"] = self.mod
        shutil.rmtree(self.d)

    def fake(self, exc=None, requires_2fa=False):
        class Svc:
            def __init__(s, *a, **k):
                if exc: raise exc
                s.requires_2fa = requires_2fa
        sys.modules["pyicloud"] = types.SimpleNamespace(PyiCloudService=Svc)

    def run_quiet(self):
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return pim.run_once()

    def test_2fa_richiesto_segna_sessione_scaduta(self):
        PyiCloudFailedLoginException = type("PyiCloudFailedLoginException", (Exception,), {})
        self.fake(exc=PyiCloudFailedLoginException("No password set"))
        self.assertFalse(self.run_quiet())
        st = pim.load_status()
        self.assertTrue(st["sessione_scaduta"])
        self.assertEqual(st["sessione"], pim.session_mark())
        self.assertEqual(pim.notes_next(st["finished"] + 5, st, pim.session_mark()), float("inf"))

    def test_requires_2fa_segna_sessione_scaduta(self):
        self.fake(requires_2fa=True)
        self.assertFalse(self.run_quiet())
        self.assertTrue(pim.load_status()["sessione_scaduta"])

    def test_errore_di_rete_non_e_sessione_scaduta(self):
        self.fake(exc=ConnectionError("rete giù"))
        self.assertFalse(self.run_quiet())
        st = pim.load_status()
        self.assertFalse(st["sessione_scaduta"])
        self.assertEqual(pim.notes_next(st["finished"], st, pim.session_mark()), st["finished"] + DAY)


if __name__ == "__main__":
    unittest.main()
