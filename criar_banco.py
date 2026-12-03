"""Cria as tabelas e a semente do estante.db. Pode rodar de novo sem duplicar nada."""
import os
from contextlib import closing
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from banco import conectar

TABELAS = """
CREATE TABLE IF NOT EXISTS livros (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    titulo      TEXT    NOT NULL,
    autor       TEXT    NOT NULL,
    ano         INTEGER,
    exemplares  INTEGER NOT NULL CHECK (exemplares >= 1),
    disponiveis INTEGER NOT NULL,
    CHECK (disponiveis BETWEEN 0 AND exemplares)
);

CREATE TABLE IF NOT EXISTS leitores (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    nome     TEXT NOT NULL,
    email    TEXT NOT NULL UNIQUE,
    telefone TEXT
);

CREATE TABLE IF NOT EXISTS emprestimos (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    livro_id        INTEGER NOT NULL REFERENCES livros(id),
    leitor_id       INTEGER NOT NULL REFERENCES leitores(id),
    data_emprestimo TEXT    NOT NULL,
    data_prevista   TEXT    NOT NULL,
    data_devolucao  TEXT
);

CREATE TABLE IF NOT EXISTS usuarios (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    nome       TEXT NOT NULL UNIQUE,
    senha_hash TEXT NOT NULL
);
"""

# (título, autor, ano, exemplares)
LIVROS = [
    ("Dom Casmurro", "Machado de Assis", 1899, 2),
    ("Memórias Póstumas de Brás Cubas", "Machado de Assis", 1881, 1),
    ("Grande Sertão: Veredas", "João Guimarães Rosa", 1956, 2),
    ("Vidas Secas", "Graciliano Ramos", 1938, 1),
    ("O Cortiço", "Aluísio Azevedo", 1890, 2),
    ("Capitães da Areia", "Jorge Amado", 1937, 3),
    ("A Hora da Estrela", "Clarice Lispector", 1977, 1),
    ("Iracema", "José de Alencar", 1865, 2),
]

# (nome, e-mail, telefone)
LEITORES = [
    ("Ana Souza", "ana@exemplo.com", "(11) 91111-1111"),
    ("Bruno Lima", "bruno@exemplo.com", "(21) 92222-2222"),
    ("Carla Mendes", "carla@exemplo.com", "(31) 93333-3333"),
]

# (título, e-mail do leitor, dias até a data prevista; negativo = já passou)
# O empréstimo foi feito 14 dias antes da data prevista.
EMPRESTIMOS = [
    ("Dom Casmurro", "ana@exemplo.com", 10),      # no prazo
    ("Vidas Secas", "bruno@exemplo.com", 4),      # no prazo
    ("O Cortiço", "carla@exemplo.com", -5),       # atrasado: previsto 5 dias antes de hoje
]

PRAZO_DIAS = 14


def criar(caminho=None):
    hoje = date.today()
    with closing(conectar(caminho)) as con:
        with con:  # uma transação: ou grava tudo ou nada
            con.executescript(TABELAS)

            for titulo, autor, ano, exemplares in LIVROS:
                con.execute(
                    """INSERT INTO livros (titulo, autor, ano, exemplares, disponiveis)
                       SELECT ?, ?, ?, ?, ?
                       WHERE NOT EXISTS (
                           SELECT 1 FROM livros WHERE titulo = ? AND autor = ?
                       )""",
                    (titulo, autor, ano, exemplares, exemplares, titulo, autor),
                )

            for nome, email, telefone in LEITORES:
                con.execute(
                    "INSERT OR IGNORE INTO leitores (nome, email, telefone) VALUES (?, ?, ?)",
                    (nome, email, telefone),
                )

            con.execute(
                "INSERT OR IGNORE INTO usuarios (nome, senha_hash) VALUES (?, ?)",
                # Em produção, defina ADMIN_SENHA (o valor padrão é só para rodar em casa).
                ("admin", generate_password_hash(os.environ.get("ADMIN_SENHA", "trocar123"))),
            )

            for titulo, email, dias in EMPRESTIMOS:
                livro_id = con.execute(
                    "SELECT id FROM livros WHERE titulo = ?", (titulo,)
                ).fetchone()["id"]
                leitor_id = con.execute(
                    "SELECT id FROM leitores WHERE email = ?", (email,)
                ).fetchone()["id"]

                ja_existe = con.execute(
                    """SELECT 1 FROM emprestimos
                       WHERE livro_id = ? AND leitor_id = ? AND data_devolucao IS NULL""",
                    (livro_id, leitor_id),
                ).fetchone()
                if ja_existe:
                    continue

                prevista = hoje + timedelta(days=dias)
                emprestado_em = prevista - timedelta(days=PRAZO_DIAS)
                con.execute(
                    """INSERT INTO emprestimos
                       (livro_id, leitor_id, data_emprestimo, data_prevista)
                       VALUES (?, ?, ?, ?)""",
                    (livro_id, leitor_id, emprestado_em.isoformat(), prevista.isoformat()),
                )
                con.execute(
                    "UPDATE livros SET disponiveis = disponiveis - 1 WHERE id = ?",
                    (livro_id,),
                )


if __name__ == "__main__":
    criar()
    with closing(conectar()) as con:
        for tabela in ("livros", "leitores", "emprestimos", "usuarios"):
            total = con.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]
            print(f"{tabela}: {total}")
