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
from app import app


class PainelTest(unittest.TestCase):
    """Aponta o banco para um arquivo temporário: nunca toca no estante.db."""

    def setUp(self):
        self.fd, self.caminho = tempfile.mkstemp(suffix=".db")
        criar_banco.criar(self.caminho)
        patcher = mock.patch.object(banco, "CAMINHO_PADRAO", self.caminho)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = cliente_logado()
        self.hoje = date.today()

    def tearDown(self):
        os.close(self.fd)
        os.remove(self.caminho)

    # ---------- ajudantes ----------

    def pegar(self, url):
        resposta = self.client.get(url)
        self.assertEqual(resposta.status_code, 200)
        return resposta.get_data(as_text=True)

    def sql(self, comando, parametros=()):
        with closing(sqlite3.connect(self.caminho)) as con:
            with con:
                con.execute(comando, parametros)

    def id_de(self, tabela, coluna, valor):
        with closing(sqlite3.connect(self.caminho)) as con:
            return con.execute(f"SELECT id FROM {tabela} WHERE {coluna} = ?", (valor,)).fetchone()[0]

    def numeros(self, html):
        """Os quatro números dos cards, na ordem em que aparecem."""
        return [int(n) for n in re.findall(r'class="numero">(\d+)<', html)]

    def emprestar(self, titulo, leitor):
        return self.client.post(
            "/emprestimos/novo",
            data={"livro_id": self.id_de("livros", "titulo", titulo),
                  "leitor_id": self.id_de("leitores", "nome", leitor)},
        )

    def devolver(self, titulo):
        eid = self.sql_um(
            "SELECT e.id FROM emprestimos e JOIN livros l ON l.id = e.livro_id WHERE l.titulo = ?",
            (titulo,),
        )
        return self.client.post(f"/emprestimos/{eid}/devolver")

    def sql_um(self, comando, parametros=()):
        with closing(sqlite3.connect(self.caminho)) as con:
            return con.execute(comando, parametros).fetchone()[0]

    def secao(self, html, id_):
        inicio = html.index(f'id="{id_}"')
        fim = html.find("</section>", inicio)
        return html[inicio:fim]

    # ---------- os quatro números ----------

    def test_numeros_da_semente(self):
        self.assertEqual(self.numeros(self.pegar("/")), [8, 11, 3, 1])

    def test_numeros_batem_com_as_telas_de_acervo_e_de_emprestimos(self):
        painel = self.numeros(self.pegar("/"))
        acervo = self.pegar("/livros")
        titulos = acervo.count("<tr>") - 1
        disponiveis = sum(int(d) for d in re.findall(r"badge-\w+\">\s*(\d+) de \d+", acervo))
        ativos = self.pegar("/emprestimos?status=ativos").count("<tr>") - 1
        atrasados = self.pegar("/emprestimos?status=atrasados").count("<tr>") - 1
        self.assertEqual(painel, [titulos, disponiveis, ativos, atrasados])

    def test_emprestar_e_voltar_ao_painel_muda_os_numeros(self):
        self.emprestar("Iracema", "Bruno Lima")
        self.assertEqual(self.numeros(self.pegar("/")), [8, 10, 4, 1])

    def test_devolver_e_voltar_ao_painel_muda_os_numeros(self):
        self.devolver("Vidas Secas")
        self.assertEqual(self.numeros(self.pegar("/")), [8, 12, 2, 1])
        self.devolver("O Cortiço")
        self.assertEqual(self.numeros(self.pegar("/")), [8, 13, 1, 0])

    def test_card_de_atrasados_so_fica_vermelho_quando_ha_atrasado(self):
        self.assertIn("card-numero-alerta", self.pegar("/"))
        self.devolver("O Cortiço")
        self.assertNotIn("card-numero-alerta", self.pegar("/"))

    def test_acervo_vazio_mostra_zeros_sem_quebrar(self):
        self.sql("DELETE FROM emprestimos")
        self.sql("DELETE FROM livros")
        self.assertEqual(self.numeros(self.pegar("/")), [0, 0, 0, 0])

    # ---------- atrasados ----------

    def test_secao_de_atrasados_mostra_leitor_livro_e_dias(self):
        secao = self.secao(self.pegar("/"), "atrasados")
        self.assertIn("Carla Mendes", secao)
        self.assertIn("O Cortiço", secao)
        self.assertRegex(secao, r"badge-vermelho\">\s*5 dias")
        self.assertNotIn("Dom Casmurro", secao)

    def test_um_dia_de_atraso_fica_no_singular(self):
        ontem = (self.hoje - timedelta(days=1)).isoformat()
        self.sql("UPDATE emprestimos SET data_prevista = ? WHERE leitor_id = ?",
                 (ontem, self.id_de("leitores", "nome", "Carla Mendes")))
        self.assertRegex(self.secao(self.pegar("/"), "atrasados"), r"badge-vermelho\">\s*1 dia\s*<")

    def test_o_mais_atrasado_vem_primeiro(self):
        antiga = (self.hoje - timedelta(days=10)).isoformat()
        self.sql("UPDATE emprestimos SET data_prevista = ? WHERE leitor_id = ?",
                 (antiga, self.id_de("leitores", "nome", "Ana Souza")))
        secao = self.secao(self.pegar("/"), "atrasados")
        self.assertLess(secao.index("Ana Souza"), secao.index("Carla Mendes"))
        self.assertEqual([a["dias_atraso"] for a in banco.listar_atrasados(self.hoje)], [10, 5])

    def test_sem_atrasados_mostra_estado_vazio(self):
        self.devolver("O Cortiço")
        secao = self.secao(self.pegar("/"), "atrasados")
        self.assertIn("Nenhum empréstimo atrasado", secao)
        self.assertNotIn("<table", secao)

    def test_vence_hoje_nao_entra_nos_atrasados(self):
        self.sql("UPDATE emprestimos SET data_prevista = ?", (self.hoje.isoformat(),))
        self.assertEqual(banco.listar_atrasados(self.hoje), [])
        self.assertEqual(banco.resumo_painel(self.hoje)["atrasados"], 0)

    # ---------- mais recentes ----------

    def test_mostra_no_maximo_os_5_mais_recentes(self):
        for titulo, leitor in (("Iracema", "Ana Souza"), ("Capitães da Areia", "Bruno Lima"),
                               ("Grande Sertão: Veredas", "Carla Mendes")):
            self.emprestar(titulo, leitor)
        secao = self.secao(self.pegar("/"), "recentes")
        self.assertEqual(secao.count("<tr>") - 1, 5)
        self.assertIn("Iracema", secao)
        self.assertNotIn("O Cortiço", secao)  # o mais antigo ficou de fora

    def test_recentes_mostram_status_em_badge_e_datas_dd_mm_aaaa(self):
        secao = self.secao(self.pegar("/"), "recentes")
        self.assertRegex(secao, r"badge-vermelho\">Atrasado<")
        self.assertRegex(secao, r"badge-azul\">No prazo<")
        self.assertIsNone(re.search(r"\d{4}-\d{2}-\d{2}", secao))

    def test_sem_emprestimos_mostra_estado_vazio(self):
        self.sql("DELETE FROM emprestimos")
        secao = self.secao(self.pegar("/"), "recentes")
        self.assertIn("Nenhum empréstimo registrado", secao)
        self.assertIn("Nenhum empréstimo atrasado", self.secao(self.pegar("/"), "atrasados"))

    def test_menu_painel_fica_ativo(self):
        self.assertRegex(self.pegar("/"), r'menu-item ativo"\s*href="/">Painel')


if __name__ == "__main__":
    unittest.main()
