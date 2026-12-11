from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import create_server


class HttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.server = create_server(Path(self.temporary.name) / "http.sqlite3", port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.temporary.cleanup()

    def request(self, path: str, method: str = "GET", data: object | None = None):
        body = json.dumps(data).encode("utf-8") if data is not None else None
        request = Request(self.base + path, data=body, method=method)
        if body is not None:
            request.add_header("Content-Type", "application/json")
        return urlopen(request, timeout=5)

    def test_static_page_summary_and_csv_are_available(self) -> None:
        with self.request("/") as response:
            self.assertEqual(response.status, 200)
            self.assertIn("OficinaTrack".encode(), response.read())
        with self.request("/api/resumo") as response:
            summary = json.load(response)
            self.assertEqual(summary["reparacoes_abertas"], 5)
        with self.request("/api/exportar/clientes.csv") as response:
            self.assertEqual(response.status, 200)
            self.assertIn(b"\xef\xbb\xbf", response.read(3))

    def test_validation_error_is_localized_and_json(self) -> None:
        try:
            self.request("/api/clientes", "POST", {"codigo": "", "nome": ""})
        except HTTPError as error:
            self.assertEqual(error.code, 400)
            payload = json.load(error)
            error.close()
            self.assertIn("Indique", payload["erro"])
        else:
            self.fail("A criação de um cliente inválido devia ser recusada.")

    def test_backup_endpoint_returns_sqlite_file(self) -> None:
        with self.request("/api/backup") as response:
            self.assertEqual(response.status, 200)
            self.assertTrue(response.read().startswith(b"SQLite format 3\x00"))

    def test_restore_endpoint_replaces_the_current_database(self) -> None:
        with self.request("/api/backup") as response:
            snapshot = response.read()
        with self.request("/api/clientes", "POST", {"codigo": "TEMP", "nome": "Temporário"}) as response:
            self.assertEqual(response.status, 201)
        restore_request = Request(
            self.base + "/api/restauro",
            data=snapshot,
            headers={"Content-Type": "application/vnd.sqlite3"},
            method="POST",
        )
        with urlopen(restore_request, timeout=5) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("restaurada", json.load(response)["mensagem"])
        with self.request("/api/clientes") as response:
            self.assertEqual(len(json.load(response)), 6)


if __name__ == "__main__":
    unittest.main()
