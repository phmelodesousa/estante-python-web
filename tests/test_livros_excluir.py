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


class ExcluirLivroTest(unittest.TestCase):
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

    def cadastrar_novo(self):
        self.client.post(
            "/livros/novo",
            data={"titulo": "Livro Novo", "autor": "Autora Nova", "ano": "2020", "exemplares": "1"},
        )
        return self.livro("Livro Novo")

    # ---------- livro sem histórico ----------

    def test_pagina_de_confirmacao_tem_botao_e_nao_apaga(self):
        novo = self.cadastrar_novo()
        resposta = self.client.get(f"/livros/{novo['id']}/excluir")
        self.assertEqual(resposta.status_code, 200)
        html = resposta.get_data(as_text=True)
        self.assertIn("Tem certeza", html)
        self.assertIn('method="post"', html)
        self.assertIsNotNone(self.livro("Livro Novo"))  # GET não apaga

    def test_livro_recem_cadastrado_some_depois_de_confirmar(self):
        novo = self.cadastrar_novo()
        resposta = self.client.post(f"/livros/{novo['id']}/excluir")
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(resposta.headers["Location"].endswith("/livros"))
        self.assertIsNone(self.livro("Livro Novo"))
        html = self.client.get("/livros").get_data(as_text=True)
        self.assertNotIn("<td>Livro Novo</td>", html)  # sumiu da tabela
        self.assertIn("flash-erro", html)  # exclusão avisa na cor de erro
        self.assertIn("excluído", html)

    def test_livro_da_semente_sem_emprestimo_tambem_pode_sair(self):
        iracema = self.livro("Iracema")
        self.client.post(f"/livros/{iracema['id']}/excluir")
        self.assertIsNone(self.livro("Iracema"))

    # ---------- livro com histórico ----------

    def test_livro_com_emprestimo_ativo_mostra_a_trava_sem_botao(self):
        dom = self.livro("Dom Casmurro")
        resposta = self.client.get(f"/livros/{dom['id']}/excluir")
        self.assertEqual(resposta.status_code, 200)
        html = resposta.get_data(as_text=True)
        self.assertIn("não pode ser excluído", html)
        self.assertIn("1 empréstimo ", html)
        self.assertEqual(html.count("<form"), 1)  # só o Sair do menu: sem formulário de exclusão
        self.assertNotIn("botao-perigo", html)

    def test_trava_vale_tambem_para_emprestimo_ja_devolvido(self):
        with closing(sqlite3.connect(self.caminho)) as con:
            with con:
                con.execute("UPDATE emprestimos SET data_devolucao = '2026-01-01'")
        dom = self.livro("Dom Casmurro")
        html = self.client.get(f"/livros/{dom['id']}/excluir").get_data(as_text=True)
        self.assertIn("não pode ser excluído", html)
        self.assertEqual(html.count("<form"), 1)  # só o Sair do menu: sem formulário de exclusão
        resposta = self.client.post(f"/livros/{dom['id']}/excluir")
        self.assertEqual(resposta.status_code, 409)
        self.assertIsNotNone(self.livro("Dom Casmurro"))

    def test_trava_existe_na_rota_post(self):
        dom = self.livro("Dom Casmurro")
        resposta = self.client.post(f"/livros/{dom['id']}/excluir")  # sem passar pela tela
        self.assertEqual(resposta.status_code, 409)
        html = resposta.get_data(as_text=True)
        self.assertIn("flash-erro", html)
        self.assertIn("não pode ser excluído", html)
        self.assertIsNotNone(self.livro("Dom Casmurro"))
        self.assertEqual(len(banco.listar_livros()), 8)

    def test_trava_existe_na_funcao_do_banco(self):
        dom = self.livro("Dom Casmurro")
        self.assertFalse(banco.excluir_livro(dom["id"]))
        self.assertIsNotNone(self.livro("Dom Casmurro"))

    # ---------- outros ----------

    def test_livro_inexistente_da_404(self):
        self.assertEqual(self.client.get("/livros/999/excluir").status_code, 404)
        self.assertEqual(self.client.post("/livros/999/excluir").status_code, 404)

    def test_lista_tem_botao_excluir_que_leva_a_confirmacao(self):
        html = self.client.get("/livros").get_data(as_text=True)
        iracema = self.livro("Iracema")
        self.assertIn(f'href="/livros/{iracema["id"]}/excluir"', html)


if __name__ == "__main__":
    unittest.main()
