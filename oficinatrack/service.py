from __future__ import annotations

import csv
import io
import re
import sqlite3
import tempfile
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable

from oficinatrack.db import Database
from oficinatrack.errors import AppError


class Service:
    RESOURCES = {"clientes", "bicicletas", "reparacoes", "tarefas"}
    STATES = {"Recebida", "Em reparação", "Aguarda peças", "Pronta", "Entregue", "Cancelada"}
    PRIORITIES = {"Baixa", "Normal", "Alta", "Urgente"}
    TRANSITIONS = {
        "Recebida": {"Em reparação", "Aguarda peças", "Cancelada"},
        "Em reparação": {"Aguarda peças", "Pronta", "Cancelada"},
        "Aguarda peças": {"Em reparação", "Cancelada"},
        "Pronta": {"Em reparação", "Entregue"},
        "Entregue": set(),
        "Cancelada": set(),
    }

    def __init__(self, database: Database, today: Callable[[], date] = date.today) -> None:
        self.database = database
        self.today = today

    @staticmethod
    def _normalize(value: str) -> str:
        decomposed = unicodedata.normalize("NFKD", value.casefold())
        return "".join(char for char in decomposed if not unicodedata.combining(char))

    @staticmethod
    def _text(
        data: dict[str, Any],
        field: str,
        label: str,
        maximum: int,
        required: bool = True,
    ) -> str:
        value = data.get(field, "")
        if not isinstance(value, str):
            raise AppError(f"O campo «{label}» tem de ser texto.")
        value = value.strip()
        if required and not value:
            raise AppError(f"Indique {label.lower()}.")
        if len(value) > maximum:
            raise AppError(f"O campo «{label}» não pode exceder {maximum} caracteres.")
        return value

    @staticmethod
    def _integer(value: Any, label: str, minimum: int, maximum: int) -> int:
        if isinstance(value, bool):
            raise AppError(f"O campo «{label}» tem de ser um número inteiro.")
        if isinstance(value, int):
            result = value
        elif isinstance(value, str) and re.fullmatch(r"\d+", value.strip()):
            result = int(value.strip())
        else:
            raise AppError(f"O campo «{label}» tem de ser um número inteiro.")
        if not minimum <= result <= maximum:
            raise AppError(f"O campo «{label}» tem de estar entre {minimum} e {maximum}.")
        return result

    @staticmethod
    def _boolean(value: Any, label: str) -> int:
        if value is True or (type(value) is int and value == 1) or value == "1" or value == "true":
            return 1
        if value is False or (type(value) is int and value == 0) or value == "0" or value == "false":
            return 0
        raise AppError(f"Indique se «{label}» está ativo ou inativo.")

    @staticmethod
    def _date_value(value: Any, label: str, optional: bool = False) -> date | None:
        if optional and (value is None or value == ""):
            return None
        if not isinstance(value, str):
            raise AppError(f"A data de {label.lower()} tem de usar o formato AAAA-MM-DD.")
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise AppError(f"A data de {label.lower()} não é válida; use AAAA-MM-DD.") from exc
        if parsed.isoformat() != value:
            raise AppError(f"A data de {label.lower()} tem de usar o formato AAAA-MM-DD.")
        return parsed

    @staticmethod
    def _money_cents(data: dict[str, Any]) -> int:
        if "preco_unitario_centimos" in data:
            return Service._integer(data["preco_unitario_centimos"], "preço unitário", 0, 1_000_000)
        value = data.get("preco_unitario", "")
        if not isinstance(value, str) or not re.fullmatch(r"\d{1,4}(?:[.,]\d{1,2})?", value.strip()):
            raise AppError("Indique um preço válido, com até duas casas decimais.")
        try:
            amount = Decimal(value.strip().replace(",", "."))
        except InvalidOperation as exc:
            raise AppError("Indique um preço válido.") from exc
        cents = int(amount * 100)
        if Decimal(cents) != amount * 100 or not 0 <= cents <= 1_000_000:
            raise AppError("O preço unitário tem de estar entre 0,00 € e 10 000,00 €.")
        return cents

    def _date_today(self) -> date:
        return self.today()

    def _row(self, table: str, record_id: int) -> dict[str, Any]:
        queries = {
            "clientes": "SELECT * FROM clientes WHERE id = ?",
            "bicicletas": """SELECT b.*, c.nome AS cliente_nome, c.codigo AS cliente_codigo
                              FROM bicicletas b JOIN clientes c ON c.id = b.cliente_id WHERE b.id = ?""",
            "reparacoes": """SELECT r.*, 'REP-' || printf('%04d', r.id) AS referencia,
                                     b.codigo AS bicicleta_codigo, b.marca, b.modelo,
                                     c.nome AS cliente_nome,
                                     COALESCE((SELECT SUM(t.quantidade * t.preco_unitario_centimos)
                                               FROM tarefas t WHERE t.reparacao_id = r.id), 0) AS total_centimos
                              FROM reparacoes r JOIN bicicletas b ON b.id = r.bicicleta_id
                              JOIN clientes c ON c.id = b.cliente_id WHERE r.id = ?""",
            "tarefas": """SELECT t.*, r.descricao AS reparacao_descricao, r.estado AS reparacao_estado,
                                  r.data_fecho, b.codigo AS bicicleta_codigo
                           FROM tarefas t JOIN reparacoes r ON r.id = t.reparacao_id
                           JOIN bicicletas b ON b.id = r.bicicleta_id WHERE t.id = ?""",
        }
        with self.database.connect() as connection:
            row = connection.execute(queries[table], (record_id,)).fetchone()
        if row is None:
            raise AppError("O registo pedido não foi encontrado.", 404)
        return dict(row)

    @staticmethod
    def _friendly_database_error(error: sqlite3.IntegrityError) -> AppError:
        message = str(error).lower()
        if "unique" in message and "codigo" in message:
            return AppError("Já existe um registo com esse código.", 409)
        if "uma_reparacao_aberta" in message or ("unique" in message and "bicicleta_id" in message):
            return AppError("Esta bicicleta já tem uma reparação aberta.", 409)
        if "foreign key" in message:
            return AppError("O registo está associado a outros dados e não pode ser eliminado.", 409)
        if "check constraint" in message:
            return AppError("Os dados não respeitam as regras da aplicação.")
        return AppError("Não foi possível guardar os dados indicados.")

    def _validate_client(self, data: dict[str, Any]) -> dict[str, Any]:
        fields = {
            "codigo": self._text(data, "codigo", "código", 24),
            "nome": self._text(data, "nome", "nome", 100),
            "telefone": self._text(data, "telefone", "telefone", 30, False),
            "email": self._text(data, "email", "e-mail", 120, False),
            "ativo": self._boolean(data.get("ativo", True), "cliente"),
            "observacoes": self._text(data, "observacoes", "observações", 500, False),
        }
        if fields["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", fields["email"]):
            raise AppError("Indique um endereço de e-mail válido.")
        return fields

    def _validate_bike(self, data: dict[str, Any]) -> dict[str, Any]:
        return {
            "codigo": self._text(data, "codigo", "código", 24),
            "cliente_id": self._integer(data.get("cliente_id"), "cliente", 1, 2_147_483_647),
            "marca": self._text(data, "marca", "marca", 60),
            "modelo": self._text(data, "modelo", "modelo", 60),
            "tipo": self._text(data, "tipo", "tipo", 40),
            "cor": self._text(data, "cor", "cor", 40, False),
            "ativo": self._boolean(data.get("ativo", True), "bicicleta"),
            "observacoes": self._text(data, "observacoes", "observações", 500, False),
        }

    def _validate_repair_fields(self, data: dict[str, Any]) -> dict[str, Any]:
        description = self._text(data, "descricao", "descrição", 500)
        priority = data.get("prioridade", "Normal")
        if not isinstance(priority, str) or priority not in self.PRIORITIES:
            raise AppError("Selecione uma prioridade válida.")
        responsible = self._text(data, "responsavel", "responsável", 100)
        entry = self._date_value(data.get("data_entrada"), "entrada")
        due = self._date_value(data.get("data_prevista"), "prazo")
        assert entry is not None and due is not None
        if entry > self._date_today():
            raise AppError("A data de entrada não pode ser futura.")
        if due < entry:
            raise AppError("O prazo não pode ser anterior à data de entrada.")
        return {
            "descricao": description,
            "prioridade": priority,
            "responsavel": responsible,
            "data_entrada": entry,
            "data_prevista": due,
            "observacoes": self._text(data, "observacoes", "observações", 1000, False),
        }

    def _validate_task(self, data: dict[str, Any]) -> dict[str, Any]:
        return {
            "descricao": self._text(data, "descricao", "descrição", 200),
            "quantidade": self._integer(data.get("quantidade"), "quantidade", 1, 99),
            "preco_unitario_centimos": self._money_cents(data),
            "concluida": self._boolean(data.get("concluida", False), "tarefa"),
        }

    def _ensure_active_customer_and_bike(self, connection: sqlite3.Connection, bike_id: int) -> None:
        row = connection.execute(
            """SELECT b.ativo AS bicicleta_ativa, c.ativo AS cliente_ativo
               FROM bicicletas b JOIN clientes c ON c.id = b.cliente_id WHERE b.id = ?""",
            (bike_id,),
        ).fetchone()
        if row is None:
            raise AppError("A bicicleta selecionada não existe.", 404)
        if not row["cliente_ativo"] or not row["bicicleta_ativa"]:
            raise AppError("Só é possível abrir uma reparação para uma bicicleta e um cliente ativos.", 409)

    def _validate_close_date(self, connection: sqlite3.Connection, repair_id: int, start: date, close: date) -> None:
        if close < start or close > self._date_today():
            raise AppError("A data de fecho tem de estar entre a entrada e o dia de hoje.")
        latest = connection.execute(
            "SELECT MAX(data_conclusao) FROM tarefas WHERE reparacao_id = ? AND concluida = 1",
            (repair_id,),
        ).fetchone()[0]
        if latest and close.isoformat() < latest:
            raise AppError("A data de fecho não pode anteceder a conclusão de uma tarefa.")

    def create(self, resource: str, data: dict[str, Any]) -> dict[str, Any]:
        if resource not in self.RESOURCES:
            raise AppError("A área pedida não existe.", 404)
        try:
            with self.database.transaction() as connection:
                if resource == "clientes":
                    fields = self._validate_client(data)
                    cursor = connection.execute(
                        """INSERT INTO clientes (codigo, nome, telefone, email, ativo, observacoes)
                           VALUES (:codigo, :nome, :telefone, :email, :ativo, :observacoes)""",
                        fields,
                    )
                elif resource == "bicicletas":
                    fields = self._validate_bike(data)
                    if connection.execute("SELECT 1 FROM clientes WHERE id = ?", (fields["cliente_id"],)).fetchone() is None:
                        raise AppError("O cliente selecionado não existe.", 404)
                    cursor = connection.execute(
                        """INSERT INTO bicicletas (codigo, cliente_id, marca, modelo, tipo, cor, ativo, observacoes)
                           VALUES (:codigo, :cliente_id, :marca, :modelo, :tipo, :cor, :ativo, :observacoes)""",
                        fields,
                    )
                elif resource == "reparacoes":
                    bike_id = self._integer(data.get("bicicleta_id"), "bicicleta", 1, 2_147_483_647)
                    fields = self._validate_repair_fields(data)
                    self._ensure_active_customer_and_bike(connection, bike_id)
                    last_close = connection.execute(
                        """SELECT MAX(data_fecho) FROM reparacoes
                           WHERE bicicleta_id = ? AND data_fecho IS NOT NULL""",
                        (bike_id,),
                    ).fetchone()[0]
                    if last_close and fields["data_entrada"].isoformat() < last_close:
                        raise AppError("A nova reparação não pode começar antes do último fecho desta bicicleta.")
                    cursor = connection.execute(
                        """INSERT INTO reparacoes
                           (bicicleta_id, descricao, prioridade, estado, responsavel, data_entrada, data_prevista, observacoes)
                           VALUES (?, ?, ?, 'Recebida', ?, ?, ?, ?)""",
                        (bike_id, fields["descricao"], fields["prioridade"], fields["responsavel"],
                         fields["data_entrada"].isoformat(), fields["data_prevista"].isoformat(), fields["observacoes"]),
                    )
                else:
                    repair_id = self._integer(data.get("reparacao_id"), "reparação", 1, 2_147_483_647)
                    fields = self._validate_task(data)
                    repair = connection.execute("SELECT estado FROM reparacoes WHERE id = ?", (repair_id,)).fetchone()
                    if repair is None:
                        raise AppError("A reparação selecionada não existe.", 404)
                    if repair["estado"] in {"Pronta", "Entregue", "Cancelada"}:
                        raise AppError("Não é possível adicionar tarefas a uma reparação pronta ou encerrada.", 409)
                    completed_date = self._date_today().isoformat() if fields["concluida"] else None
                    cursor = connection.execute(
                        """INSERT INTO tarefas
                           (reparacao_id, descricao, quantidade, preco_unitario_centimos, concluida, data_conclusao)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (repair_id, fields["descricao"], fields["quantidade"], fields["preco_unitario_centimos"],
                         fields["concluida"], completed_date),
                    )
                record_id = cursor.lastrowid
        except sqlite3.IntegrityError as exc:
            raise self._friendly_database_error(exc) from exc
        return self._row(resource, int(record_id))

    def update(self, resource: str, record_id: int, data: dict[str, Any]) -> dict[str, Any]:
        if resource not in self.RESOURCES:
            raise AppError("A área pedida não existe.", 404)
        try:
            with self.database.transaction() as connection:
                existing = connection.execute(
                    f"SELECT * FROM {resource} WHERE id = ?", (record_id,)
                ).fetchone()
                if existing is None:
                    raise AppError("O registo pedido não foi encontrado.", 404)
                if resource == "clientes":
                    fields = self._validate_client(data)
                    if existing["ativo"] and not fields["ativo"]:
                        open_repairs = connection.execute(
                            """SELECT 1 FROM bicicletas b JOIN reparacoes r ON r.bicicleta_id = b.id
                               WHERE b.cliente_id = ? AND r.estado NOT IN ('Entregue', 'Cancelada') LIMIT 1""",
                            (record_id,),
                        ).fetchone()
                        if open_repairs:
                            raise AppError("Não é possível inativar um cliente com reparações abertas.", 409)
                    connection.execute(
                        """UPDATE clientes SET codigo=:codigo, nome=:nome, telefone=:telefone, email=:email,
                           ativo=:ativo, observacoes=:observacoes WHERE id=:id""",
                        {**fields, "id": record_id},
                    )
                elif resource == "bicicletas":
                    fields = self._validate_bike(data)
                    if connection.execute("SELECT 1 FROM clientes WHERE id = ?", (fields["cliente_id"],)).fetchone() is None:
                        raise AppError("O cliente selecionado não existe.", 404)
                    if existing["cliente_id"] != fields["cliente_id"]:
                        has_history = connection.execute(
                            "SELECT 1 FROM reparacoes WHERE bicicleta_id = ? LIMIT 1", (record_id,)
                        ).fetchone()
                        if has_history:
                            raise AppError("O proprietário de uma bicicleta com histórico não pode ser alterado.", 409)
                    if existing["ativo"] and not fields["ativo"]:
                        open_repair = connection.execute(
                            """SELECT 1 FROM reparacoes WHERE bicicleta_id = ?
                               AND estado NOT IN ('Entregue', 'Cancelada') LIMIT 1""",
                            (record_id,),
                        ).fetchone()
                        if open_repair:
                            raise AppError("Não é possível inativar uma bicicleta com uma reparação aberta.", 409)
                    connection.execute(
                        """UPDATE bicicletas SET codigo=:codigo, cliente_id=:cliente_id, marca=:marca, modelo=:modelo,
                           tipo=:tipo, cor=:cor, ativo=:ativo, observacoes=:observacoes WHERE id=:id""",
                        {**fields, "id": record_id},
                    )
                elif resource == "reparacoes":
                    if existing["estado"] in {"Entregue", "Cancelada"}:
                        raise AppError("As reparações entregues ou canceladas são finais e não podem ser alteradas.", 409)
                    fields = self._validate_repair_fields(data)
                    if "bicicleta_id" in data and self._integer(data["bicicleta_id"], "bicicleta", 1, 2_147_483_647) != existing["bicicleta_id"]:
                        raise AppError("A bicicleta de uma reparação não pode ser alterada.", 409)
                    if fields["data_entrada"].isoformat() != existing["data_entrada"]:
                        raise AppError("A data de entrada de uma reparação não pode ser alterada.", 409)
                    status = data.get("estado", existing["estado"])
                    if not isinstance(status, str) or status not in self.STATES:
                        raise AppError("Selecione um estado válido.")
                    if status != existing["estado"]:
                        self._transition(connection, record_id, existing["estado"], status)
                    close = existing["data_fecho"]
                    if status in {"Entregue", "Cancelada"}:
                        close_date = self._date_today()
                        self._validate_close_date(
                            connection, record_id, fields["data_entrada"], close_date
                        )
                        close = close_date.isoformat()
                    elif existing["estado"] == "Pronta" and status == "Em reparação":
                        close = None
                    connection.execute(
                        """UPDATE reparacoes SET descricao=?, prioridade=?, estado=?, responsavel=?,
                           data_prevista=?, data_fecho=?, observacoes=? WHERE id=?""",
                        (fields["descricao"], fields["prioridade"], status, fields["responsavel"],
                         fields["data_prevista"].isoformat(), close, fields["observacoes"], record_id),
                    )
                else:
                    if existing["reparacao_id"] != self._integer(data.get("reparacao_id", existing["reparacao_id"]), "reparação", 1, 2_147_483_647):
                        raise AppError("A tarefa não pode ser transferida para outra reparação.", 409)
                    repair = connection.execute(
                        "SELECT estado, data_fecho, data_entrada FROM reparacoes WHERE id = ?",
                        (existing["reparacao_id"],),
                    ).fetchone()
                    if repair["estado"] in {"Pronta", "Entregue", "Cancelada"}:
                        raise AppError("As tarefas de uma reparação pronta ou encerrada estão protegidas.", 409)
                    fields = self._validate_task(data)
                    completed_date = existing["data_conclusao"]
                    if fields["concluida"] and not existing["concluida"]:
                        completed_date = self._date_today().isoformat()
                    elif not fields["concluida"]:
                        completed_date = None
                    if completed_date and completed_date < repair["data_entrada"]:
                        raise AppError("A conclusão de uma tarefa não pode anteceder a entrada da reparação.")
                    if repair["data_fecho"] and completed_date and completed_date > repair["data_fecho"]:
                        raise AppError("A conclusão da tarefa não pode ser posterior ao fecho da reparação.")
                    connection.execute(
                        """UPDATE tarefas SET descricao=?, quantidade=?, preco_unitario_centimos=?,
                           concluida=?, data_conclusao=? WHERE id=?""",
                        (fields["descricao"], fields["quantidade"], fields["preco_unitario_centimos"],
                         fields["concluida"], completed_date, record_id),
                    )
        except sqlite3.IntegrityError as exc:
            raise self._friendly_database_error(exc) from exc
        return self._row(resource, record_id)

    def _transition(self, connection: sqlite3.Connection, repair_id: int, current: str, target: str) -> None:
        if target not in self.TRANSITIONS[current]:
            raise AppError(f"Não é permitido passar de «{current}» para «{target}».", 409)
        if target == "Pronta":
            tasks = connection.execute(
                """SELECT COUNT(*) AS total,
                          COALESCE(SUM(CASE WHEN concluida = 1 THEN 1 ELSE 0 END), 0) AS concluidas
                   FROM tarefas WHERE reparacao_id = ?""",
                (repair_id,),
            ).fetchone()
            if tasks["total"] == 0:
                raise AppError("Adicione pelo menos uma tarefa antes de marcar a reparação como pronta.", 409)
            if tasks["total"] != tasks["concluidas"]:
                raise AppError("Conclua todas as tarefas antes de marcar a reparação como pronta.", 409)

    def delete(self, resource: str, record_id: int) -> None:
        if resource not in self.RESOURCES:
            raise AppError("A área pedida não existe.", 404)
        try:
            with self.database.transaction() as connection:
                row = connection.execute(f"SELECT * FROM {resource} WHERE id = ?", (record_id,)).fetchone()
                if row is None:
                    raise AppError("O registo pedido não foi encontrado.", 404)
                if resource == "reparacoes":
                    count = connection.execute(
                        "SELECT COUNT(*) FROM tarefas WHERE reparacao_id = ?", (record_id,)
                    ).fetchone()[0]
                    if row["estado"] != "Cancelada" or count:
                        raise AppError("Só é possível eliminar uma reparação cancelada e sem tarefas.", 409)
                if resource == "tarefas":
                    repair = connection.execute(
                        "SELECT estado FROM reparacoes WHERE id = ?", (row["reparacao_id"],)
                    ).fetchone()
                    if repair["estado"] in {"Pronta", "Entregue", "Cancelada"}:
                        raise AppError("Não é possível eliminar tarefas de uma reparação pronta ou encerrada.", 409)
                connection.execute(f"DELETE FROM {resource} WHERE id = ?", (record_id,))
        except sqlite3.IntegrityError as exc:
            raise self._friendly_database_error(exc) from exc

    def list(self, resource: str, filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        if resource not in self.RESOURCES:
            raise AppError("A área pedida não existe.", 404)
        filters = filters or {}
        queries = {
            "clientes": "SELECT * FROM clientes ORDER BY nome COLLATE NOCASE",
            "bicicletas": """SELECT b.*, c.nome AS cliente_nome, c.codigo AS cliente_codigo
                              FROM bicicletas b JOIN clientes c ON c.id = b.cliente_id
                              ORDER BY b.codigo COLLATE NOCASE""",
            "reparacoes": """SELECT r.*, 'REP-' || printf('%04d', r.id) AS referencia,
                                     b.codigo AS bicicleta_codigo, b.marca, b.modelo,
                                     c.nome AS cliente_nome,
                                     COALESCE((SELECT SUM(t.quantidade * t.preco_unitario_centimos)
                                               FROM tarefas t WHERE t.reparacao_id = r.id), 0) AS total_centimos,
                                     (SELECT COUNT(*) FROM tarefas t WHERE t.reparacao_id = r.id) AS total_tarefas,
                                     (SELECT COUNT(*) FROM tarefas t WHERE t.reparacao_id = r.id AND t.concluida = 1) AS tarefas_concluidas
                              FROM reparacoes r JOIN bicicletas b ON b.id = r.bicicleta_id
                              JOIN clientes c ON c.id = b.cliente_id ORDER BY r.id DESC""",
            "tarefas": """SELECT t.*, r.descricao AS reparacao_descricao, r.estado AS reparacao_estado,
                                  r.data_fecho, b.codigo AS bicicleta_codigo
                           FROM tarefas t JOIN reparacoes r ON r.id = t.reparacao_id
                           JOIN bicicletas b ON b.id = r.bicicleta_id ORDER BY t.id DESC""",
        }
        with self.database.connect() as connection:
            records = [dict(row) for row in connection.execute(queries[resource])]
        search = self._normalize(str(filters.get("q", "")).strip())
        if search:
            keys = {
                "clientes": ("codigo", "nome", "telefone", "email", "observacoes"),
                "bicicletas": ("codigo", "cliente_nome", "cliente_codigo", "marca", "modelo", "tipo", "cor"),
                "reparacoes": ("descricao", "responsavel", "cliente_nome", "bicicleta_codigo", "marca", "modelo", "referencia"),
                "tarefas": ("descricao", "reparacao_descricao", "bicicleta_codigo"),
            }[resource]
            records = [
                row for row in records
                if any(search in self._normalize(str(row.get(key, ""))) for key in keys)
            ]
        if resource == "clientes" or resource == "bicicletas":
            self._filter_active(records, filters)
        if resource == "bicicletas":
            self._filter_exact(records, filters, "tipo", "tipo")
            self._filter_exact(records, filters, "cliente_id", "cliente_id")
        if resource == "reparacoes":
            self._filter_exact(records, filters, "estado", "estado")
            self._filter_exact(records, filters, "prioridade", "prioridade")
            if filters.get("atrasadas") in {"1", "true", True}:
                today = self._date_today().isoformat()
                records = [
                    row for row in records
                    if row["estado"] in {"Recebida", "Em reparação", "Aguarda peças"}
                    and row["data_prevista"] < today
                ]
        if resource == "tarefas":
            self._filter_exact(records, filters, "reparacao_id", "reparacao_id")
            completed = filters.get("concluida")
            if completed in {"0", "1", "true", "false", True, False}:
                wanted = completed in {"1", "true", True}
                records = [row for row in records if bool(row["concluida"]) is wanted]
        return records

    @staticmethod
    def _filter_active(records: list[dict[str, Any]], filters: dict[str, Any]) -> None:
        value = filters.get("ativo")
        if value in {"0", "1", "true", "false", True, False}:
            wanted = value in {"1", "true", True}
            records[:] = [row for row in records if bool(row["ativo"]) is wanted]

    @staticmethod
    def _filter_exact(records: list[dict[str, Any]], filters: dict[str, Any], filter_name: str, field: str) -> None:
        value = filters.get(filter_name)
        if value not in (None, ""):
            records[:] = [row for row in records if str(row.get(field)) == str(value)]

    def summary(self) -> dict[str, Any]:
        repairs = self.list("reparacoes")
        open_repairs = [row for row in repairs if row["estado"] not in {"Entregue", "Cancelada"}]
        today = self._date_today().isoformat()
        overdue = [
            row for row in open_repairs
            if row["estado"] in {"Recebida", "Em reparação", "Aguarda peças"}
            and row["data_prevista"] < today
        ]
        with self.database.connect() as connection:
            pending_tasks = connection.execute(
                """SELECT COUNT(*) FROM tarefas t JOIN reparacoes r ON r.id = t.reparacao_id
                   WHERE t.concluida = 0 AND r.estado NOT IN ('Entregue', 'Cancelada')"""
            ).fetchone()[0]
            clients = connection.execute("SELECT COUNT(*) FROM clientes").fetchone()[0]
            bikes = connection.execute("SELECT COUNT(*) FROM bicicletas").fetchone()[0]
        total_open_cents = sum(row["total_centimos"] for row in open_repairs)
        return {
            "clientes": clients,
            "bicicletas": bikes,
            "reparacoes_abertas": len(open_repairs),
            "em_reparacao": sum(row["estado"] == "Em reparação" for row in open_repairs),
            "a_aguardar_pecas": sum(row["estado"] == "Aguarda peças" for row in open_repairs),
            "prontas_levantamento": sum(row["estado"] == "Pronta" for row in open_repairs),
            "atrasadas": len(overdue),
            "urgentes_atrasadas": sum(row["prioridade"] == "Urgente" for row in overdue),
            "tarefas_pendentes": pending_tasks,
            "valor_curso_centimos": total_open_cents,
            "taxa_atraso": round(len(overdue) * 100 / len(open_repairs), 1) if open_repairs else 0,
            "reparacoes_urgentes": sum(row["prioridade"] == "Urgente" for row in open_repairs),
        }

    def export_csv(self, resource: str) -> str:
        records = self.list(resource)
        fields = {
            "clientes": ("codigo", "nome", "telefone", "email", "ativo", "observacoes"),
            "bicicletas": ("codigo", "cliente_codigo", "cliente_nome", "marca", "modelo", "tipo", "cor", "ativo"),
            "reparacoes": (
                "id", "bicicleta_codigo", "cliente_nome", "descricao", "prioridade", "estado",
                "responsavel", "data_entrada", "data_prevista", "data_fecho", "total_centimos",
            ),
            "tarefas": (
                "id", "reparacao_id", "reparacao_descricao", "bicicleta_codigo", "descricao",
                "quantidade", "preco_unitario_centimos", "concluida", "data_conclusao",
            ),
        }.get(resource)
        if fields is None:
            raise AppError("A área pedida não existe.", 404)
        output = io.StringIO(newline="")
        writer = csv.writer(output, delimiter=";", lineterminator="\r\n")
        writer.writerow(fields)
        for row in records:
            values = []
            for field in fields:
                value = row.get(field, "")
                text = "" if value is None else str(value)
                if text.startswith(("=", "+", "-", "@", "\t", "\r")):
                    text = "'" + text
                values.append(text)
            writer.writerow(values)
        return output.getvalue()

    def backup(self) -> bytes:
        with tempfile.TemporaryDirectory(prefix="oficinatrack-backup-") as directory:
            backup_path = Path(directory) / "backup.sqlite3"
            with self.database.connect() as source:
                destination = sqlite3.connect(backup_path)
                try:
                    source.backup(destination)
                finally:
                    destination.close()
            return backup_path.read_bytes()

    def restore(self, content: bytes) -> None:
        if not content.startswith(b"SQLite format 3\x00"):
            raise AppError("O ficheiro selecionado não é uma cópia SQLite válida.")
        with tempfile.TemporaryDirectory(prefix="oficinatrack-restore-") as directory:
            temporary_path = Path(directory) / "restauro.sqlite3"
            temporary_path.write_bytes(content)
            try:
                source = sqlite3.connect(f"file:{temporary_path.as_posix()}?mode=ro", uri=True)
                source.row_factory = sqlite3.Row
                result = source.execute("PRAGMA quick_check").fetchone()[0]
                tables = {
                    row[0] for row in source.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                required = {"configuracao", "clientes", "bicicletas", "reparacoes", "tarefas"}
                if result != "ok" or not required.issubset(tables):
                    source.close()
                    raise AppError("A cópia está danificada ou não pertence ao OficinaTrack.")
                version = source.execute(
                    "SELECT valor FROM configuracao WHERE chave = 'versao_esquema'"
                ).fetchone()
                if version is None or version["valor"] != "1":
                    source.close()
                    raise AppError("A cópia pertence a uma versão incompatível do OficinaTrack.")
                if source.execute("PRAGMA foreign_key_check").fetchone():
                    source.close()
                    raise AppError("A cópia contém relações inválidas e não pode ser restaurada.")
            except sqlite3.DatabaseError as exc:
                raise AppError("Não foi possível ler a cópia de segurança SQLite.") from exc
            try:
                with self.database.connect() as destination:
                    source.backup(destination)
            finally:
                source.close()
