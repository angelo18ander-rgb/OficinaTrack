from __future__ import annotations

import sqlite3
from datetime import date, timedelta


def seed_database(connection: sqlite3.Connection) -> None:
    if connection.execute("SELECT 1 FROM configuracao WHERE chave = 'dados_exemplo'").fetchone():
        return

    clients = [
        ("CLI-001", "Rita Exemplo", "912 345 001", "rita@example.pt", 1, "Cliente de demonstração"),
        ("CLI-002", "Miguel Andrade", "912 345 002", "miguel@example.pt", 1, ""),
        ("CLI-003", "Inês Martins", "912 345 003", "ines@example.pt", 1, ""),
        ("CLI-004", "João Costa", "912 345 004", "joao@example.pt", 1, ""),
        ("CLI-005", "Sofia Almeida", "912 345 005", "sofia@example.pt", 1, ""),
        ("CLI-006", "Cliente Inativo", "", "", 0, "Exemplo para filtros"),
    ]
    connection.executemany(
        "INSERT INTO clientes (codigo, nome, telefone, email, ativo, observacoes) VALUES (?, ?, ?, ?, ?, ?)",
        clients,
    )
    bikes = [
        ("BIC-001", 1, "Marca Escola", "Urbana", "Urbana", "Azul", 1, ""),
        ("BIC-002", 2, "Trek", "Marlin 7", "Montanha", "Verde", 1, ""),
        ("BIC-003", 3, "Specialized", "Allez", "Estrada", "Preta", 1, ""),
        ("BIC-004", 4, "Orbea", "Vector", "Urbana", "Branca", 1, ""),
        ("BIC-005", 5, "Cannondale", "Trail", "Montanha", "Vermelha", 1, ""),
        ("BIC-006", 1, "Giant", "Escape", "Urbana", "Cinzenta", 1, ""),
        ("BIC-007", 2, "Bianchi", "Via Nirone", "Estrada", "Azul", 1, ""),
        ("BIC-008", 6, "Decathlon", "Elops", "Urbana", "Preta", 0, ""),
    ]
    connection.executemany(
        "INSERT INTO bicicletas (codigo, cliente_id, marca, modelo, tipo, cor, ativo, observacoes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        bikes,
    )

    today = date.today()
    repairs = [
        (1, 1, "Revisão de travões e transmissão", "Urgente", "Em reparação", "Rui", -9, -2, None, "Aguarda diagnóstico final"),
        (2, 2, "Substituição de corrente", "Alta", "Em reparação", "Ana", -7, -1, None, ""),
        (3, 3, "Substituir pneu traseiro", "Normal", "Aguarda peças", "Rui", -4, 3, None, "Câmara de ar encomendada"),
        (4, 4, "Revisão geral concluída", "Normal", "Pronta", "Ana", -5, -2, None, "A aguardar levantamento"),
        (5, 5, "Afinação de mudanças", "Baixa", "Recebida", "Rui", 0, 5, None, ""),
        (6, 7, "Revisão anual", "Normal", "Entregue", "Ana", -20, -12, today - timedelta(days=12), ""),
        (7, 8, "Ordem de demonstração cancelada", "Baixa", "Cancelada", "Rui", -15, -3, today - timedelta(days=3), "Sem tarefas associadas"),
    ]
    for repair_id, bike_id, description, priority, state, technician, entry_offset, due_offset, closed, notes in repairs:
        entry = today + timedelta(days=entry_offset)
        due = today + timedelta(days=due_offset)
        connection.execute(
            """INSERT INTO reparacoes
               (id, bicicleta_id, descricao, prioridade, estado, responsavel, data_entrada, data_prevista, data_fecho, observacoes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (repair_id, bike_id, description, priority, state, technician, entry.isoformat(), due.isoformat(), closed.isoformat() if closed else None, notes),
        )

    task_rows = [
        (1, "Substituir pastilhas", 2, 900, 0),
        (1, "Afinar transmissão", 1, 1200, 1),
        (2, "Substituir corrente", 1, 2500, 0),
        (2, "Lubrificar transmissão", 1, 500, 1),
        (2, "Verificar cassete", 1, 2500, 1),
        (3, "Substituir pneu", 1, 2000, 0),
        (3, "Montagem e afinação", 1, 1500, 0),
        (4, "Revisão de travões", 1, 2000, 1),
        (4, "Ajustar mudanças", 1, 1800, 1),
        (4, "Lubrificação geral", 1, 1000, 1),
        (5, "Diagnóstico inicial", 1, 3200, 0),
        (6, "Revisão e limpeza", 1, 5700, 1),
    ]
    for repair_id, description, quantity, unit_price, completed in task_rows:
        completed_offset = -13 if repair_id == 6 else -1
        completed_date = (today + timedelta(days=completed_offset)).isoformat() if completed else None
        connection.execute(
            """INSERT INTO tarefas
               (reparacao_id, descricao, quantidade, preco_unitario_centimos, concluida, data_conclusao)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (repair_id, description, quantity, unit_price, completed, completed_date),
        )
    connection.execute("INSERT INTO configuracao (chave, valor) VALUES ('dados_exemplo', '1')")
    connection.execute("INSERT INTO configuracao (chave, valor) VALUES ('versao_esquema', '1')")
