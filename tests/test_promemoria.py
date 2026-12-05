"""Prove della 0.4.1: promemoria lista per lista. Con pyicloud 2026.11 una lista condivisa CON la persona che non risponde
(timeout di CloudKit) fermava l'esportazione di tutti i promemoria di Daniela, Maria e Sofia. Ora le altre liste si
esportano e quella che non risponde resta sul NAS com'era, senza finire fra i cancellati.
Si lanciano dal Mac o dal container con:  python3 -m unittest discover -s tests"""
import json, os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pim"))
import cancellati as C  # noqa: E402
import pim  # noqa: E402

pim.RETRY_TIMEOUT_WAIT = 0


class Lista:
    def __init__(self, id, title, scope="owned"):
        self.id, self.title, self.scope, self.color = id, title, scope, None


class Prom(dict):
    def model_dump(self, mode=None):
        return dict(self)


class Timeout(Exception):
    """Come PyiCloudConnectionException dopo un ReadTimeoutError di urllib3."""
    def __str__(self):
        return "Request failed to iCloud"


class Reminders:
    def __init__(self, lists, items, slow=(), lists_fail_after=None, flaky=()):
        self._lists, self._items, self.slow, self.fail_after, self.flaky = lists, items, set(slow), lists_fail_after, set(flaky)
        self.calls = []

    def lists(self):
        for i, l in enumerate(self._lists):
            if self.fail_after is not None and i >= self.fail_after:
                raise Timeout()
            yield l

    def reminders(self, l):
        self.calls.append(l)
        assert isinstance(l, Lista), "va passata la lista, non l'id"
        if l.id in self.slow:
            raise Timeout()
        if l.id in self.flaky:
            self.flaky.discard(l.id)
            raise Timeout()
        return [Prom(id=x, title=f"promemoria {x}", completed=True) for x in self._items[l.id]]

    alarms_for = tags_for = recurrence_rules_for = staticmethod(lambda it: [])


class Api:
    def __init__(self, r):
        self.reminders = r


class Promemoria(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.out = os.path.join(self.t, "Promemoria")
        self.L = [Lista("L1", "Casa"), Lista("L2", "Scuola"), Lista("S1", "Famiglia", "shared")]
        self.items = {"L1": ["a", "b"], "L2": ["c"], "S1": ["d", "e"]}
        pim.export_reminders(Api(Reminders(self.L, self.items)), self.t)   # giro buono di partenza

    def read(self, name):
        with open(os.path.join(self.out, name + ".json"), encoding="utf-8") as f:
            return [r["id"] for r in json.load(f)["promemoria"]]

    def lotti(self):
        d = os.path.join(self.t, C.DIRNAME, "promemoria")
        return os.listdir(d) if os.path.isdir(d) else []

    def test_lista_condivisa_che_non_risponde_resta_com_era(self):
        self.items["L1"] = ["a"]   # b cancellato davvero su iCloud
        res = pim.export_reminders(Api(Reminders(self.L, self.items, slow={"S1"})), self.t)
        self.assertEqual(res["non_lette"], ["Famiglia"])
        self.assertIn("Famiglia", res["avviso"])
        self.assertEqual(self.read("Famiglia"), ["d", "e"])          # intatta
        self.assertEqual(self.read("Casa"), ["a"])                    # le altre aggiornate
        self.assertEqual(res["cancellati"], 1)                        # solo b va da parte, non d ed e

    def test_secondo_tentativo_dopo_un_timeout(self):
        r = Reminders(self.L, self.items, flaky={"S1"})
        res = pim.export_reminders(Api(r), self.t)
        self.assertNotIn("non_lette", res)
        self.assertEqual(sum(1 for l in r.calls if l.id == "S1"), 2)

    def test_elenco_delle_liste_interrotto(self):
        res = pim.export_reminders(Api(Reminders(self.L, self.items, lists_fail_after=2)), self.t)
        self.assertIn("liste condivise", res["avviso"])
        self.assertEqual(self.read("Famiglia"), ["d", "e"])          # non arrivata: non è sparita
        self.assertEqual(self.lotti(), [])
        self.assertTrue(os.path.exists(os.path.join(self.out, "Famiglia.md")))

    def test_lista_davvero_cancellata_va_da_parte(self):
        res = pim.export_reminders(Api(Reminders(self.L[:2], self.items)), self.t)
        self.assertNotIn("avviso", res)
        self.assertFalse(os.path.exists(os.path.join(self.out, "Famiglia.json")))
        self.assertEqual(res["cancellati"], 2)

    def test_nessuna_lista_letta_e_un_errore(self):
        with self.assertRaises(RuntimeError):
            pim.export_reminders(Api(Reminders(self.L, self.items, slow={"L1", "L2", "S1"})), self.t)
        self.assertEqual(self.read("Casa"), ["a", "b"])

    def test_errori_diversi_dal_timeout_fermano_ancora(self):
        class Rotto(Reminders):
            def reminders(self, l):
                raise ValueError("record rotto")
        with self.assertRaises(ValueError):
            pim.export_reminders(Api(Rotto(self.L, self.items)), self.t)


if __name__ == "__main__":
    unittest.main()
