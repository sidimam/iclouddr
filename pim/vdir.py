"""0.4.5: vdirsyncer con il FN dei contatti completato (vcard.py) prima di scrivere sul NAS.

Si usa al posto di /opt/pim/venv/bin/vdirsyncer, con gli stessi argomenti. Solo lo storage locale («filesystem») con
estensione .vcf passa da vcard.completa_fn; calendari e server non cambiano. Lo stato di vdirsyncer tiene l'hash del
contatto come arriva da iCloud e l'etag del file scritto: al giro dopo il file non risulta cambiato.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import vcard  # noqa: E402
from vdirsyncer.storage.filesystem import FilesystemStorage  # noqa: E402
from vdirsyncer.vobject import Item  # noqa: E402


def _completo(storage, item):
    if storage.fileext != ".vcf":
        return item
    nuovo = vcard.completa_fn(item.raw)
    if nuovo is None:
        return item
    it = Item(nuovo)
    it.__dict__["ident"] = item.ident   # stesso nome di file e stessa voce di stato anche senza UID
    return it


_upload, _update = FilesystemStorage.upload, FilesystemStorage.update


async def upload(self, item):
    return await _upload(self, _completo(self, item))


async def update(self, href, item, etag):
    return await _update(self, href, _completo(self, item), etag)


FilesystemStorage.upload, FilesystemStorage.update = upload, update

if __name__ == "__main__":
    from vdirsyncer.cli import app
    sys.argv[0] = "vdirsyncer"
    sys.exit(app())
