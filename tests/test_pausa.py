"""Prove della 0.4.8: pausa dei drive decisa da iCloud Control (/config/pausa.json). Dati SINTETICI.
iCloud Drive: il giro di mandarons si salta come per il file-segnale del mount. Account (Google Drive, OneDrive): li salta il PIM."""
import json, os, sys, tempfile, types, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SC = os.path.join(ROOT, "sitecustomize.py")
sys.path.insert(0, os.path.join(ROOT, "pim"))


def _ns(pausa):
    os.environ["ICLOUDDR_PAUSA"] = pausa
    os.environ["ICLOUDDR_ACCESSO_STATO"] = os.path.join(os.path.dirname(pausa), "accesso-apple.json")
    ns = {"__name__": "sitecustomize_prova"}
    exec(open(SC).read(), ns)
    return ns


class Stato:
    drive_time_remaining = 0


class IcloudDrive(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.p = os.path.join(self.d, "pausa.json"); self.n = _ns(self.p)
        self.giri = []
        self.m = types.SimpleNamespace(LOGGER=types.SimpleNamespace(info=lambda msg: self.giri.append(("log", msg))),
                                       _perform_drive_sync=lambda config, api, sync_state, interval: self.giri.append("giro") or "stats")
        self.n["_WRAP2"]["src.sync"](self.m)   # lo stesso avvolgimento che il finder applica a src.sync nell'immagine

    def test_senza_file_nessuna_pausa(self):
        self.assertEqual(self.m._perform_drive_sync({}, None, Stato(), 1800), "stats")
        self.assertEqual(self.giri, ["giro"])

    def test_in_pausa_salta_il_giro(self):
        json.dump({"icloud": 1_800_000_000, "accounts": {}}, open(self.p, "w"))
        st = Stato()
        self.assertIsNone(self.m._perform_drive_sync({}, None, st, 1800))
        self.assertEqual(st.drive_time_remaining, 1800)   # niente giri a vuoto: si riprova all'intervallo pieno
        self.assertNotIn("giro", self.giri); self.assertIn("in pausa", self.giri[0][1])
        json.dump({"icloud": 0, "accounts": {"g1": 1}}, open(self.p, "w"))   # pausa tolta (resta solo un account)
        self.assertEqual(self.m._perform_drive_sync({}, None, Stato(), 1800), "stats")

    def test_file_rovinato_non_ferma(self):
        open(self.p, "w").write("{non json")
        self.assertEqual(self.n["pausa_icloud"](), 0)
        self.assertEqual(self.m._perform_drive_sync({}, None, Stato(), 1800), "stats")


class Account(unittest.TestCase):
    def test_drive_in_pausa(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "pausa.json")
        import pim
        self.assertEqual(pim.drive_in_pausa("g1", p), 0)   # file assente
        json.dump({"icloud": 0, "accounts": {"g1": 1_800_000_000}}, open(p, "w"))
        self.assertEqual(pim.drive_in_pausa("g1", p), 1_800_000_000)
        self.assertEqual(pim.drive_in_pausa("o1", p), 0)
        open(p, "w").write("[]")
        self.assertEqual(pim.drive_in_pausa("g1", p), 0)


if __name__ == "__main__":
    unittest.main()
