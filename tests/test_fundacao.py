import os
import re
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from werkzeug.security import check_password_hash

import criar_banco
from tests.ajuda import cliente_logado
from app import app
from banco import conectar

RAIZ = Path(__file__).resolve().parent.parent


class BancoTest(unittest.TestCase):
    """Usa sempre um banco temporário: nunca toca no estante.db."""

    def setUp(self):
        self.fd, self.caminho = tempfile.mkstemp(suffix=".db")
        criar_banco.criar(self.caminho)

    def tearDown(self):
        os.close(self.fd)
        os.remove(self.caminho)

    def contar(self, tabela):
        with closing(conectar(self.caminho)) as con:
            return con.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]

    def test_semente_tem_o_esperado(self):
        self.assertEqual(self.contar("livros"), 8)
        self.assertEqual(self.contar("leitores"), 3)
        self.assertEqual(self.contar("usuarios"), 1)
        self.assertEqual(self.contar("emprestimos"), 3)
        with closing(conectar(self.caminho)) as con:
            machado = con.execute(
                "SELECT COUNT(*) FROM livros WHERE autor = 'Machado de Assis'"
            ).fetchone()[0]
            admin = con.execute(
                "SELECT senha_hash FROM usuarios WHERE nome = 'admin'"
            ).fetchone()
        self.assertGreaterEqual(machado, 2)
        self.assertTrue(check_password_hash(admin["senha_hash"], "trocar123"))

    def test_rodar_de_novo_nao_duplica(self):
        criar_banco.criar(self.caminho)
        criar_banco.criar(self.caminho)
        self.assertEqual(self.contar("livros"), 8)
        self.assertEqual(self.contar("leitores"), 3)
        self.assertEqual(self.contar("usuarios"), 1)
        self.assertEqual(self.contar("emprestimos"), 3)
        self.test_disponiveis_coerentes()

    def test_disponiveis_coerentes(self):
        with closing(conectar(self.caminho)) as con:
            linhas = con.execute(
                """SELECT l.exemplares, l.disponiveis,
                          (SELECT COUNT(*) FROM emprestimos e
                           WHERE e.livro_id = l.id AND e.data_devolucao IS NULL) AS ativos
                   FROM livros l"""
            ).fetchall()
        for linha in linhas:
            self.assertEqual(linha["disponiveis"], linha["exemplares"] - linha["ativos"])

    def test_um_emprestimo_atrasado_com_cinco_dias(self):
        cinco_dias_atras = (date.today() - timedelta(days=5)).isoformat()
        with closing(conectar(self.caminho)) as con:
            atrasados = con.execute(
                "SELECT data_prevista FROM emprestimos "
                "WHERE data_devolucao IS NULL AND data_prevista < ?",
                (date.today().isoformat(),),
            ).fetchall()
        self.assertEqual([a["data_prevista"] for a in atrasados], [cinco_dias_atras])

    def test_chave_estrangeira_e_respeitada(self):
        import sqlite3

        with closing(conectar(self.caminho)) as con:
            with self.assertRaises(sqlite3.IntegrityError):
                con.execute(
                    "INSERT INTO emprestimos (livro_id, leitor_id, data_emprestimo, data_prevista) "
                    "VALUES (999, 999, '2026-01-01', '2026-01-15')"
                )


class PaginasTest(unittest.TestCase):
    def setUp(self):
        self.client = cliente_logado()

    def test_painel_tem_menu_lateral(self):
        resposta = self.client.get("/")
        self.assertEqual(resposta.status_code, 200)
        html = resposta.get_data(as_text=True)
        for item in ("Painel", "Acervo", "Leitores", "Empréstimos"):
            self.assertIn(item, html)
        self.assertIn('class="lateral"', html)

    def test_rota_inexistente_mostra_404_amigavel(self):
        resposta = self.client.get("/rota-inexistente")
        self.assertEqual(resposta.status_code, 404)
        self.assertIn("Página não encontrada", resposta.get_data(as_text=True))

    def test_secret_key_definida_e_flash_funciona(self):
        self.assertTrue(app.secret_key)
        with self.client.session_transaction() as sessao:
            sessao["_flashes"] = [("sucesso", "Tudo certo")]
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("flash-sucesso", html)
        self.assertIn("Tudo certo", html)


class RegrasVisuaisTest(unittest.TestCase):
    def test_nenhuma_cor_fora_do_root_e_sem_style_inline(self):
        css = (RAIZ / "static" / "style.css").read_text(encoding="utf-8")
        # remove os blocos :root (inclusive o do modo escuro) e comentários
        sem_comentarios = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        sem_root = re.sub(r":root\s*\{[^}]*\}", "", sem_comentarios)
        self.assertIsNone(re.search(r"#[0-9A-Fa-f]{3,8}\b|rgba?\(", sem_root))
        self.assertIn("prefers-color-scheme: dark", css)
        for html in (RAIZ / "templates").glob("*.html"):
            self.assertNotIn("style=", html.read_text(encoding="utf-8"), html.name)


if __name__ == "__main__":
    unittest.main()
