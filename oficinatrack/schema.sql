CREATE TABLE IF NOT EXISTS configuracao (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS clientes (
    id INTEGER PRIMARY KEY,
    codigo TEXT NOT NULL COLLATE NOCASE UNIQUE,
    nome TEXT NOT NULL,
    telefone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    ativo INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0, 1)),
    observacoes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS bicicletas (
    id INTEGER PRIMARY KEY,
    codigo TEXT NOT NULL COLLATE NOCASE UNIQUE,
    cliente_id INTEGER NOT NULL REFERENCES clientes(id) ON DELETE RESTRICT,
    marca TEXT NOT NULL,
    modelo TEXT NOT NULL,
    tipo TEXT NOT NULL,
    cor TEXT NOT NULL DEFAULT '',
    ativo INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0, 1)),
    observacoes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS reparacoes (
    id INTEGER PRIMARY KEY,
    bicicleta_id INTEGER NOT NULL REFERENCES bicicletas(id) ON DELETE RESTRICT,
    descricao TEXT NOT NULL,
    prioridade TEXT NOT NULL CHECK (prioridade IN ('Baixa', 'Normal', 'Alta', 'Urgente')),
    estado TEXT NOT NULL CHECK (estado IN ('Recebida', 'Em reparação', 'Aguarda peças', 'Pronta', 'Entregue', 'Cancelada')),
    responsavel TEXT NOT NULL,
    data_entrada TEXT NOT NULL,
    data_prevista TEXT NOT NULL,
    data_fecho TEXT,
    observacoes TEXT NOT NULL DEFAULT ''
);

CREATE UNIQUE INDEX IF NOT EXISTS uma_reparacao_aberta
ON reparacoes (bicicleta_id)
WHERE estado NOT IN ('Entregue', 'Cancelada');

CREATE TABLE IF NOT EXISTS tarefas (
    id INTEGER PRIMARY KEY,
    reparacao_id INTEGER NOT NULL REFERENCES reparacoes(id) ON DELETE RESTRICT,
    descricao TEXT NOT NULL,
    quantidade INTEGER NOT NULL CHECK (quantidade BETWEEN 1 AND 99),
    preco_unitario_centimos INTEGER NOT NULL CHECK (preco_unitario_centimos BETWEEN 0 AND 1000000),
    concluida INTEGER NOT NULL DEFAULT 0 CHECK (concluida IN (0, 1)),
    data_conclusao TEXT,
    CHECK ((concluida = 0 AND data_conclusao IS NULL) OR (concluida = 1 AND data_conclusao IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS bicicletas_cliente ON bicicletas(cliente_id);
CREATE INDEX IF NOT EXISTS reparacoes_bicicleta ON reparacoes(bicicleta_id, data_entrada);
CREATE INDEX IF NOT EXISTS tarefas_reparacao ON tarefas(reparacao_id);
