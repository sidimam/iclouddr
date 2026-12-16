"""Prove della 0.4.6: spazio occupato di iCloud, Google, OneDrive e IMAP, su risposte sintetiche con la forma di quelle vere
(numeri e nomi inventati). Si lanciano dal Mac o dal container con:  python3 -m unittest discover -s tests"""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pim"))
import spazio as SP  # noqa: E402
import accounts_sync as A  # noqa: E402

TB, GB = 2 ** 40, 10 ** 9


class ICloud(unittest.TestCase):
    D = {"storageUsageByMedia": [{"mediaKey": "photos", "displayLabel": "Photos and Videos", "displayColor": "ffcc00", "usageInBytes": 600 * GB},
                                 {"mediaKey": "docs", "displayLabel": "Docs", "usageInBytes": 40 * GB},
                                 {"mediaKey": "messages", "displayLabel": "Messages", "usageInBytes": 0}],
         "storageUsageInfo": {"compStorageInBytes": 0, "usedStorageInBytes": 1500 * GB, "totalStorageInBytes": 2 * TB, "commerceStorageInBytes": 0},
         "quotaStatus": {"overQuota": False, "haveMaxQuotaTier": False, "almost-full": True, "paidQuota": True},
         "familyStorageUsageInfo": {"mediaKey": "family", "usageInBytes": 860 * GB,
                                    "familyMembers": [{"firstName": "Luca", "fullName": "Luca Rossi", "usageInBytes": 800 * GB, "appleId": "x@example.com"},
                                                      {"firstName": "", "fullName": "Anna Rossi", "usageInBytes": 60 * GB}]}}

    def test_piano_tipi_e_famiglia(self):
        r = SP.icloud_da_json(self.D)
        self.assertEqual((r["servizio"], r["usato"], r["totale"]), ("icloud", 1500 * GB, 2 * TB))
        self.assertEqual([t["chiave"] for t in r["per_tipo"]], ["photos", "docs"])   # i tipi a zero non servono
        self.assertEqual(r["famiglia"]["byte"], 860 * GB)
        self.assertEqual([m["nome"] for m in r["famiglia"]["membri"]], ["Luca", "Anna Rossi"])
        self.assertNotIn("appleId", str(r))   # gli indirizzi dei familiari non si copiano
        self.assertTrue(r["quasi_pieno"]); self.assertFalse(r["pieno"])

    def test_senza_famiglia(self):
        r = SP.icloud_da_json({"storageUsageInfo": {"usedStorageInBytes": 3 * GB, "totalStorageInBytes": 5 * GB}})
        self.assertNotIn("famiglia", r)
        self.assertEqual(r["per_tipo"], [])

    def test_da_pyicloud_usa_la_risposta_intera(self):
        class Resp:
            def json(s): return ICloud.D
        class Sess:
            def post(s, url, params=None):
                self.assertEqual(url, "https://p1-setup.icloud.com/setup/ws/1/storageUsageInfo"); return Resp()
        api = type("Api", (), {"account": type("Acc", (), {"_acc_storage_url": "https://p1-setup.icloud.com/setup/ws/1/storageUsageInfo"})(),
                               "session": Sess(), "params": {}})()
        self.assertIn("famiglia", SP.icloud(api))


class Google(unittest.TestCase):
    def test_spazio_unico(self):
        r = SP.google_da_json({"limit": "16106127360", "usage": "12563004538", "usageInDrive": "3000000000", "usageInDriveTrash": "500000000"})
        self.assertEqual((r["usato"], r["totale"]), (12563004538, 16106127360))
        self.assertEqual({t["chiave"]: t["byte"] for t in r["per_tipo"]},
                         {"drive": 2500000000, "cestino": 500000000, "gmail_foto": 9563004538})

    def test_illimitato_senza_limit(self):
        self.assertEqual(SP.google_da_json({"usage": "10"})["totale"], 0)


class OneDrive(unittest.TestCase):
    def test_quota_e_stato(self):
        r = SP.onedrive_da_json({"quota": {"deleted": 1000, "remaining": 1000, "state": "nearing", "total": 5368709120, "used": 5000000000}})
        self.assertEqual((r["usato"], r["totale"]), (5000000000, 5368709120))
        self.assertTrue(r["quasi_pieno"]); self.assertFalse(r["pieno"])
        self.assertEqual({t["chiave"]: t["byte"] for t in r["per_tipo"]}, {"onedrive": 4999999000, "cestino": 1000})

    def test_pieno(self):
        self.assertTrue(SP.onedrive_da_json({"quota": {"state": "exceeded", "used": 6, "total": 5}})["pieno"])


class Imap(unittest.TestCase):
    def test_risposta_di_getquotaroot(self):
        data = [[b'"INBOX" iCloud.com.mme.mailserver'], [b'iCloud.com.mme.mailserver (STORAGE 18022522 2147483648)']]
        r = SP.imap_da_risposta(data)
        self.assertEqual((r["usato"], r["totale"]), (18022522 * 1024, 2147483648 * 1024))

    def test_senza_storage(self):
        self.assertIsNone(SP.imap_da_risposta([[b'"INBOX" ""'], [b'"" (MESSAGE 10 100)']]))


class QualiAccount(unittest.TestCase):
    def test_can_space(self):
        self.assertTrue(A.can_space({"auth": "oauth", "oauth": {"provider": "google"}}))
        self.assertTrue(A.can_space({"type": "other", "password": "x", "mail": True}))
        self.assertFalse(A.can_space({"type": "icloud", "password": "x", "mail": True}))   # iCloud: da pim.run_once
        self.assertFalse(A.can_space({"type": "other", "password": "x", "mail": False}))

    def test_gmail_con_password_e_spazio_google(self):
        orig = SP.imap
        SP.imap = lambda *a: {"servizio": "posta", "usato": 1, "totale": 2, "per_tipo": []}
        try:
            self.assertEqual(A.spazio({"type": "gmail", "email": "a@example.com", "password": "x", "mail": True})["servizio"], "google")
        finally:
            SP.imap = orig


if __name__ == "__main__":
    unittest.main()
