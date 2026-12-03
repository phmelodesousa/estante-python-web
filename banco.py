import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

CAMINHO_PADRAO = Path(__file__).parent / "estante.db"


def conectar(caminho=None):
    """Única função de conexão do projeto. Quem chama é responsável por fechar."""
    con = sqlite3.connect(caminho or CAMINHO_PADRAO)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def listar_livros(busca=""):
    """Livros em ordem alfabética. Com busca, filtra por título ou autor (LIKE)."""
    busca = (busca or "").strip()
    sql = "SELECT id, titulo, autor, ano, exemplares, disponiveis FROM livros"
    parametros = ()
    if busca:
        # %, _ e \ digitados pela pessoa valem como texto comum, não como curinga
        texto = busca.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        padrao = f"%{texto}%"
        sql += " WHERE titulo LIKE ? ESCAPE '\\' OR autor LIKE ? ESCAPE '\\'"
        parametros = (padrao, padrao)
    sql += " ORDER BY titulo"
    with closing(conectar()) as con:
        return con.execute(sql, parametros).fetchall()


def obter_livro(livro_id):
    """Um livro pelo id, ou None se não existir."""
    with closing(conectar()) as con:
        return con.execute(
            "SELECT id, titulo, autor, ano, exemplares, disponiveis FROM livros WHERE id = ?",
            (livro_id,),
        ).fetchone()


def criar_livro(titulo, autor, ano, exemplares):
    """Cadastra um livro novo: todos os exemplares nascem disponíveis."""
    with closing(conectar()) as con:
        with con:
            cursor = con.execute(
                """INSERT INTO livros (titulo, autor, ano, exemplares, disponiveis)
                   VALUES (?, ?, ?, ?, ?)""",
                (titulo, autor, ano, exemplares, exemplares),
            )
            return cursor.lastrowid


def atualizar_livro(livro_id, titulo, autor, ano, exemplares):
    """Edita o livro. Se exemplares mudar, disponiveis muda a mesma diferença.

    A conta é feita pelo próprio banco (disponiveis + novo - antigo), na mesma
    instrução, para não depender de um valor lido antes.
    """
    with closing(conectar()) as con:
        with con:
            con.execute(
                """UPDATE livros
                   SET titulo = ?, autor = ?, ano = ?,
                       disponiveis = disponiveis + (? - exemplares),
                       exemplares = ?
                   WHERE id = ?""",
                (titulo, autor, ano, exemplares, exemplares, livro_id),
            )


def contar_emprestimos_do_livro(livro_id):
    """Quantos empréstimos (ativos ou devolvidos) apontam para o livro."""
    with closing(conectar()) as con:
        return con.execute(
            "SELECT COUNT(*) FROM emprestimos WHERE livro_id = ?", (livro_id,)
        ).fetchone()[0]


def excluir_livro(livro_id):
    """Exclui o livro só se nenhum empréstimo apontar para ele.

    A trava está no próprio DELETE (NOT EXISTS), então vale mesmo que alguém
    chame esta função sem passar pela tela. Devolve True se excluiu.
    """
    with closing(conectar()) as con:
        with con:
            cursor = con.execute(
                """DELETE FROM livros
                   WHERE id = ?
                     AND NOT EXISTS (SELECT 1 FROM emprestimos WHERE livro_id = ?)""",
                (livro_id, livro_id),
            )
            return cursor.rowcount == 1


# ---------------------------------------------------------------- leitores


class EmailJaCadastrado(Exception):
    """Outro leitor já usa este e-mail (a coluna email é UNIQUE)."""


def listar_leitores(busca=""):
    """Leitores em ordem alfabética. Com busca, filtra pelo nome (LIKE)."""
    busca = (busca or "").strip()
    sql = "SELECT id, nome, email, telefone FROM leitores"
    parametros = ()
    if busca:
        # %, _ e \ digitados pela pessoa valem como texto comum, não como curinga
        texto = busca.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        sql += " WHERE nome LIKE ? ESCAPE '\\'"
        parametros = (f"%{texto}%",)
    sql += " ORDER BY nome"
    with closing(conectar()) as con:
        return con.execute(sql, parametros).fetchall()


def obter_leitor(leitor_id):
    """Um leitor pelo id, ou None se não existir."""
    with closing(conectar()) as con:
        return con.execute(
            "SELECT id, nome, email, telefone FROM leitores WHERE id = ?", (leitor_id,)
        ).fetchone()


def criar_leitor(nome, email, telefone):
    """Cadastra o leitor. Levanta EmailJaCadastrado se o e-mail já existir."""
    try:
        with closing(conectar()) as con:
            with con:
                cursor = con.execute(
                    "INSERT INTO leitores (nome, email, telefone) VALUES (?, ?, ?)",
                    (nome, email, telefone),
                )
                return cursor.lastrowid
    except sqlite3.IntegrityError:
        raise EmailJaCadastrado(email) from None


def atualizar_leitor(leitor_id, nome, email, telefone):
    """Edita o leitor. Levanta EmailJaCadastrado se o e-mail for de outro leitor."""
    try:
        with closing(conectar()) as con:
            with con:
                con.execute(
                    "UPDATE leitores SET nome = ?, email = ?, telefone = ? WHERE id = ?",
                    (nome, email, telefone, leitor_id),
                )
    except sqlite3.IntegrityError:
        raise EmailJaCadastrado(email) from None


def contar_emprestimos_do_leitor(leitor_id):
    """Quantos empréstimos (ativos ou devolvidos) apontam para o leitor."""
    with closing(conectar()) as con:
        return con.execute(
            "SELECT COUNT(*) FROM emprestimos WHERE leitor_id = ?", (leitor_id,)
        ).fetchone()[0]


def excluir_leitor(leitor_id):
    """Exclui o leitor só se nenhum empréstimo apontar para ele. Devolve True se excluiu."""
    with closing(conectar()) as con:
        with con:
            cursor = con.execute(
                """DELETE FROM leitores
                   WHERE id = ?
                     AND NOT EXISTS (SELECT 1 FROM emprestimos WHERE leitor_id = ?)""",
                (leitor_id, leitor_id),
            )
            return cursor.rowcount == 1


# ------------------------------------------------------------- empréstimos

# Filtro da tela -> status que ele mostra (None = todos).
# "ativos" são os que ainda não foram devolvidos: no prazo + atrasados.
FILTROS_EMPRESTIMOS = {
    "todos": None,
    "ativos": ("no_prazo", "atrasado"),
    "atrasados": ("atrasado",),
    "devolvidos": ("devolvido",),
}


# O status é calculado aqui, num único lugar (lista e painel usam este SELECT):
#   devolvido -> tem data_devolucao
#   atrasado  -> sem devolução e data_prevista anterior a hoje
#   no_prazo  -> o resto
# Tem um único placeholder ?: a data de hoje (AAAA-MM-DD), que vem do Python.
EMPRESTIMOS_COM_STATUS = """
    SELECT e.id,
           l.titulo AS livro,
           r.nome   AS leitor,
           e.data_emprestimo,
           e.data_prevista,
           e.data_devolucao,
           CASE
               WHEN e.data_devolucao IS NOT NULL THEN 'devolvido'
               WHEN e.data_prevista < ?          THEN 'atrasado'
               ELSE 'no_prazo'
           END AS status
    FROM emprestimos e
    JOIN livros   l ON l.id = e.livro_id
    JOIN leitores r ON r.id = e.leitor_id"""


def _hoje_iso(hoje):
    if hoje is None:
        hoje = date.today()
    return hoje.isoformat() if isinstance(hoje, date) else hoje


def listar_emprestimos(filtro="todos", hoje=None, limite=None):
    """Empréstimos com livro e leitor, do mais recente para o mais antigo.

    'limite' (opcional) corta a lista nos primeiros N.
    """
    sql = "SELECT * FROM (" + EMPRESTIMOS_COM_STATUS + ")"
    parametros = [_hoje_iso(hoje)]
    status = FILTROS_EMPRESTIMOS.get(filtro)
    if status:
        sql += " WHERE status IN (" + ", ".join("?" for _ in status) + ")"
        parametros.extend(status)
    sql += " ORDER BY data_emprestimo DESC, id DESC"
    if limite is not None:
        sql += " LIMIT ?"
        parametros.append(limite)
    with closing(conectar()) as con:
        return con.execute(sql, parametros).fetchall()


# ----------------------------------------------------- emprestar (registrar)


class EmprestimoRecusado(Exception):
    """Base dos motivos pelos quais um empréstimo não pode ser registrado."""


class LivroSemExemplar(EmprestimoRecusado):
    """O livro não existe ou não tem exemplar disponível."""


class LeitorNoLimite(EmprestimoRecusado):
    """O leitor já atingiu o máximo de empréstimos ativos."""


def listar_livros_disponiveis():
    """Só os livros com pelo menos um exemplar disponível, em ordem alfabética."""
    with closing(conectar()) as con:
        return con.execute(
            """SELECT id, titulo, autor, exemplares, disponiveis
               FROM livros WHERE disponiveis > 0 ORDER BY titulo"""
        ).fetchall()


def registrar_emprestimo(livro_id, leitor_id, data_emprestimo, data_prevista, max_ativos):
    """Registra o empréstimo: confere as regras, baixa um exemplar e grava o registro.

    Tudo na mesma conexão e com um único commit: se qualquer passo falhar, nada
    é gravado. BEGIN IMMEDIATE trava a escrita desde o início, para que a conferência
    e a gravação não possam ser separadas por outro pedido. Devolve o id novo.
    """
    with closing(conectar()) as con:
        con.execute("BEGIN IMMEDIATE")
        with con:  # commit ao sair; rollback se algo levantar
            ativos = con.execute(
                """SELECT COUNT(*) FROM emprestimos
                   WHERE leitor_id = ? AND data_devolucao IS NULL""",
                (leitor_id,),
            ).fetchone()[0]
            if ativos >= max_ativos:
                raise LeitorNoLimite(leitor_id)

            baixou = con.execute(
                "UPDATE livros SET disponiveis = disponiveis - 1 WHERE id = ? AND disponiveis > 0",
                (livro_id,),
            )
            if baixou.rowcount == 0:
                raise LivroSemExemplar(livro_id)

            cursor = con.execute(
                """INSERT INTO emprestimos (livro_id, leitor_id, data_emprestimo, data_prevista)
                   VALUES (?, ?, ?, ?)""",
                (livro_id, leitor_id, data_emprestimo.isoformat(), data_prevista.isoformat()),
            )
            return cursor.lastrowid


# ---------------------------------------------------------------- devolver


class EmprestimoNaoEncontrado(Exception):
    """Não existe empréstimo com este id."""


class EmprestimoJaDevolvido(Exception):
    """O empréstimo já tem data de devolução."""


def registrar_devolucao(emprestimo_id, hoje):
    """Grava a data de devolução e devolve o exemplar ao livro, num único commit.

    Só devolve empréstimo que ainda não foi devolvido (data_devolucao IS NULL):
    uma segunda tentativa levanta EmprestimoJaDevolvido e não soma nada.
    Devolve uma linha com o título do livro e o nome do leitor, para a mensagem.
    """
    with closing(conectar()) as con:
        con.execute("BEGIN IMMEDIATE")
        with con:  # commit ao sair; rollback se algo levantar
            emprestimo = con.execute(
                """SELECT e.id, e.livro_id, e.data_devolucao,
                          l.titulo AS livro, r.nome AS leitor
                   FROM emprestimos e
                   JOIN livros   l ON l.id = e.livro_id
                   JOIN leitores r ON r.id = e.leitor_id
                   WHERE e.id = ?""",
                (emprestimo_id,),
            ).fetchone()
            if emprestimo is None:
                raise EmprestimoNaoEncontrado(emprestimo_id)
            if emprestimo["data_devolucao"] is not None:
                raise EmprestimoJaDevolvido(emprestimo_id)

            con.execute(
                "UPDATE emprestimos SET data_devolucao = ? WHERE id = ? AND data_devolucao IS NULL",
                (hoje.isoformat(), emprestimo_id),
            )
            con.execute(
                "UPDATE livros SET disponiveis = disponiveis + 1 WHERE id = ?",
                (emprestimo["livro_id"],),
            )
            return emprestimo


# ------------------------------------------------------------------ painel


def resumo_painel(hoje=None):
    """Os quatro números do painel.

    livros      -> COUNT de títulos no acervo
    disponiveis -> SUM dos exemplares disponíveis
    ativos      -> empréstimos ainda não devolvidos (no prazo + atrasados)
    atrasados   -> subconjunto dos ativos com a data prevista vencida
    Ativos e atrasados saem do mesmo SELECT de status usado na lista de empréstimos.
    """
    with closing(conectar()) as con:
        acervo = con.execute(
            "SELECT COUNT(*) AS livros, COALESCE(SUM(disponiveis), 0) AS disponiveis FROM livros"
        ).fetchone()
        emprestimos = con.execute(
            """SELECT COALESCE(SUM(status != 'devolvido'), 0) AS ativos,
                      COALESCE(SUM(status = 'atrasado'), 0)   AS atrasados
               FROM (""" + EMPRESTIMOS_COM_STATUS + ")",
            (_hoje_iso(hoje),),
        ).fetchone()
    return {
        "livros": acervo["livros"],
        "disponiveis": acervo["disponiveis"],
        "ativos": emprestimos["ativos"],
        "atrasados": emprestimos["atrasados"],
    }


def listar_atrasados(hoje=None):
    """Empréstimos atrasados, o mais atrasado primeiro, com 'dias_atraso'."""
    if hoje is None:
        hoje = date.today()
    atrasados = []
    for e in listar_emprestimos("atrasados", hoje):
        dias = (hoje - date.fromisoformat(e["data_prevista"])).days
        atrasados.append({**dict(e), "dias_atraso": dias})
    return sorted(atrasados, key=lambda e: (-e["dias_atraso"], e["id"]))


# ------------------------------------------------------------------- login


def buscar_usuario(nome):
    """O usuário pelo nome (com senha_hash), ou None se não existir."""
    with closing(conectar()) as con:
        return con.execute(
            "SELECT id, nome, senha_hash FROM usuarios WHERE nome = ?", (nome,)
        ).fetchone()
