from __future__ import annotations

import argparse
import json
import logging
import mimetypes
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from oficinatrack.db import Database
from oficinatrack.errors import AppError
from oficinatrack.service import Service

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


class OficinaHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class OficinaHandler(BaseHTTPRequestHandler):
    server_version = "OficinaTrack/1.0"

    @property
    def service(self) -> Service:
        return self.server.service  # type: ignore[attr-defined]

    def _json(self, data: object, status: int = 200) -> None:
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def _body(self) -> dict[str, object]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise AppError("O pedido não tem um tamanho válido.") from exc
        if length > 1_000_000:
            raise AppError("O pedido excede o tamanho permitido.")
        raw = self.rfile.read(length)
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AppError("O pedido não contém dados JSON válidos.") from exc
        if not isinstance(value, dict):
            raise AppError("O pedido tem de conter um objeto JSON.")
        return value

    def _handle(self, action) -> None:
        try:
            action()
        except AppError as exc:
            self._json({"erro": exc.message}, exc.status)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            logging.exception("Erro inesperado ao processar %s %s", self.command, self.path)
            self._json({"erro": "Ocorreu um erro inesperado. Consulte o terminal da aplicação."}, 500)

    def do_GET(self) -> None:
        self._handle(self._get)

    def _get(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/resumo":
            self._json(self.service.summary())
            return
        if parsed.path.startswith("/api/exportar/") and parsed.path.endswith(".csv"):
            resource = parsed.path.removeprefix("/api/exportar/").removesuffix(".csv")
            content = self.service.export_csv(resource)
            payload = content.encode("utf-8-sig")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{resource}.csv"')
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if parsed.path == "/api/backup":
            payload = self.service.backup()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.sqlite3")
            self.send_header(
                "Content-Disposition",
                f'attachment; filename="oficinatrack-{date.today().isoformat()}.sqlite3"',
            )
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if parsed.path.startswith("/api/"):
            resource = parsed.path.removeprefix("/api/")
            if resource not in self.service.RESOURCES:
                raise AppError("A área pedida não existe.", 404)
            query = {key: values[-1] for key, values in parse_qs(parsed.query).items() if values}
            self._json(self.service.list(resource, query))
            return
        self._static(parsed.path)

    def _static(self, url_path: str) -> None:
        requested = unquote(url_path).lstrip("/") or "index.html"
        target = (STATIC / requested).resolve()
        if target != STATIC.resolve() and STATIC.resolve() not in target.parents:
            raise AppError("O ficheiro pedido não existe.", 404)
        if not target.is_file():
            raise AppError("O ficheiro pedido não existe.", 404)
        payload = target.read_bytes()
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type == "application/javascript":
            content_type += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self) -> None:
        self._handle(self._post)

    def _post(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/restauro":
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError as exc:
                raise AppError("O ficheiro não tem um tamanho válido.") from exc
            if not 0 < length <= 25_000_000:
                raise AppError("O ficheiro de cópia tem de ter entre 1 byte e 25 MB.")
            self.service.restore(self.rfile.read(length))
            self._json({"mensagem": "A cópia de segurança foi restaurada."})
            return
        resource = path.removeprefix("/api/")
        if resource not in self.service.RESOURCES:
            raise AppError("A área pedida não existe.", 404)
        record = self.service.create(resource, self._body())
        self._json(record, 201)

    def do_PUT(self) -> None:
        self._handle(self._put)

    def _put(self) -> None:
        parts = urlparse(self.path).path.strip("/").split("/")
        if len(parts) != 3 or parts[0] != "api" or parts[1] not in self.service.RESOURCES:
            raise AppError("O registo pedido não existe.", 404)
        try:
            record_id = int(parts[2])
        except ValueError as exc:
            raise AppError("O identificador do registo não é válido.") from exc
        self._json(self.service.update(parts[1], record_id, self._body()))

    def do_DELETE(self) -> None:
        self._handle(self._delete)

    def _delete(self) -> None:
        parts = urlparse(self.path).path.strip("/").split("/")
        if len(parts) != 3 or parts[0] != "api" or parts[1] not in self.service.RESOURCES:
            raise AppError("O registo pedido não existe.", 404)
        try:
            record_id = int(parts[2])
        except ValueError as exc:
            raise AppError("O identificador do registo não é válido.") from exc
        self.service.delete(parts[1], record_id)
        self._json({"mensagem": "Registo eliminado."})

    def log_message(self, fmt: str, *args: object) -> None:
        logging.info("%s - %s", self.address_string(), fmt % args)


def create_server(db_path: str | Path, host: str = "127.0.0.1", port: int = 8787) -> OficinaHTTPServer:
    database = Database(db_path)
    database.initialize()
    server = OficinaHTTPServer((host, port), OficinaHandler)
    server.service = Service(database)  # type: ignore[attr-defined]
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Gestão local de uma oficina de bicicletas.")
    parser.add_argument("--db", default=str(ROOT / "dados" / "oficinatrack.sqlite3"), help="Caminho da base SQLite.")
    parser.add_argument("--host", default="127.0.0.1", help="Endereço de escuta (por omissão, apenas local).")
    parser.add_argument("--port", type=int, default=8787, help="Porta HTTP (por omissão: 8787).")
    args = parser.parse_args()
    server = create_server(args.db, args.host, args.port)
    logging.info("OficinaTrack disponível em http://%s:%s (base: %s)", args.host, args.port, args.db)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logging.info("A aplicação foi encerrada.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
