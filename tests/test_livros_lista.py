import os
import tempfile
import unittest
from unittest import mock

import banco
import criar_banco
from tests.ajuda import cliente_logado
from app import app


class ListaLivrosTest(unittest.TestCase):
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

    def pegar(self, url):
        resposta = self.client.get(url)
        self.assertEqual(resposta.status_code, 200)
        return resposta.get_data(as_text=True)

    def test_lista_os_8_livros_da_semente(self):
        html = self.pegar("/livros")
        self.assertEqual(html.count("<tr>"), 9)  # 1 cabeçalho + 8 livros
        self.assertEqual(len(banco.listar_livros()), 8)

    def test_badges_de_disponibilidade(self):
        html = self.pegar("/livros")
        self.assertRegex(html, r"badge-verde\">\s*1 de 2")      # Dom Casmurro
        self.assertRegex(html, r"badge-vermelho\">\s*0 de 1")   # Vidas Secas

    def test_busca_por_autor_traz_so_machado(self):
        html = self.pegar("/livros?q=machado")
        self.assertIn("Dom Casmurro", html)
        self.assertIn("Memórias Póstumas", html)
        self.assertNotIn("Vidas Secas", html)
        self.assertEqual(html.count("<tr>"), 3)

    def test_busca_por_titulo_e_mantem_o_termo_no_campo(self):
        html = self.pegar("/livros?q=cortiço")
        self.assertIn('value="cortiço"', html)
        self.assertIn("O Cortiço", html)
        self.assertNotIn("Iracema", html)

    def test_sem_resultado_mostra_estado_vazio(self):
        html = self.pegar("/livros?q=xyzxyz")
        self.assertIn("Nenhum livro encontrado", html)
        self.assertNotIn("<table", html)

    def test_injecao_de_sql_nao_lista_tudo_nem_quebra(self):
        html = self.pegar("/livros?q=' OR 1=1 --")
        self.assertIn("Nenhum livro encontrado", html)
        self.assertEqual(banco.listar_livros("' OR 1=1 --"), [])
        self.assertEqual(len(banco.listar_livros()), 8)  # tabela intacta

    def test_curingas_digitados_valem_como_texto(self):
        self.assertEqual(banco.listar_livros("%"), [])
        self.assertEqual(banco.listar_livros("_"), [])

    def test_termo_digitado_e_escapado_no_html(self):
        html = self.pegar("/livros?q=<b>oi</b>")
        self.assertNotIn("<b>oi</b>", html)
        self.assertIn("&lt;b&gt;", html)

    def test_menu_acervo_fica_ativo(self):
        html = self.pegar("/livros")
        self.assertRegex(html, r'menu-item ativo"\s*href="/livros"')


if __name__ == "__main__":
    unittest.main()
