import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest import mock

import banco
import criar_banco
from tests.ajuda import cliente_logado
from app import app


class FormularioLivroTest(unittest.TestCase):
    """Aponta o banco para um arquivo temporário: nunca toca no estante.db."""

    def setUp(self):
        self.fd, self.caminho = tempfile.mkstemp(suffix=".db")
        criar_banco.criar(self.caminho)
        patcher = mock.patch.object(banco, "CAMINHO_PADRAO", self.caminho)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = cliente_logado()

    def tearDown(self):
        os.close(self.fd)
        os.remove(self.caminho)

    def livro(self, titulo):
        with closing(sqlite3.connect(self.caminho)) as con:
            con.row_factory = sqlite3.Row
            return con.execute("SELECT * FROM livros WHERE titulo = ?", (titulo,)).fetchone()

    def total_livros(self):
        return len(banco.listar_livros())

    def dados(self, **extra):
        base = {"titulo": "Quincas Borba", "autor": "Machado de Assis",
                "ano": "1891", "exemplares": "3"}
        base.update(extra)
        return base

    # ---------- cadastro ----------

    def test_abrir_formulario_de_cadastro(self):
        resposta = self.client.get("/livros/novo")
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Novo livro", resposta.get_data(as_text=True))

    def test_cadastro_aparece_na_lista_com_flash(self):
        resposta = self.client.post("/livros/novo", data=self.dados())
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(resposta.headers["Location"].endswith("/livros"))
        html = self.client.get("/livros").get_data(as_text=True)
        self.assertIn("Quincas Borba", html)
        self.assertIn("flash-sucesso", html)
        self.assertIn("cadastrado", html)

    def test_disponiveis_nasce_igual_a_exemplares(self):
        self.client.post("/livros/novo", data=self.dados())
        livro = self.livro("Quincas Borba")
        self.assertEqual((livro["exemplares"], livro["disponiveis"]), (3, 3))

    def test_ano_e_opcional(self):
        self.client.post("/livros/novo", data=self.dados(ano=""))
        self.assertIsNone(self.livro("Quincas Borba")["ano"])

    def test_titulo_vazio_nao_salva_e_mantem_o_digitado(self):
        resposta = self.client.post(
            "/livros/novo", data=self.dados(titulo="   ", autor='Fulano "de Tal"')
        )
        self.assertEqual(resposta.status_code, 200)
        html = resposta.get_data(as_text=True)
        self.assertIn("Informe o título.", html)
        self.assertIn("flash-erro", html)
        self.assertIn('value="Fulano &#34;de Tal&#34;"', html)  # autor preservado
        self.assertIn('value="1891"', html)
        self.assertEqual(self.total_livros(), 8)

    def test_autor_vazio_nao_salva(self):
        resposta = self.client.post("/livros/novo", data=self.dados(autor=""))
        self.assertIn("Informe o autor.", resposta.get_data(as_text=True))
        self.assertEqual(self.total_livros(), 8)

    def test_exemplares_invalidos_nao_salvam(self):
        for ruim in ("0", "-2", "abc", ""):
            resposta = self.client.post("/livros/novo", data=self.dados(exemplares=ruim))
            self.assertEqual(resposta.status_code, 200, ruim)
            self.assertIn("mensagem-erro", resposta.get_data(as_text=True), ruim)
        self.assertEqual(self.total_livros(), 8)

    def test_ano_invalido_nao_salva(self):
        for ruim in ("abc", "0", "9999"):
            resposta = self.client.post("/livros/novo", data=self.dados(ano=ruim))
            self.assertEqual(resposta.status_code, 200, ruim)
        self.assertEqual(self.total_livros(), 8)

    # ---------- edição ----------

    def test_editar_abre_preenchido(self):
        livro = self.livro("Dom Casmurro")
        html = self.client.get(f"/livros/{livro['id']}/editar").get_data(as_text=True)
        self.assertIn('value="Dom Casmurro"', html)
        self.assertIn('value="Machado de Assis"', html)
        self.assertIn('value="1899"', html)
        self.assertIn('value="2"', html)
        self.assertIn("Emprestados agora: 1", html)

    def test_editar_salva_e_redireciona_com_flash(self):
        livro = self.livro("Dom Casmurro")
        resposta = self.client.post(
            f"/livros/{livro['id']}/editar",
            data=self.dados(titulo="Dom Casmurro (ed. revista)", exemplares="2"),
        )
        self.assertEqual(resposta.status_code, 302)
        html = self.client.get("/livros").get_data(as_text=True)
        self.assertIn("Dom Casmurro (ed. revista)", html)
        self.assertIn("atualizado", html)

    def test_aumentar_exemplares_aumenta_disponiveis_na_mesma_diferenca(self):
        livro = self.livro("Dom Casmurro")  # 2 exemplares, 1 disponível
        self.client.post(f"/livros/{livro['id']}/editar", data=self.dados(exemplares="5"))
        novo = self.livro("Quincas Borba")
        self.assertEqual((novo["exemplares"], novo["disponiveis"]), (5, 4))

    def test_reduzir_exemplares_ate_o_emprestado_e_permitido(self):
        livro = self.livro("Dom Casmurro")  # 1 emprestado
        self.client.post(f"/livros/{livro['id']}/editar", data=self.dados(exemplares="1"))
        novo = self.livro("Quincas Borba")
        self.assertEqual((novo["exemplares"], novo["disponiveis"]), (1, 0))

    def test_reduzir_abaixo_dos_emprestados_e_barrado(self):
        with closing(sqlite3.connect(self.caminho)) as con:
            with con:  # prepara: 5 exemplares, 2 disponíveis => 3 emprestados
                con.execute(
                    "UPDATE livros SET exemplares = 5, disponiveis = 2 WHERE titulo = 'Iracema'"
                )
        livro = self.livro("Iracema")
        resposta = self.client.post(
            f"/livros/{livro['id']}/editar",
            data=self.dados(titulo="Iracema", exemplares="2"),
        )
        self.assertEqual(resposta.status_code, 200)
        html = resposta.get_data(as_text=True)
        self.assertIn("Há 3 exemplar(es) emprestado(s) agora", html)
        self.assertIn('value="2"', html)  # o digitado fica
        banco_depois = self.livro("Iracema")
        self.assertEqual((banco_depois["exemplares"], banco_depois["disponiveis"]), (5, 2))

    def test_erro_na_edicao_nao_altera_nada(self):
        livro = self.livro("Dom Casmurro")
        resposta = self.client.post(
            f"/livros/{livro['id']}/editar", data=self.dados(titulo="")
        )
        self.assertIn("Informe o título.", resposta.get_data(as_text=True))
        self.assertIsNotNone(self.livro("Dom Casmurro"))

    def test_livro_inexistente_da_404(self):
        self.assertEqual(self.client.get("/livros/999/editar").status_code, 404)
        self.assertEqual(
            self.client.post("/livros/999/editar", data=self.dados()).status_code, 404
        )

    def test_menu_acervo_fica_ativo_nos_formularios(self):
        html = self.client.get("/livros/novo").get_data(as_text=True)
        self.assertRegex(html, r'menu-item ativo"\s*href="/livros"')


if __name__ == "__main__":
    unittest.main()
