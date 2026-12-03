import os
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from unittest import mock

import banco
import criar_banco
from tests.ajuda import cliente_logado
from app import app, formatar_data


class ListaEmprestimosTest(unittest.TestCase):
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

    def sql(self, comando, parametros=()):
        with closing(sqlite3.connect(self.caminho)) as con:
            with con:
                con.execute(comando, parametros)

    def devolver(self, titulo):
        self.sql(
            "UPDATE emprestimos SET data_devolucao = '2026-01-01' "
            "WHERE livro_id = (SELECT id FROM livros WHERE titulo = ?)",
            (titulo,),
        )

    def linhas(self, html):
        return html.count("<tr>") - 1  # menos o cabeçalho

    # ---------- semente ----------

    def test_os_3_emprestimos_da_semente_aparecem_um_atrasado(self):
        html = self.pegar("/emprestimos")
        self.assertEqual(self.linhas(html), 3)
        for texto in ("Dom Casmurro", "Ana Souza", "Vidas Secas", "O Cortiço", "Carla Mendes"):
            self.assertIn(texto, html)
        self.assertEqual(html.count("badge-vermelho"), 1)
        self.assertEqual(html.count("badge-azul"), 2)
        self.assertRegex(html, r"badge-vermelho\">Atrasado<")
        self.assertRegex(html, r"badge-azul\">No prazo<")

    # ---------- filtros ----------

    def test_filtro_ativos_mostra_so_os_nao_devolvidos(self):
        self.devolver("Vidas Secas")
        html = self.pegar("/emprestimos?status=ativos")
        self.assertEqual(self.linhas(html), 2)
        self.assertNotIn("Vidas Secas", html)
        self.assertNotIn("Devolvido<", html)

    def test_filtro_atrasados_mostra_so_o_atrasado(self):
        html = self.pegar("/emprestimos?status=atrasados")
        self.assertEqual(self.linhas(html), 1)
        self.assertIn("O Cortiço", html)
        self.assertNotIn("Dom Casmurro", html)

    def test_filtro_devolvidos_mostra_so_devolvidos_em_cinza(self):
        self.devolver("Vidas Secas")
        html = self.pegar("/emprestimos?status=devolvidos")
        self.assertEqual(self.linhas(html), 1)
        self.assertIn("Vidas Secas", html)
        self.assertRegex(html, r"badge-cinza\">Devolvido<")

    def test_filtro_sem_resultado_mostra_estado_vazio(self):
        html = self.pegar("/emprestimos?status=devolvidos")  # semente não tem devolvidos
        self.assertIn("Nenhum empréstimo devolvido", html)
        self.assertNotIn("<table", html)

    def test_status_desconhecido_cai_em_todos(self):
        html = self.pegar("/emprestimos?status=banana")
        self.assertEqual(self.linhas(html), 3)
        self.assertRegex(html, r'botao-principal"\s*aria-current="page"\s*href="/emprestimos">Todos')

    def test_filtro_atual_fica_destacado(self):
        html = self.pegar("/emprestimos?status=atrasados")
        self.assertRegex(
            html, r'botao-principal"\s*aria-current="page"\s*href="/emprestimos\?status=atrasados">Atrasados'
        )
        self.assertEqual(html.count('aria-current="page"'), 1)

    def test_devolvido_nunca_e_atrasado_mesmo_com_prazo_vencido(self):
        self.devolver("O Cortiço")  # era o atrasado
        html = self.pegar("/emprestimos?status=atrasados")
        self.assertIn("Nenhum empréstimo atrasado", html)

    def test_vence_hoje_ainda_e_no_prazo_e_ontem_ja_e_atrasado(self):
        hoje = date.today()
        self.sql("UPDATE emprestimos SET data_prevista = ?", (hoje.isoformat(),))
        self.assertEqual({e["status"] for e in banco.listar_emprestimos("todos", hoje)}, {"no_prazo"})
        amanha = hoje + timedelta(days=1)
        self.assertEqual({e["status"] for e in banco.listar_emprestimos("todos", amanha)}, {"atrasado"})

    # ---------- datas ----------

    def test_nenhuma_data_aparece_como_aaaa_mm_dd(self):
        for url in ("/emprestimos", "/emprestimos?status=ativos", "/emprestimos?status=atrasados"):
            self.assertIsNone(re.search(r"\d{4}-\d{2}-\d{2}", self.pegar(url)), url)

    def test_datas_aparecem_como_dd_mm_aaaa(self):
        prevista = (date.today() - timedelta(days=5)).strftime("%d/%m/%Y")
        self.assertIn(prevista, self.pegar("/emprestimos?status=atrasados"))

    def test_filtro_de_data_formata_em_um_so_lugar(self):
        self.assertEqual(formatar_data("2026-03-07"), "07/03/2026")
        self.assertEqual(formatar_data(None), "—")

    def test_menu_emprestimos_fica_ativo(self):
        self.assertRegex(self.pegar("/emprestimos"), r'menu-item ativo"\s*href="/emprestimos"')


if __name__ == "__main__":
    unittest.main()
