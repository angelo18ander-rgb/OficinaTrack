from __future__ import annotations

import tempfile
import threading
import unittest
from datetime import date, timedelta
from pathlib import Path

from oficinatrack.db import Database
from oficinatrack.errors import AppError
from oficinatrack.service import Service


FIXED_TODAY = date(2026, 12, 11)


class ServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temporary.name) / "teste.sqlite3")
        self.database.initialize()
        with self.database.transaction() as connection:
            connection.execute("DELETE FROM tarefas")
            connection.execute("DELETE FROM tarefas")
            connection.execute("DELETE FROM reparacoes")
            connection.execute("DELETE FROM bicicletas")
            connection.execute("DELETE FROM clientes")
            connection.execute("DELETE FROM configuracao WHERE chave = 'dados_exemplo'")
        self.service = Service(self.database, today=lambda: FIXED_TODAY)
        self.client = self.service.create("clientes", {
            "codigo": "CLI-TESTE", "nome": "Rita Exemplo", "telefone": "", "email": "", "ativo": True
        })
        self.bike = self.service.create("bicicletas", {
            "codigo": "BIC-TESTE", "cliente_id": self.client["id"],
            "marca": "Marca Escola", "modelo": "Urbana", "tipo": "Urbana", "cor": "Azul", "ativo": True
        })

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def repair_data(self, **overrides: object) -> dict[str, object]:
        data: dict[str, object] = {
            "bicicleta_id": self.bike["id"],
            "descricao": "Revisão de travões e transmissão",
            "prioridade": "Normal",
            "responsavel": "Rui",
            "data_entrada": FIXED_TODAY.isoformat(),
            "data_prevista": (FIXED_TODAY + timedelta(days=5)).isoformat(),
            "observacoes": "",
        }
        data.update(overrides)
        return data

    def task_data(self, repair_id: int, **overrides: object) -> dict[str, object]:
        data: dict[str, object] = {
            "reparacao_id": repair_id,
            "descricao": "Substituir pastilhas",
            "quantidade": 2,
            "preco_unitario_centimos": 900,
            "concluida": False,
        }
        data.update(overrides)
        return data

    def update_repair(self, repair: dict[str, object], **overrides: object) -> dict[str, object]:
        data = self.repair_data(**{
            "descricao": repair["descricao"],
            "prioridade": repair["prioridade"],
            "responsavel": repair["responsavel"],
            "data_entrada": repair["data_entrada"],
            "data_prevista": repair["data_prevista"],
            "observacoes": repair["observacoes"],
            "estado": repair["estado"],
            **overrides,
        })
        return self.service.update("reparacoes", int(repair["id"]), data)

    def test_seed_matches_documented_demo_totals(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = Database(Path(directory) / "seed.sqlite3")
            database.initialize()
            service = Service(database, today=lambda: FIXED_TODAY)
            summary = service.summary()
            self.assertEqual((summary["clientes"], summary["bicicletas"]), (6, 8))
            self.assertEqual(summary["reparacoes_abertas"], 5)
            self.assertEqual(summary["atrasadas"], 2)
            self.assertEqual(summary["urgentes_atrasadas"], 1)
            self.assertEqual(summary["a_aguardar_pecas"], 1)
            self.assertEqual(summary["prontas_levantamento"], 1)
            self.assertEqual(summary["tarefas_pendentes"], 5)
            self.assertEqual(summary["valor_curso_centimos"], 20_000)
            self.assertEqual(summary["taxa_atraso"], 40.0)
            database.initialize()
            self.assertEqual(len(service.list("reparacoes")), 7)

    def test_customer_and_bike_crud_and_case_insensitive_codes(self) -> None:
        updated = self.service.update("clientes", int(self.client["id"]), {
            "codigo": "cli-teste", "nome": "Rita Atualizada", "telefone": "912 000 000",
            "email": "rita@example.pt", "ativo": True, "observacoes": "Preferência de contacto"
        })
        self.assertEqual(updated["nome"], "Rita Atualizada")
        with self.assertRaisesRegex(AppError, "Já existe"):
            self.service.create("clientes", {"codigo": "CLI-TESTE", "nome": "Duplicado"})
        with self.assertRaisesRegex(AppError, "e-mail válido"):
            self.service.update("clientes", int(self.client["id"]), {
                "codigo": "CLI-TESTE", "nome": "Rita Exemplo", "email": "endereco-invalido"
            })
        self.assertEqual(self.service.list("bicicletas", {"q": "AZUL", "tipo": "Urbana"})[0]["id"], self.bike["id"])
        self.service.delete("bicicletas", int(self.bike["id"]))
        self.service.delete("clientes", int(self.client["id"]))
        self.assertEqual(self.service.list("clientes"), [])

    def test_repair_requires_active_customer_and_bike(self) -> None:
        self.service.update("clientes", int(self.client["id"]), {
            "codigo": "CLI-TESTE", "nome": "Rita Exemplo", "ativo": False
        })
        with self.assertRaisesRegex(AppError, "ativos"):
            self.service.create("reparacoes", self.repair_data())
        self.assertEqual(self.service.list("reparacoes"), [])

    def test_one_open_repair_per_bike_and_new_repair_after_delivery(self) -> None:
        repair = self.service.create("reparacoes", self.repair_data())
        with self.assertRaisesRegex(AppError, "já tem uma reparação aberta"):
            self.service.create("reparacoes", self.repair_data())
        with self.assertRaisesRegex(AppError, "não pode ser inativar|Não é possível inativar"):
            self.service.update("bicicletas", int(self.bike["id"]), {
                "codigo": "BIC-TESTE", "cliente_id": self.client["id"], "marca": "Marca Escola",
                "modelo": "Urbana", "tipo": "Urbana", "cor": "Azul", "ativo": False
            })
        repair = self.update_repair(repair, estado="Em reparação")
        task = self.service.create("tarefas", self.task_data(int(repair["id"]), concluida=True))
        repair = self.update_repair(repair, estado="Pronta")
        self.update_repair(repair, estado="Entregue")
        next_entry = FIXED_TODAY.isoformat()
        with self.assertRaisesRegex(AppError, "antes do último fecho"):
            self.service.create("reparacoes", self.repair_data(
                data_entrada=(FIXED_TODAY - timedelta(days=1)).isoformat(),
                data_prevista=(FIXED_TODAY - timedelta(days=1)).isoformat()
            ))
        next_repair = self.service.create("reparacoes", self.repair_data(data_entrada=next_entry, data_prevista=next_entry))
        self.assertEqual(next_repair["estado"], "Recebida")
        self.assertTrue(task["concluida"])

    def test_repair_timeline_and_immutable_identity(self) -> None:
        with self.assertRaisesRegex(AppError, "não pode ser futura"):
            self.service.create("reparacoes", self.repair_data(
                data_entrada=(FIXED_TODAY + timedelta(days=1)).isoformat()
            ))
        with self.assertRaisesRegex(AppError, "não pode ser anterior"):
            self.service.create("reparacoes", self.repair_data(
                data_prevista=(FIXED_TODAY - timedelta(days=1)).isoformat()
            ))
        repair = self.service.create("reparacoes", self.repair_data())
        with self.assertRaisesRegex(AppError, "não pode ser alterada"):
            self.update_repair(repair, data_entrada=(FIXED_TODAY - timedelta(days=1)).isoformat())
        with self.assertRaisesRegex(AppError, "Bicicleta de uma reparação|bicicleta de uma reparação"):
            self.service.update("reparacoes", int(repair["id"]), self.repair_data(bicicleta_id=999))

    def test_ready_requires_at_least_one_completed_task(self) -> None:
        repair = self.service.create("reparacoes", self.repair_data())
        repair = self.update_repair(repair, estado="Em reparação")
        with self.assertRaisesRegex(AppError, "pelo menos uma tarefa"):
            self.update_repair(repair, estado="Pronta")
        task = self.service.create("tarefas", self.task_data(int(repair["id"])))
        with self.assertRaisesRegex(AppError, "Conclua todas"):
            self.update_repair(repair, estado="Pronta")
        completed = self.service.update("tarefas", int(task["id"]), self.task_data(
            int(repair["id"]), concluida=True
        ))
        self.assertEqual(completed["data_conclusao"], FIXED_TODAY.isoformat())
        repair = self.update_repair(repair, estado="Pronta")
        with self.assertRaisesRegex(AppError, "estão protegidas"):
            self.service.update("tarefas", int(task["id"]), self.task_data(int(repair["id"]), concluida=False))
        repair = self.update_repair(repair, estado="Em reparação")
        reopened = self.service.update("tarefas", int(task["id"]), self.task_data(
            int(repair["id"]), concluida=False
        ))
        self.assertIsNone(reopened["data_conclusao"])
        with self.assertRaisesRegex(AppError, "Não é permitido"):
            self.update_repair(repair, estado="Entregue")

    def test_final_state_and_repair_deletion_preserve_history(self) -> None:
        repair = self.service.create("reparacoes", self.repair_data())
        with self.assertRaisesRegex(AppError, "Não é permitido"):
            self.update_repair(repair, estado="Entregue")
        with self.assertRaisesRegex(AppError, "Só é possível eliminar"):
            self.service.delete("reparacoes", int(repair["id"]))
        repair = self.update_repair(repair, estado="Cancelada")
        self.service.delete("reparacoes", int(repair["id"]))
        self.assertEqual(self.service.list("reparacoes"), [])

    def test_task_validation_costs_and_parent_are_protected(self) -> None:
        repair = self.service.create("reparacoes", self.repair_data())
        task = self.service.create("tarefas", self.task_data(
            int(repair["id"]), quantidade=3, preco_unitario_centimos=1995
        ))
        self.assertEqual(task["quantidade"] * task["preco_unitario_centimos"], 5985)
        with self.assertRaisesRegex(AppError, "número inteiro"):
            self.service.create("tarefas", self.task_data(int(repair["id"]), quantidade=1.5))
        invalid_money = self.task_data(int(repair["id"]))
        invalid_money.pop("preco_unitario_centimos")
        invalid_money["preco_unitario"] = "19,999"
        with self.assertRaisesRegex(AppError, "duas casas decimais"):
            self.service.create("tarefas", invalid_money)
        second = self.service.create("reparacoes", self.repair_data(
            bicicleta_id=self.service.create("bicicletas", {
                "codigo": "BIC-2", "cliente_id": self.client["id"], "marca": "Outra",
                "modelo": "Modelo", "tipo": "Estrada", "cor": "Verde"
            })["id"]
        ))
        with self.assertRaisesRegex(AppError, "não pode ser transferida"):
            self.service.update("tarefas", int(task["id"]), self.task_data(int(second["id"])))

    def test_owner_cannot_change_after_repair_history(self) -> None:
        self.service.create("reparacoes", self.repair_data())
        other = self.service.create("clientes", {"codigo": "CLI-2", "nome": "Outro Cliente"})
        with self.assertRaisesRegex(AppError, "proprietário"):
            self.service.update("bicicletas", int(self.bike["id"]), {
                "codigo": "BIC-TESTE", "cliente_id": other["id"], "marca": "Marca Escola",
                "modelo": "Urbana", "tipo": "Urbana", "cor": "Azul", "ativo": True
            })
        with self.assertRaisesRegex(AppError, "não podem ser eliminad|associado"):
            self.service.delete("clientes", int(self.client["id"]))

    def test_combined_search_and_dashboard_empty_state(self) -> None:
        self.service.create("bicicletas", {
            "codigo": "BIC-2", "cliente_id": self.client["id"], "marca": "Outra",
            "modelo": "Modelo", "tipo": "Estrada", "cor": "Verde"
        })
        repair = self.service.create("reparacoes", self.repair_data(
            prioridade="Urgente",
            data_entrada=(FIXED_TODAY - timedelta(days=3)).isoformat(),
            data_prevista=(FIXED_TODAY - timedelta(days=1)).isoformat()
        ))
        self.assertEqual(len(self.service.list("reparacoes", {
            "q": "TRAVOES", "prioridade": "Urgente", "atrasadas": "1"
        })), 1)
        self.assertEqual(len(self.service.list("reparacoes", {
            "q": "travões", "prioridade": "Normal", "atrasadas": "1"
        })), 0)
        self.assertEqual(self.service.summary()["atrasadas"], 1)
        with self.database.transaction() as connection:
            connection.execute("DELETE FROM reparacoes")
            connection.execute("DELETE FROM bicicletas")
            connection.execute("DELETE FROM clientes")
        empty = self.service.summary()
        self.assertEqual(empty["taxa_atraso"], 0)
        self.assertEqual(empty["valor_curso_centimos"], 0)
        self.assertEqual(len(self.service.list("reparacoes")), 0)
        self.assertEqual(repair["estado"], "Recebida")

    def test_csv_and_backup_restore(self) -> None:
        self.service.update("clientes", int(self.client["id"]), {
            "codigo": "=SUM(A1:A2)", "nome": "Rita Exemplo", "ativo": True
        })
        csv_text = self.service.export_csv("clientes")
        self.assertIn(";Rita Exemplo;", csv_text)
        self.assertIn("'=SUM(A1:A2)", csv_text)
        snapshot = self.service.backup()
        self.service.create("clientes", {"codigo": "CLI-extra", "nome": "Extra"})
        self.service.restore(snapshot)
        self.assertEqual(len(self.service.list("clientes")), 1)
        with self.assertRaisesRegex(AppError, "SQLite válida"):
            self.service.restore(b"nao e uma base")

    def test_concurrent_repair_creation_has_one_winner(self) -> None:
        barrier = threading.Barrier(2)
        results: list[str] = []

        def create() -> None:
            barrier.wait()
            try:
                self.service.create("reparacoes", self.repair_data())
                results.append("created")
            except AppError:
                results.append("rejected")

        workers = [threading.Thread(target=create) for _ in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=10)
        self.assertCountEqual(results, ["created", "rejected"])
        self.assertEqual(len(self.service.list("reparacoes")), 1)


if __name__ == "__main__":
    unittest.main()
